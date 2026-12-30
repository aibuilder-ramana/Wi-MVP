"""The OAuth side of the Claude connector, for the MCP SDK's built-in
authorization server (mcp.server.auth): the SDK serves the endpoints and
checks the protocol (dynamic client registration, PKCE S256, the redirect
URI matching between /authorize and /token); this decides who and what.

No server-side storage beyond Postgres' existing auth_used_tokens (production
has no Redis; a first version used it and failed live, 2026-12-04):
    a registered client     encrypted into its own client id (tokens.seal_client)
    a pending Allow request  a signed token in the consent link, 10 minutes, used once
    an authorization code    a signed token, 5 minutes, used once
    a refresh token          a signed JWT, used once (rotation)
"Used once" = auth.store.use_token (auth_used_tokens, hashed keys, with
expiry). Access and refresh tokens are checked against
users.sessions_revoked_at, so "sign out everywhere" also disconnects Claude.

Only allowed redirect URIs can register (MCP_ALLOWED_REDIRECT_URIS, plus
loopback for desktop clients): a stranger's site can't pose as a client
that receives Wi codes.
"""
import json
import logging
import re
import time
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    IdentityAssertionParams,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from sqlalchemy import select

from wi_common.db.models import User, UserStatus
from wi_common.db.session import db_manager
from wi_web_service.auth import store
from wi_web_service.config import get_settings
from wi_web_service.connectors.claude_mcp import tokens

logger = logging.getLogger("wi_web_service.connectors.claude_mcp.provider")

SCOPE = "wi"
AUTH_REQUEST_TTL = 600
CODE_TTL = 300
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1"}
# ChatGPT's callback for one connection: https://chatgpt.com/connector/oauth/{callback_id}
# (developers.openai.com/apps-sdk/build/auth) - one id segment, nothing after it.
CHATGPT_CALLBACK = re.compile(r"https://chatgpt\.com/connector/oauth/[A-Za-z0-9_-]{1,128}")
# Gemini's callback for one person's custom connector (owner, 2026-12-30: "do for gemini"):
# https://oauth-redirect.googleusercontent.com/r/user_bound_custom-mcp-<google user id>-<server>
# - only Gemini's user-bound custom-MCP ids, not every Google /r/ relay.
GEMINI_CALLBACK = re.compile(r"https://oauth-redirect\.googleusercontent\.com/r/user_bound_custom-mcp-[A-Za-z0-9_-]{1,200}")


def is_gemini(uri: str) -> bool:
    return GEMINI_CALLBACK.fullmatch(uri) is not None


def redirect_allowed(uri: str) -> bool:
    cfg = get_settings().mcp
    if uri in cfg.redirect_allowlist() or CHATGPT_CALLBACK.fullmatch(uri) or is_gemini(uri):
        return True
    parsed = urlparse(uri)
    return cfg.allow_loopback_redirects and parsed.scheme == "http" and (parsed.hostname or "") in _LOOPBACK_HOSTS


async def use_once(kind: str, token_id: str, expires_at: int) -> bool:
    """True the first time this token is used, False ever after."""
    return await store.current().use_token(f"mcp:{kind}:{token_id}", datetime.fromtimestamp(expires_at, UTC))


async def user_may_connect(user_id: uuid.UUID, issued_at: int) -> bool:
    """An active account that hasn't signed out everywhere since the token was issued."""
    async with db_manager.session() as session:
        row = (await session.execute(
            select(User.status, User.sessions_revoked_at).where(User.id == user_id)
        )).first()
    if row is None or row[0] != UserStatus.ACTIVE:
        return False
    revoked_at = row[1]
    return revoked_at is None or issued_at > int(revoked_at.timestamp())


class WiOAuthProvider:
    """Implements mcp.server.auth.provider.OAuthAuthorizationServerProvider."""

    # --- clients (dynamic registration) ---------------------------------------
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        sealed = tokens.open_client(client_id)
        if sealed is None:
            return None
        return OAuthClientInformationFull.model_validate({**_json(sealed), "client_id": client_id})

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = [str(uri) for uri in client_info.redirect_uris or []]
        if not uris or not all(redirect_allowed(uri) for uri in uris):
            raise RegistrationError("invalid_redirect_uri", "This redirect URI isn't allowed to connect to Wi.")
        # Gemini's registered name isn't documented: name it by its callback, so the pages
        # say "Gemini" and its tool calls are counted as Gemini's.
        name = client_info.client_name or ""
        if all(is_gemini(uri) for uri in uris) and "gemini" not in name.lower():
            client_info.client_name = f"Gemini ({name})" if name else "Gemini"
        # The SDK returns this same object to the client: the id it gets carries the
        # registration, encrypted, so nothing has to be stored.
        client_info.client_id = tokens.seal_client(client_info.model_dump_json(exclude={"client_id"}))
        logger.info("mcp client registered", extra={"client_name": (client_info.client_name or "")[:60]})

    # --- authorize: the user signs in and allows ---------------------------------
    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        request = tokens.sign_record("authreq", {
            "client_id": client.client_id, "client_name": client.client_name or "",
            "params": params.model_dump(mode="json"),
        }, AUTH_REQUEST_TTL)
        return f"{tokens.issuer()}/consent?request={request}"

    async def pending_request(self, request_id: str) -> dict[str, Any] | None:
        found = tokens.read_record("authreq", request_id)
        return found[0] if found else None

    async def _take_request(self, request_id: str) -> dict[str, Any] | None:
        found = tokens.read_record("authreq", request_id)
        # The token's signature (its last 43 characters) is unique to it.
        if found is None or not await use_once("authreq", request_id[-43:], found[1]):
            return None
        return found[0]

    async def approve(self, request_id: str, user_id: uuid.UUID) -> str | None:
        """The user allowed: a one-time code for them, and where to send the
        browser. None if the request expired or was already used."""
        request = await self._take_request(request_id)
        if request is None:
            return None
        params = AuthorizationParams.model_validate(request["params"])
        auth_code = AuthorizationCode(
            code="", scopes=params.scopes or [SCOPE], expires_at=time.time() + CODE_TTL,
            client_id=request["client_id"], code_challenge=params.code_challenge, redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly, resource=params.resource,
            subject=str(user_id),
        )
        code = tokens.sign_record("code", auth_code.model_dump(mode="json", exclude={"code"}), CODE_TTL)
        logger.info("mcp access allowed", extra={"user_id": str(user_id)})
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def deny(self, request_id: str) -> str | None:
        request = await self._take_request(request_id)
        if request is None:
            return None
        params = AuthorizationParams.model_validate(request["params"])
        return construct_redirect_uri(str(params.redirect_uri), error="access_denied",
                                      error_description="The user didn't allow access.", state=params.state)

    # --- codes and tokens -------------------------------------------------------
    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str) -> AuthorizationCode | None:
        found = tokens.read_record("code", authorization_code)
        if found is None:
            return None
        code = AuthorizationCode.model_validate({**found[0], "code": authorization_code})
        return code if code.client_id == client.client_id else None

    def _tokens(self, user_id: uuid.UUID, client_id: str, scopes: list[str]) -> OAuthToken:
        access, access_expires = tokens.issue("access", user_id, client_id, scopes)
        refresh, _ = tokens.issue("refresh", user_id, client_id, scopes)
        # "Bearer" is the OAuth token type's name (RFC 6750), not a secret.
        return OAuthToken(access_token=access, token_type="Bearer",  # noqa: S106
                          expires_in=access_expires - int(time.time()),
                          scope=" ".join(scopes), refresh_token=refresh)

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode) -> OAuthToken:
        # Single use: the first exchange marks it; any later one is refused.
        used_first = await use_once("code", authorization_code.code[-43:], int(authorization_code.expires_at) + 1)
        if not used_first or not authorization_code.subject:
            raise TokenError("invalid_grant", "The authorization code was already used or has expired.")
        return self._tokens(uuid.UUID(authorization_code.subject), client.client_id, authorization_code.scopes)

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        claims = tokens.read(refresh_token, "refresh")
        if claims is None or claims.client_id != client.client_id:
            return None
        if not await user_may_connect(claims.user_id, claims.issued_at):
            return None
        return RefreshToken(token=refresh_token, client_id=claims.client_id, scopes=claims.scopes,
                            expires_at=claims.expires_at, subject=str(claims.user_id))

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]) -> OAuthToken:
        claims = tokens.read(refresh_token.token, "refresh")
        if claims is None:
            raise TokenError("invalid_grant", "The refresh token is no longer valid.")
        # Rotation: each refresh token works once.
        if not await use_once("refresh", claims.token_id, claims.expires_at):
            logger.warning("mcp refresh token reused", extra={"user_id": str(claims.user_id)})
            raise TokenError("invalid_grant", "The refresh token was already used.")
        return self._tokens(claims.user_id, client.client_id, scopes or claims.scopes)

    async def load_access_token(self, token: str) -> AccessToken | None:
        claims = tokens.read(token, "access")
        if claims is None or not await user_may_connect(claims.user_id, claims.issued_at):
            return None
        return AccessToken(token=token, client_id=claims.client_id, scopes=claims.scopes, expires_at=claims.expires_at,
                           resource=tokens.resource_url(), subject=str(claims.user_id))

    async def exchange_identity_assertion(
        self, client: OAuthClientInformationFull, params: IdentityAssertionParams,
    ) -> OAuthToken:
        """Enterprise identity-provider sign-in (SEP-990) isn't offered (it's
        off in AuthSettings too): refused."""
        raise TokenError("unsupported_grant_type", "Sign in to Wi instead.")

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        """Tokens aren't stored, so there is nothing to delete; "sign out
        everywhere" on Wi ends every token (user_may_connect)."""
        return


def _json(text: str) -> dict[str, Any]:
    data = json.loads(text)
    return data if isinstance(data, dict) else {}
