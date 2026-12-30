"""The connector's access and refresh tokens: signed JWTs (HS256, MCP_TOKEN_SECRET),
so nothing has to be stored to check one.

Each says who (sub = the Wi user id), for which client (cid = the Claude
registration), what (scope), for which server (aud = the connector's /mcp
URL), what kind (typ) and until when (exp). An access token is never
accepted as a refresh token or the other way round, and neither is
accepted after the user signs out everywhere (provider.py checks
users.sessions_revoked_at on every use).
"""
import base64
import hashlib
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Any, Literal

import jwt
from cryptography.fernet import Fernet, InvalidToken
from jwt import PyJWTError

from wi_web_service.config import get_settings
from wi_web_service.connectors.claude_mcp import site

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
    return f"{site.public_url()}/mcp"


def issuer() -> str:
    """The domain this request is on (beta.getwi.app or askwi.ai - site.py): a token is
    good only on the domain that issued it."""
    return site.public_url()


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


# --- short-lived signed records and the encrypted client id ------------------------
# No server-side storage (production has no Redis): the pending Allow request
# and the authorization code travel as signed tokens; "used once" is recorded
# in Postgres (auth.store.use_token); a registered client's details are
# encrypted into its client id.

Record = Literal["authreq", "code"]
CLIENT_ID_PREFIX = "wi1."


def sign_record(kind: Record, data: dict[str, Any], ttl_seconds: int, now: int | None = None) -> str:
    now = now or int(time.time())
    return jwt.encode({"iss": issuer(), "aud": resource_url(), "typ": kind, "iat": now, "exp": now + ttl_seconds,
                       "jti": secrets.token_urlsafe(16), "data": data}, _secret(), algorithm=ALGORITHM)


def read_record(kind: Record, token: str) -> tuple[dict[str, Any], int] | None:
    """(data, expires_at) for a valid, unexpired record of this kind, else None."""
    try:
        payload = jwt.decode(token, _secret(), algorithms=[ALGORITHM], audience=resource_url(), issuer=issuer(),
                             options={"require": ["exp", "iat", "aud", "iss"]})
    except (PyJWTError, RuntimeError):
        return None
    if payload.get("typ") != kind or not isinstance(payload.get("data"), dict):
        return None
    return payload["data"], int(payload["exp"])


def _fernet() -> Fernet:
    # Its own key, derived from MCP_TOKEN_SECRET (never the JWT key itself).
    key = hashlib.sha256(b"wi-mcp-client-id:" + _secret().encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def seal_client(info_json: str) -> str:
    """A client id that carries the registration (redirect URIs, any client
    secret) encrypted and tamper-proof."""
    return CLIENT_ID_PREFIX + _fernet().encrypt(info_json.encode()).decode()


def open_client(client_id: str) -> str | None:
    if not client_id.startswith(CLIENT_ID_PREFIX):
        return None
    try:
        return _fernet().decrypt(client_id[len(CLIENT_ID_PREFIX):].encode()).decode()
    except (InvalidToken, ValueError, RuntimeError):
        return None
