"""The connector's access and refresh tokens: signed JWTs (HS256, MCP_TOKEN_SECRET),
so nothing has to be stored to check one.

Each says who (sub = the Wi user id), for which client (cid = the Claude
registration), what (scope), for which server (aud = the connector's /mcp
URL), what kind (typ) and until when (exp). An access token is never
accepted as a refresh token or the other way round, and neither is
accepted after the user signs out everywhere (provider.py checks
users.sessions_revoked_at on every use).
"""
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Literal

import jwt
from jwt import PyJWTError

from ..config import get_settings

ALGORITHM = "HS256"
Kind = Literal["access", "refresh"]


@dataclass(frozen=True)
class Claims:
    user_id: uuid.UUID
    client_id: str
    scopes: list[str]
    issued_at: int
    expires_at: int
    token_id: str


def resource_url() -> str:
    return f"{get_settings().mcp.public_url.rstrip('/')}/mcp"


def issuer() -> str:
    return get_settings().mcp.public_url.rstrip("/")


def _secret() -> str:
    secret = get_settings().mcp.token_secret
    if len(secret) < 32:
        raise RuntimeError("MCP_TOKEN_SECRET is not set")
    return secret


def issue(kind: Kind, user_id: uuid.UUID, client_id: str, scopes: list[str], now: int | None = None) -> tuple[str, int]:
    """The token and when it expires (unix seconds)."""
    cfg = get_settings().mcp
    now = now or int(time.time())
    ttl = cfg.access_token_minutes * 60 if kind == "access" else cfg.refresh_token_days * 86400
    expires_at = now + ttl
    token = jwt.encode(
        {"iss": issuer(), "aud": resource_url(), "sub": str(user_id), "cid": client_id, "scope": " ".join(scopes),
         "typ": kind, "iat": now, "exp": expires_at, "jti": secrets.token_urlsafe(12)},
        _secret(), algorithm=ALGORITHM,
    )
    return token, expires_at


def read(token: str, kind: Kind) -> Claims | None:
    """None for anything not a valid, unexpired token of this kind for this
    server."""
    try:
        data = jwt.decode(token, _secret(), algorithms=[ALGORITHM], audience=resource_url(), issuer=issuer(),
                          options={"require": ["exp", "iat", "sub", "aud", "iss"]})
        if data.get("typ") != kind or not data.get("cid"):
            return None
        return Claims(uuid.UUID(data["sub"]), str(data["cid"]), str(data.get("scope") or "").split(),
                      int(data["iat"]), int(data["exp"]), str(data.get("jti") or ""))
    except (PyJWTError, ValueError, KeyError, RuntimeError):
        return None
