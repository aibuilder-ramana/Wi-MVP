"""GoogleOAuthManager and revoke_google_access (wi_common/google/oauth.py).

Google's token endpoint is faked at the HTTP transport boundary: the
google-auth / requests-oauthlib stack talks through `requests`, so
requests.adapters.HTTPAdapter.send is replaced by a router that answers
for oauth2.googleapis.com; the revoke call uses httpx, faked with
httpx.MockTransport. id_token signature verification (which would fetch
Google's public certs) is replaced by a stub that checks the audience.
Nothing here reaches Google.
"""
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import requests
from cryptography.fernet import Fernet

from wi_common.config import EncryptionConfig, GoogleConfig, get_settings
from wi_common.google import oauth as google_oauth
from wi_common.google.oauth import GoogleCredentials, GoogleOAuthManager, GoogleProfile, revoke_google_access
from wi_common.security import encryption as encryption_module
from wi_common.security.encryption import TokenEncryption

CLIENT_ID = "wi-test.apps.googleusercontent.com"
TOKEN_URI = "https://oauth2.googleapis.com/token"


@pytest.fixture(autouse=True)
def test_settings(monkeypatch):
    """Settings are built once at import and cached, so swap in a copy with
    known Google credentials and a throwaway encryption key."""
    settings = get_settings().model_copy(update={
        "google": GoogleConfig(client_id=CLIENT_ID, client_secret="test-secret"),
        "encryption": EncryptionConfig(key=Fernet.generate_key().decode()),
    })
    monkeypatch.setattr(google_oauth, "get_settings", lambda: settings)
    monkeypatch.setattr(encryption_module, "get_settings", lambda: settings)
    return settings


class FakeGoogle:
    """A stand-in for oauth2.googleapis.com behind `requests`."""

    def __init__(self):
        self.calls: list[requests.PreparedRequest] = []
        self.status = 200
        self.body: dict = {}
        self.error: Exception | None = None

    def send(self, adapter, request, **kwargs):
        self.calls.append(request)
        if self.error is not None:
            raise self.error
        response = requests.Response()
        response.status_code = self.status
        response._content = json.dumps(self.body).encode()
        response.headers["Content-Type"] = "application/json"
        response.url = request.url
        response.request = request
        return response

    def form(self, index=-1) -> dict:
        body = self.calls[index].body
        body = body.decode() if isinstance(body, bytes) else body
        return {k: v[0] for k, v in parse_qs(body).items()}


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", lambda adapter, request, **kwargs: fake.send(adapter, request, **kwargs))
    return fake


@pytest.fixture
def verified_claims(monkeypatch):
    seen = {}
    claims = {"sub": "google-sub-1", "email": "ada@example.com", "email_verified": True, "name": "Ada", "picture": "https://p/1"}

    def verify(token, request, audience):
        seen.update(token=token, audience=audience)
        if token != "header.payload.sig":
            raise ValueError("Wrong number of segments")
        return dict(claims)

    monkeypatch.setattr(google_oauth.google_id_token, "verify_oauth2_token", verify)
    return SimpleNamespace(seen=seen, claims=claims)


def _encrypted(refresh_token="refresh-1"):
    return TokenEncryption().encrypt({"refresh_token": refresh_token})


# ----------------------------------------------------------- consent URL

def test_authorization_url_asks_for_identity_plus_requested_scopes_offline_with_pkce():
    manager = GoogleOAuthManager()
    url, verifier = manager.get_authorization_url(
        manager.SCOPES["gmail"], "https://wi.test/auth/callback", "state-123",
    )
    parts = urlsplit(url)
    assert parts.netloc == "accounts.google.com"
    query = {k: v[0] for k, v in parse_qs(parts.query).items()}
    assert query["client_id"] == CLIENT_ID
    assert query["redirect_uri"] == "https://wi.test/auth/callback"
    assert query["state"] == "state-123"
    assert query["access_type"] == "offline"
    assert query["prompt"] == "select_account consent"      # the account picker, so a second account can be added
    assert query["include_granted_scopes"] == "true"
    assert query["code_challenge_method"] == "S256"
    assert query["code_challenge"] and verifier
    assert query["scope"].split() == [*GoogleOAuthManager.IDENTITY_SCOPES, *manager.SCOPES["gmail"]]


def test_required_scopes_merge_known_services_and_ignore_unknown_ones():
    manager = GoogleOAuthManager()
    scopes = manager.get_required_scopes(["gmail", "calendar", "gmail", "fax"])
    assert sorted(scopes) == sorted([*manager.SCOPES["gmail"], *manager.SCOPES["calendar"]])
    assert manager.get_required_scopes([]) == []


def test_no_restricted_gmail_modify_scope_is_requested():
    all_scopes = {s for scopes in GoogleOAuthManager.SCOPES.values() for s in scopes}
    assert "https://www.googleapis.com/auth/gmail.modify" not in all_scopes


# --------------------------------------------------------- code exchange

def _token_body(**overrides):
    body = {
        "access_token": "ya29.access",
        "refresh_token": "1//refresh",
        "expires_in": 3599,
        "token_type": "Bearer",
        "scope": " ".join([*GoogleOAuthManager.IDENTITY_SCOPES, "https://www.googleapis.com/auth/gmail.readonly"]),
        "id_token": "header.payload.sig",
    }
    body.update(overrides)
    return body


@pytest.mark.asyncio
async def test_code_exchange_returns_tokens_and_the_verified_identity(google, verified_claims):
    google.body = _token_body()
    result = await GoogleOAuthManager().exchange_code_for_tokens(
        "auth-code", "https://wi.test/auth/callback", ["https://www.googleapis.com/auth/gmail.readonly"], "verifier-1",
    )
    form = google.form()
    assert google.calls[0].url == TOKEN_URI
    assert form["code"] == "auth-code"
    assert form["code_verifier"] == "verifier-1"
    assert form["redirect_uri"] == "https://wi.test/auth/callback"
    assert result["access_token"] == "ya29.access"
    assert result["refresh_token"] == "1//refresh"
    assert result["token_uri"] == TOKEN_URI
    assert datetime.fromisoformat(result["expiry"]) > datetime.now(UTC).replace(tzinfo=None)  # google-auth expiry is naive UTC
    assert result["profile"] == GoogleProfile("google-sub-1", "ada@example.com", True, "Ada", "https://p/1")
    assert verified_claims.seen == {"token": "header.payload.sig", "audience": CLIENT_ID}


@pytest.mark.asyncio
async def test_unverified_email_claim_defaults_to_false(google, verified_claims):
    google.body = _token_body()
    verified_claims.claims.pop("email_verified")
    verified_claims.claims.pop("name")
    result = await GoogleOAuthManager().exchange_code_for_tokens("c", "https://wi.test/cb", [], "v")
    assert result["profile"].email_verified is False
    assert result["profile"].name is None


@pytest.mark.asyncio
async def test_a_bad_id_token_fails_the_exchange(google, verified_claims):
    google.body = _token_body(id_token="forged")
    with pytest.raises(ValueError):
        await GoogleOAuthManager().exchange_code_for_tokens("c", "https://wi.test/cb", [], "v")


@pytest.mark.asyncio
async def test_a_rejected_code_fails_the_exchange(google, verified_claims):
    from oauthlib.oauth2.rfc6749.errors import InvalidGrantError

    google.status = 400
    google.body = {"error": "invalid_grant", "error_description": "Bad Request"}
    with pytest.raises(InvalidGrantError):
        await GoogleOAuthManager().exchange_code_for_tokens("used-code", "https://wi.test/cb", [], "v")


@pytest.mark.asyncio
async def test_the_saved_scopes_are_what_google_granted_not_what_was_asked(google, verified_claims):
    """A box left unticked on the consent screen: asked for gmail.send too, granted only
    gmail.readonly. Saving the asked-for list broke every later refresh (live 2026-12-29)."""
    google.body = _token_body()
    result = await GoogleOAuthManager().exchange_code_for_tokens(
        "c", "https://wi.test/cb",
        ["https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/gmail.send"], "v",
    )
    assert "https://www.googleapis.com/auth/gmail.send" not in result["scopes"]
    assert "https://www.googleapis.com/auth/gmail.readonly" in result["scopes"]


# ---------------------------------------------------------------- refresh

@pytest.mark.asyncio
async def test_a_refresh_never_asks_for_scopes(google):
    """Asking for a scope the user never granted is refused (invalid_scope)."""
    google.body = {"access_token": "ya29.fresh", "expires_in": 3599, "token_type": "Bearer"}
    await GoogleOAuthManager().refresh_access_token("conn-1", _encrypted(), ["https://www.googleapis.com/auth/gmail.send"])
    assert "scope" not in google.form()



@pytest.mark.asyncio
async def test_refresh_decrypts_the_stored_token_and_returns_a_new_access_token(google):
    google.body = {"access_token": "ya29.fresh", "expires_in": 3599, "token_type": "Bearer"}
    result = await GoogleOAuthManager().refresh_access_token("conn-1", _encrypted("1//stored"), ["openid"])
    form = google.form()
    assert form["grant_type"] == "refresh_token"
    assert form["refresh_token"] == "1//stored"
    assert form["client_id"] == CLIENT_ID
    assert form["client_secret"] == "test-secret"
    assert result["access_token"] == "ya29.fresh"
    assert result["refresh_token"] == "1//stored"
    assert result["expiry"] is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("status,body", [
    (400, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."}),
    (401, {"error": "unauthorized_client"}),
    (500, {"error": "internal_failure"}),
])
async def test_refresh_failures_return_none(google, monkeypatch, status, body):
    from google.auth import _exponential_backoff

    monkeypatch.setattr(_exponential_backoff.time, "sleep", lambda seconds: None)  # google-auth retries 5xx
    google.status, google.body = status, body
    assert await GoogleOAuthManager().refresh_access_token("conn-1", _encrypted(), []) is None
    assert google.calls, "must fail at Google, not before"
    if body["error"] != "invalid_grant":
        assert await GoogleOAuthManager().refresh_access_token(
            "conn-1", _encrypted(), [], raise_on_invalid_grant=True,
        ) is None


@pytest.mark.asyncio
async def test_only_structured_invalid_grant_requires_reconnect(google, caplog):
    google.status = 400
    google.body = {"error": "invalid_grant", "error_description": "sensitive detail"}
    with pytest.raises(google_oauth.InvalidGoogleGrant):
        await GoogleOAuthManager().refresh_access_token("conn-1", _encrypted(), [], raise_on_invalid_grant=True)
    assert "sensitive detail" not in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("error", ["invalid_scope", "invalid_client", "temporarily_unavailable"])
async def test_other_errors_never_require_reconnect(google, error):
    google.status = 400
    google.body = {"error": error, "error_description": "invalid_grant"}
    assert await GoogleOAuthManager().refresh_access_token(
        "conn-1", _encrypted(), [], raise_on_invalid_grant=True,
    ) is None


@pytest.mark.asyncio
async def test_refresh_timeout_does_not_require_reconnect(google):
    google.error = requests.exceptions.Timeout()
    assert await GoogleOAuthManager().refresh_access_token(
        "conn-1", _encrypted(), [], raise_on_invalid_grant=True,
    ) is None


@pytest.mark.asyncio
async def test_refresh_network_failure_returns_none(google):
    google.error = requests.exceptions.ConnectionError("refused")
    assert await GoogleOAuthManager().refresh_access_token("conn-1", _encrypted(), []) is None
    assert google.calls, "must fail at Google, not before"


@pytest.mark.asyncio
async def test_refresh_with_an_undecryptable_token_returns_none_without_calling_google(google):
    assert await GoogleOAuthManager().refresh_access_token(
        "conn-1", "not-a-fernet-token", [], raise_on_invalid_grant=True,
    ) is None
    assert google.calls == []


# ------------------------------------------------- credentials / services

def test_credentials_are_built_from_the_stored_refresh_token():
    connection = SimpleNamespace(encrypted_refresh_token=_encrypted("1//stored"), granted_scopes=["openid"])
    creds = GoogleOAuthManager().get_credentials(connection, "ya29.live")
    assert creds.token == "ya29.live"
    assert creds.refresh_token == "1//stored"
    assert creds.client_id == CLIENT_ID
    assert not creds.scopes


def test_build_service_passes_the_credentials_to_the_discovery_client(monkeypatch):
    built = {}
    monkeypatch.setattr(google_oauth, "build", lambda name, version, credentials: built.update(
        name=name, version=version, credentials=credentials) or "service")
    connection = SimpleNamespace(encrypted_refresh_token=_encrypted(), granted_scopes=[])
    assert GoogleOAuthManager().build_service(connection, "ya29.live", "gmail", "v1") == "service"
    assert (built["name"], built["version"], built["credentials"].token) == ("gmail", "v1", "ya29.live")


def test_google_credentials_round_trip():
    expiry = datetime(2026, 1, 1, 12, 0)
    wrapper = GoogleCredentials("at", "rt", TOKEN_URI, CLIENT_ID, "secret", ["openid"], expiry)
    creds = wrapper.to_credentials()
    assert (creds.token, creds.refresh_token, creds.expiry) == ("at", "rt", expiry)
    back = GoogleCredentials.from_credentials(creds, CLIENT_ID, "secret")
    assert vars(back) == vars(wrapper)


# ------------------------------------------------------------------ revoke

@pytest.fixture
def revoke_endpoint(monkeypatch):
    state = SimpleNamespace(requests=[], respond=lambda request: httpx.Response(200))
    real_async_client = httpx.AsyncClient

    def handler(request):
        state.requests.append(request)
        return state.respond(request)

    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: real_async_client(
        *a, transport=httpx.MockTransport(handler), **k))
    return state


@pytest.mark.asyncio
async def test_revoke_posts_the_decrypted_refresh_token(revoke_endpoint):
    assert await revoke_google_access(_encrypted("1//to-revoke")) is True
    request = revoke_endpoint.requests[0]
    assert str(request.url) == google_oauth.GOOGLE_REVOKE_URL
    assert parse_qs(request.content.decode()) == {"token": ["1//to-revoke"]}


@pytest.mark.asyncio
async def test_an_already_invalid_token_counts_as_revoked(revoke_endpoint):
    revoke_endpoint.respond = lambda request: httpx.Response(400, json={"error": "invalid_token"})
    assert await revoke_google_access(_encrypted()) is True


@pytest.mark.asyncio
@pytest.mark.parametrize("response", [
    httpx.Response(400, json={"error": "invalid_request"}),
    httpx.Response(429, text="rate limited"),
    httpx.Response(503, text="unavailable"),
])
async def test_other_revoke_failures_are_reported(revoke_endpoint, response):
    revoke_endpoint.respond = lambda request: response
    assert await revoke_google_access(_encrypted()) is False


@pytest.mark.asyncio
async def test_revoke_timeout_is_reported(revoke_endpoint):
    def timeout(request):
        raise httpx.ReadTimeout("slow")
    revoke_endpoint.respond = timeout
    assert await revoke_google_access(_encrypted()) is False


@pytest.mark.asyncio
async def test_nothing_to_revoke_without_a_token(revoke_endpoint):
    assert await revoke_google_access("") is True
    assert revoke_endpoint.requests == []


@pytest.mark.asyncio
async def test_an_undecryptable_token_cannot_be_revoked(revoke_endpoint):
    assert await revoke_google_access("garbage") is False
    assert revoke_endpoint.requests == []



@pytest.mark.parametrize("granted", [None, "", []])
def test_missing_scope_evidence_never_enables_requested_permissions(granted):
    creds = SimpleNamespace(granted_scopes=granted, scopes=["gmail.send"])
    assert google_oauth.granted_scopes(creds) == []


@pytest.mark.parametrize("mask", range(8))
def test_confirmation_only_describes_selected_permissions(mask):
    from wi_common.google.permissions import ROOT, confirmation

    names = ["gmail.readonly", "gmail.send", "calendar.events"]
    reply = confirmation([ROOT + name for i, name in enumerate(names) if mask & (1 << i)])
    for i, phrase in enumerate(["read email", "send email", "manage calendar events"]):
        assert (phrase in reply) == bool(mask & (1 << i))
    assert "reconnect" not in reply.lower()


@pytest.mark.asyncio
async def test_concurrent_tools_share_only_the_same_turn_and_grant(google):
    import asyncio

    google.body = {"access_token": "ya29.fresh", "expires_in": 3599, "token_type": "Bearer"}
    manager = GoogleOAuthManager()
    stored = _encrypted()
    async with google_oauth.token_scope():
        await asyncio.gather(*(manager.refresh_access_token("conn", stored, []) for _ in range(3)))
        assert len(google.calls) == 1
        await manager.refresh_access_token("conn", _encrypted("replacement"), [])
        assert len(google.calls) == 2
    await manager.refresh_access_token("conn", stored, [])
    assert len(google.calls) == 3
