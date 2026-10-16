"""Short-lived, audience-bound tokens for Wi-Bots tool calls.

The credential boundary this exists for: Wi-Bots (a separate repo/runtime,
deliberately more loosely-dependency'd than this one) must never hold a
user's real Google OAuth access/refresh token - those stay in
wi_data_access, encrypted at rest (see EncryptionConfig), and only this
service ever calls Google's APIs with them.

Instead, wi_super_root issues one of these tokens per tool call it makes
and the bot presents it back to wi_web_service's /internal/* routes, which
independently re-validate every claim on every request - the token itself
is not an authorization decision, just an identity+scope claim the
receiving endpoint still has to check against the real account-ownership
and permission state before touching Google on the caller's behalf. See
docs/ARCHITECTURE.md's Wi-Bots section for the full request path.

No raw OAuth token, API key, or other secret ever goes in a claim - if it
leaked (logged, cached, replayed past its short TTL's intended window) it
only grants "ask wi_web_service to act as this user, for this bot, with
these permissions, until this timestamp" - not direct access to anything.
"""
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence

from jose import JWTError, jwt

from ..config import get_settings

JWT_ALGORITHM = "HS256"


class InvalidInternalToken(Exception):
    """Raised for anything wrong with a presented token - expired, bad
    signature, wrong audience, missing claims. Deliberately one exception
    type with a message, not several - the caller (an /internal/* route)
    only ever needs to turn this into a 401, never branch on which kind.
    """


@dataclass(frozen=True)
class InternalTokenClaims:
    user_id: uuid.UUID
    account_id: str
    audience: str
    permissions: frozenset[str]
    request_id: str


def issue_internal_token(
    user_id: uuid.UUID,
    account_id: str,
    audience: str,
    permissions: Sequence[str],
    ttl_seconds: Optional[int] = None,
) -> str:
    """Called by wi_super_root right before invoking an MCP bot. `audience`
    is the bot's own name (e.g. "wi-email") - verify_internal_token requires
    an exact match, so a token minted for one bot can't be replayed against
    another's endpoints even if that bot somehow obtained it.
    """
    settings = get_settings().internal_auth
    now = datetime.now(timezone.utc)
    ttl = timedelta(seconds=ttl_seconds or settings.default_ttl_seconds)
    claims = {
        "sub": str(user_id),
        "account_id": account_id,
        "aud": audience,
        "permissions": list(permissions),
        "request_id": str(uuid.uuid4()),
        "iat": now,
        "exp": now + ttl,
    }
    return jwt.encode(claims, settings.secret_key, algorithm=JWT_ALGORITHM)


def verify_internal_token(token: str, expected_audience: str) -> InternalTokenClaims:
    """Raises InvalidInternalToken for anything wrong - expired, bad
    signature, wrong audience. Every /internal/* route must call this
    before touching wi_data_access; the returned account_id and
    permissions still need checking against real ownership/scope by the
    caller (see module docstring) - this function only proves the token is
    genuine and intact, not that the request should be allowed.
    """
    settings = get_settings().internal_auth
    try:
        payload = jwt.decode(
            token, settings.secret_key, algorithms=[JWT_ALGORITHM], audience=expected_audience
        )
    except JWTError as error:
        raise InvalidInternalToken(str(error)) from error

    try:
        return InternalTokenClaims(
            user_id=uuid.UUID(payload["sub"]),
            account_id=payload["account_id"],
            audience=payload["aud"],
            permissions=frozenset(payload.get("permissions", [])),
            request_id=payload["request_id"],
        )
    except (KeyError, ValueError) as error:
        raise InvalidInternalToken(f"Malformed token claims: {error}") from error
