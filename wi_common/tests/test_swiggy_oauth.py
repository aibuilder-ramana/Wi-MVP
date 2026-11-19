"""Swiggy Builders Club OAuth (wi_common/swiggy/oauth.py): PKCE, the
authorization URL, and the token exchange/refresh against a fake token
endpoint (httpx.MockTransport - never the real mcp.swiggy.com).
"""
import base64
import hashlib
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from wi_common.config import SwiggyConfig, get_settings
from wi_common.swiggy import oauth as swiggy_oauth
from wi_common.swiggy.oauth import SCOPE, SwiggyOAuthManager, SwiggyTokens


@pytest.fixture(autouse=True)
def swiggy_client_id(monkeypatch):
    """Settings are built once at import (and cached), so swap in a copy with
    a known client id rather than setting the env var."""
    settings = get_settings().model_copy(update={"swiggy": SwiggyConfig(client_id="wi-test-client")})
    monkeypatch.setattr(swiggy_oauth, "get_settings", lambda: settings)


@pytest.fixture
def token_server(monkeypatch):
    """Routes every httpx.AsyncClient in the module through a MockTransport.
    Set .respond to change the answer; .requests records what was sent."""
    real_async_client = httpx.AsyncClient

    class Server:
        requests: list[httpx.Request] = []
        respond = staticmethod(lambda request: httpx.Response(200, json={"access_token": "at", "expires_in": 60}))

        def handler(self, request):
            self.requests.append(request)
            return self.respond(request)

    server = Server()
    server.requests = []

    def factory(*args, **kwargs):
        return real_async_client(*args, transport=httpx.MockTransport(server.handler), **kwargs)

    monkeypatch.setattr(swiggy_oauth.httpx, "AsyncClient", factory)
    return server


# ------------------------------------------------------------------ PKCE

def test_pkce_pair_is_s256_and_unpadded_base64url():
    verifier, challenge = swiggy_oauth.generate_pkce_pair()
    assert 43 <= len(verifier) <= 128
    assert "=" not in verifier and "=" not in challenge
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert challenge == expected


def test_pkce_pairs_and_states_are_unique():
    assert swiggy_oauth.generate_pkce_pair() != swiggy_oauth.generate_pkce_pair()
    assert swiggy_oauth.generate_state() != swiggy_oauth.generate_state()
    assert len(swiggy_oauth.generate_state()) >= 40


def test_authorization_url_carries_the_pkce_challenge_for_the_returned_verifier():
    url, verifier = SwiggyOAuthManager().get_authorization_url("https://wi.test/swiggy/callback", "state-xyz")
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == swiggy_oauth.AUTHORIZE_URL
    query = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert query == {
        "response_type": "code",
        "client_id": "wi-test-client",
        "redirect_uri": "https://wi.test/swiggy/callback",
        "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode(),
        "code_challenge_method": "S256",
        "state": "state-xyz",
        "scope": SCOPE,
    }


# -------------------------------------------------------------- exchange

@pytest.mark.asyncio
async def test_code_exchange_posts_the_verifier_and_parses_tokens(token_server):
    token_server.respond = lambda request: httpx.Response(200, json={
        "access_token": "access-1", "refresh_token": "refresh-1", "expires_in": 3600, "scope": "mcp:tools",
    })
    before = datetime.now(UTC)
    tokens = await SwiggyOAuthManager().exchange_code_for_tokens("code-1", "https://wi.test/cb", "verifier-1")
    request = token_server.requests[0]
    assert str(request.url) == swiggy_oauth.TOKEN_URL
    assert json.loads(request.content) == {
        "grant_type": "authorization_code",
        "code": "code-1",
        "code_verifier": "verifier-1",
        "redirect_uri": "https://wi.test/cb",
    }
    assert (tokens.access_token, tokens.refresh_token, tokens.scope) == ("access-1", "refresh-1", "mcp:tools")
    assert before + timedelta(seconds=3590) < tokens.expires_at < datetime.now(UTC) + timedelta(seconds=3610)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 401, 500])
async def test_code_exchange_failure_raises(token_server, status):
    token_server.respond = lambda request: httpx.Response(status, json={"error": "invalid_grant"})
    with pytest.raises(httpx.HTTPStatusError):
        await SwiggyOAuthManager().exchange_code_for_tokens("bad", "https://wi.test/cb", "v")


@pytest.mark.asyncio
async def test_code_exchange_timeout_raises(token_server):
    def timeout(request):
        raise httpx.ReadTimeout("slow")
    token_server.respond = timeout
    with pytest.raises(httpx.ReadTimeout):
        await SwiggyOAuthManager().exchange_code_for_tokens("c", "https://wi.test/cb", "v")


def test_token_response_defaults_when_fields_are_missing():
    before = datetime.now(UTC)
    tokens = SwiggyOAuthManager()._parse_token_response({"access_token": "only-access"})
    assert tokens.refresh_token == "only-access"  # no rotation field: reuse what we have
    assert tokens.scope == SCOPE
    assert tokens.expires_at >= before + timedelta(seconds=432000)  # 5 days


def test_token_response_without_an_access_token_is_rejected():
    with pytest.raises(KeyError):
        SwiggyOAuthManager()._parse_token_response({"refresh_token": "r"})


# --------------------------------------------------------------- refresh

@pytest.mark.asyncio
async def test_refresh_returns_the_rotated_tokens(token_server):
    token_server.respond = lambda request: httpx.Response(200, json={
        "access_token": "access-2", "refresh_token": "refresh-2", "expires_in": 120,
    })
    tokens = await SwiggyOAuthManager().refresh_access_token("refresh-1")
    assert isinstance(tokens, SwiggyTokens)
    assert (tokens.access_token, tokens.refresh_token) == ("access-2", "refresh-2")
    assert json.loads(token_server.requests[0].content) == {"grant_type": "refresh_token", "refresh_token": "refresh-1"}


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 401, 429, 503])
async def test_refresh_failure_returns_none(token_server, status):
    token_server.respond = lambda request: httpx.Response(status, json={"error": "invalid_grant"})
    assert await SwiggyOAuthManager().refresh_access_token("used-already") is None


@pytest.mark.asyncio
async def test_refresh_network_failure_returns_none(token_server):
    def refused(request):
        raise httpx.ConnectError("refused")
    token_server.respond = refused
    assert await SwiggyOAuthManager().refresh_access_token("r") is None


# ---------------------------------------------------------- registration

@pytest.mark.asyncio
async def test_register_client_sends_an_rfc7591_public_client_request(token_server):
    token_server.respond = lambda request: httpx.Response(201, json={"client_id": "new-client"})
    result = await swiggy_oauth.register_client(["https://wi.test/cb"], client_name="Wi Test")
    assert result == {"client_id": "new-client"}
    request = token_server.requests[0]
    assert str(request.url) == swiggy_oauth.REGISTER_URL
    assert json.loads(request.content) == {
        "client_name": "Wi Test",
        "redirect_uris": ["https://wi.test/cb"],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }


@pytest.mark.asyncio
async def test_register_client_failure_raises(token_server):
    token_server.respond = lambda request: httpx.Response(400, json={"error": "invalid_redirect_uri"})
    with pytest.raises(httpx.HTTPStatusError):
        await swiggy_oauth.register_client(["not a url"])
