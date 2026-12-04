"""The OAuth side of the Claude connector, for the MCP SDK's built-in
authorization server (mcp.server.auth): the SDK serves the endpoints and
checks the protocol (dynamic client registration, PKCE S256, the redirect
URI matching between /authorize and /token); this decides who and what.

Storage, all in Redis, none in Postgres:
    mcp:client:<id>       a registered client (Claude), kept a year from last use
    mcp:authreq:<id>      an /authorize request waiting for the user's Allow, 10 minutes
    mcp:code:<sha256>     an authorization code, 5 minutes, usable once
    mcp:used:<jti>        a refresh token already exchanged (rotation), until it expires
Tokens are signed JWTs (tokens.py), checked against users.sessions_revoked_at,
so "sign out everywhere" also disconnects Claude.

Only allowed redirect URIs can register (MCP_ALLOWED_REDIRECT_URIS, plus
loopback for desktop clients): a stranger's site can't pose as a client
that receives Wi codes.
"""
import hashlib
import json
import logging
import secrets
import time
import uuid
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

from ..auth.redis_client import get_redis
from ..config import get_settings
from . import tokens

logger = logging.getLogger("wi_web_service.mcp_connector.provider")

SCOPE = "wi"
CLIENT_TTL = 365 * 86400
AUTH_REQUEST_TTL = 600
CODE_TTL = 300
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1"}


def _code_key(code: str) -> str:
    return f"mcp:code:{hashlib.sha256(code.encode()).hexdigest()}"


def redirect_allowed(uri: str) -> bool:
    cfg = get_settings().mcp
    if uri in cfg.redirect_allowlist():
        return True
    parsed = urlparse(uri)
    return cfg.allow_loopback_redirects and parsed.scheme == "http" and (parsed.hostname or "") in _LOOPBACK_HOSTS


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
        redis = get_redis()
        raw = await redis.get(f"mcp:client:{client_id}")
        if raw is None:
            return None
        await redis.expire(f"mcp:client:{client_id}", CLIENT_TTL)
        return OAuthClientInformationFull.model_validate_json(raw)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        uris = [str(uri) for uri in client_info.redirect_uris or []]
        if not uris or not all(redirect_allowed(uri) for uri in uris):
            raise RegistrationError("invalid_redirect_uri", "This redirect URI isn't allowed to connect to Wi.")
        await get_redis().set(f"mcp:client:{client_info.client_id}", client_info.model_dump_json(), ex=CLIENT_TTL)
        logger.info("mcp client registered", extra={"client_name": (client_info.client_name or "")[:60]})

    # --- authorize: the user signs in and allows ---------------------------------
    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        request_id = secrets.token_urlsafe(24)
        await get_redis().set(f"mcp:authreq:{request_id}", json.dumps({
            "client_id": client.client_id, "client_name": client.client_name or "",
            "params": params.model_dump(mode="json"),
        }), ex=AUTH_REQUEST_TTL)
        return f"{tokens.issuer()}/consent?request={request_id}"

    async def pending_request(self, request_id: str) -> dict[str, Any] | None:
        raw = await get_redis().get(f"mcp:authreq:{request_id}")
        return json.loads(raw) if raw else None

    async def approve(self, request_id: str, user_id: uuid.UUID) -> str | None:
        """The user allowed: a one-time code for them, and where to send the
        browser. None if the request expired or was already used."""
        redis = get_redis()
        raw = await redis.getdel(f"mcp:authreq:{request_id}")
        if raw is None:
            return None
        request = json.loads(raw)
        params = AuthorizationParams.model_validate(request["params"])
        code = secrets.token_urlsafe(32)                    # 256 bits
        auth_code = AuthorizationCode(
            code=code, scopes=params.scopes or [SCOPE], expires_at=time.time() + CODE_TTL,
            client_id=request["client_id"], code_challenge=params.code_challenge, redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly, resource=params.resource,
            subject=str(user_id),
        )
        await redis.set(_code_key(code), auth_code.model_dump_json(), ex=CODE_TTL)
        logger.info("mcp access allowed", extra={"user_id": str(user_id)})
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def deny(self, request_id: str) -> str | None:
        raw = await get_redis().getdel(f"mcp:authreq:{request_id}")
        if raw is None:
            return None
        params = AuthorizationParams.model_validate(json.loads(raw)["params"])
        return construct_redirect_uri(str(params.redirect_uri), error="access_denied",
                                      error_description="The user didn't allow access.", state=params.state)

    # --- codes and tokens -------------------------------------------------------
    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str) -> AuthorizationCode | None:
        raw = await get_redis().get(_code_key(authorization_code))
        if raw is None:
            return None
        code = AuthorizationCode.model_validate_json(raw)
        return code if code.client_id == client.client_id and code.expires_at > time.time() else None

    def _tokens(self, user_id: uuid.UUID, client_id: str, scopes: list[str]) -> OAuthToken:
        access, access_expires = tokens.issue("access", user_id, client_id, scopes)
        refresh, _ = tokens.issue("refresh", user_id, client_id, scopes)
        # "Bearer" is the OAuth token type's name (RFC 6750), not a secret.
        return OAuthToken(access_token=access, token_type="Bearer",  # noqa: S106
                          expires_in=access_expires - int(time.time()),
                          scope=" ".join(scopes), refresh_token=refresh)

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode) -> OAuthToken:
        # Single use: whoever takes it from Redis first gets the tokens.
        if await get_redis().getdel(_code_key(authorization_code.code)) is None or not authorization_code.subject:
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
        ttl = max(claims.expires_at - int(time.time()), 1)
        if not await get_redis().set(f"mcp:used:{claims.token_id}", "1", ex=ttl, nx=True):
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
