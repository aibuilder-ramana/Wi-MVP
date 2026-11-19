"""Swiggy Builders Club OAuth: PKCE authorization flow and token
exchange/refresh against mcp.swiggy.com's own auth server (OAuth 2.1,
RFC 8414 metadata, RFC 7591 Dynamic Client Registration).

Deliberately NOT modeled as a single long-lived refresh token the way
Google's is: Swiggy's refresh token rotates on every use (confirmed via
its own docs) and its access token is short-lived (days, not minted
fresh per call), so both are persisted together with the access token's
expiry on SwiggyConnection, and both get overwritten after every
refresh - see that model's own docstring.

Client registration (POST /auth/register) happens once, out of band, via
scripts/register_swiggy_client.py - not at request time. The resulting
client_id (and client_secret, if Swiggy's server ends up requiring one
even for a PKCE public client) is set as SWIGGY_CLIENT_ID/
SWIGGY_CLIENT_SECRET and read from SwiggyConfig below, same shape as
GoogleConfig's client_id/client_secret.
"""
import base64
import hashlib
import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, NotRequired, Optional, TypedDict

import httpx

from wi_common.config import get_settings

logger = logging.getLogger("wi_common.swiggy.oauth")

BASE_URL = "https://mcp.swiggy.com"
AUTHORIZE_URL = f"{BASE_URL}/auth/authorize"
TOKEN_URL = f"{BASE_URL}/auth/token"
REGISTER_URL = f"{BASE_URL}/auth/register"

# Builders Club's published scopes (RFC 8414 metadata) - request all three
# since the docs' own token-exchange example granted a wider scope than
# just what was asked for anyway.
SCOPE = "mcp:tools mcp:resources mcp:prompts"


class _TokenResponse(TypedDict):
    """The fields of Swiggy's /auth/token JSON response this module reads."""

    access_token: str
    refresh_token: NotRequired[str]
    expires_in: NotRequired[int]
    scope: NotRequired[str]


@dataclass
class SwiggyTokens:
    access_token: str
    refresh_token: str
    expires_at: datetime
    scope: str


def generate_pkce_pair() -> tuple[str, str]:
    """(code_verifier, code_challenge) - S256, per Swiggy's own Node
    sample (crypto.randomBytes(32) -> base64url, sha256 -> base64url)."""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def generate_state() -> str:
    return secrets.token_urlsafe(32)


async def register_client(redirect_uris: list[str], client_name: str = "Wi") -> dict[str, Any]:
    """One-time Dynamic Client Registration (RFC 7591) - called only from
    scripts/register_swiggy_client.py, never at request time. Swiggy's
    docs name the endpoint but don't publish the request/response body,
    so this follows the RFC 7591 standard shape directly; a public
    client using PKCE needs no client_secret, hence
    token_endpoint_auth_method "none" (listed as supported in Swiggy's
    own /.well-known/oauth-authorization-server).
    """
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            REGISTER_URL,
            json={
                "client_name": client_name,
                "redirect_uris": redirect_uris,
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            },
        )
        response.raise_for_status()
        registration: dict[str, Any] = response.json()
        return registration


class SwiggyOAuthManager:
    def __init__(self) -> None:
        self.settings = get_settings()

    def get_authorization_url(self, redirect_uri: str, state: str) -> tuple[str, str]:
        """Returns (authorization_url, code_verifier) - same contract as
        GoogleOAuthManager.get_authorization_url: the caller holds onto
        code_verifier (e.g. a short-lived cookie) and passes it back into
        exchange_code_for_tokens.
        """
        verifier, challenge = generate_pkce_pair()
        params = httpx.QueryParams({
            "response_type": "code",
            "client_id": self.settings.swiggy.client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
            "scope": SCOPE,
        })
        return f"{AUTHORIZE_URL}?{params}", verifier

    async def exchange_code_for_tokens(self, code: str, redirect_uri: str, code_verifier: str) -> SwiggyTokens:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                TOKEN_URL,
                json={
                    "grant_type": "authorization_code",
                    "code": code,
                    "code_verifier": code_verifier,
                    "redirect_uri": redirect_uri,
                },
                headers={"Content-Type": "application/json"},
            )
            response.raise_for_status()
            return self._parse_token_response(response.json())

    async def refresh_access_token(self, refresh_token: str) -> SwiggyTokens | None:
        """None on failure (invalid_grant means the refresh token was
        already used/rotated or revoked - the caller must treat this the
        same as GoogleConnection's REAUTH_REQUIRED, not retry blindly)."""
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(
                    TOKEN_URL,
                    json={"grant_type": "refresh_token", "refresh_token": refresh_token},
                    headers={"Content-Type": "application/json"},
                )
                response.raise_for_status()
                return self._parse_token_response(response.json())
        except httpx.HTTPError:
            logger.exception("Swiggy token refresh failed")
            return None

    def _parse_token_response(self, data: _TokenResponse) -> SwiggyTokens:
        # Refresh-token rotation means the response may or may not include
        # a fresh refresh_token - fall back to re-sending the one that was
        # just used (the docs describe it as "currently the same value as
        # the new access_token" in one place, but show a separate field in
        # their own example; keying off whichever is actually present
        # tolerates either).
        return SwiggyTokens(
            access_token=data["access_token"],
            refresh_token=data.get("refresh_token", data["access_token"]),
            expires_at=datetime.now(UTC) + timedelta(seconds=data.get("expires_in", 432000)),
            scope=data.get("scope", SCOPE),
        )
