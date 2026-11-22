"""Stateless, HMAC-signed tokens proving a WhatsApp action belongs to a
specific user - no database table, no storage, no lookup. Same technique
wi_web_service/auth/otp.py already uses for phone-login codes: a time-
windowed HMAC, recomputed and compared at verification time (the
"stateless OTP" idea - see otp.py's own module docstring for the
original pattern this mirrors).

Replaced two real tables (WhatsAppConnectToken, WhatsAppLinkCode) -
confirmed live 2026-10-26 that neither needed actual storage of the
credential itself, just a short-lived, unguessable, verifiable secret.
`purpose` keeps different use cases (connecting Google vs linking a demo
WhatsApp identity) from ever being valid for each other, even for the
same user_id and the same moment in time - a leaked/reused "link" token
can never be replayed as a "connect" token.
"""
import hashlib
import hmac
import secrets
import time
import uuid
from datetime import UTC, datetime
from typing import Optional

from wi_common.config import get_settings

_WINDOW_SECONDS = 10 * 60
# current + 2 previous windows - ~20-30 min effective validity, same
# shape as a TOTP window (login codes are random and 5 min instead; here
# intentionally a bit longer since these are links a person may take a
# minute to actually tap, not a code typed back immediately).
_WINDOW_LEEWAY = 2


def _time_step() -> int:
    return int(time.time() // _WINDOW_SECONDS)


def _sign(purpose: str, user_id: uuid.UUID, time_step: int) -> str:
    secret = get_settings().app.whatsapp_signing_key.encode("utf-8")
    message = f"{purpose}:{user_id}:{time_step}".encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def mint_token(purpose: str, user_id: uuid.UUID) -> str:
    time_step = _time_step()
    return f"{user_id}.{time_step}.{_sign(purpose, user_id, time_step)}"


def verify_token(purpose: str, token: str) -> uuid.UUID | None:
    """Returns the user_id if `token` is a valid, unexpired signature for
    `purpose`, else None - never raises on malformed input.
    """
    try:
        user_id_str, time_step_str, signature = token.split(".", 2)
        user_id = uuid.UUID(user_id_str)
        time_step = int(time_step_str)
    except (ValueError, AttributeError):
        return None

    current_step = _time_step()
    if time_step > current_step or time_step < current_step - _WINDOW_LEEWAY:
        return None
    expected = _sign(purpose, user_id, time_step)
    if not secrets.compare_digest(expected, signature):
        return None
    return user_id


def expires_at(token: str) -> datetime | None:
    """When `token` stops verifying (end of its last accepted window), or
    None if it isn't shaped like a token. Callers that make a token
    single-use keep the "used" record until then."""
    try:
        time_step = int(token.split(".", 2)[1])
    except (ValueError, IndexError, AttributeError):
        return None
    return datetime.fromtimestamp((time_step + _WINDOW_LEEWAY + 1) * _WINDOW_SECONDS, tz=UTC)
