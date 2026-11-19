"""Phone-number one-time-code login: generate_and_send_otp + verify_otp are
the only two entry points main.py's /auth/otp/* routes need.

Stateless scheme (2026-10, Twilio removed): HMAC(otp_secret_key,
phone_number + current 5-minute time window), the same idea TOTP
authenticator apps use. verify_otp recomputes the same value and
compares - nothing stored, nothing to look up.

Real delivery (2026-10-26) - the code is sent as a real WhatsApp message
via the shared wi_meta client (same Meta Business number wi_super_root/
wi_demo/wi_connectors already send through), not handed back in the API
response anymore - doing that made the "OTP" purely cosmetic, since
anyone calling the endpoint could read the code directly without ever
touching the phone. generate_and_send_otp now returns None on success
(nothing left for the caller to do with) and raises if the real send
itself fails, so a WhatsApp outage surfaces as a real error instead of a
silent fake success.

Sent via the approved wi_otp_v1 AUTHENTICATION template (2026-10-31),
not a free-form text message - a free-form send only works within an
open 24h customer-service window (the user messaged Wi recently), which
a first-time web login has no reason to have. An AUTHENTICATION template
is deliverable to anyone regardless of that window, same as any
template. code_expiration_minutes on the template is set to match
WINDOW_SECONDS below (5 min) - keep them in sync if either changes.
"""
import asyncio
import hashlib
import hmac
import logging
import secrets
import time

from wi_common.utils.phone import normalize_phone_number
from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig, Sent

from ..config import get_settings
from .rate_limit import check_and_increment

logger = logging.getLogger("wi_web_service.otp")

_whatsapp_client = MetaWhatsAppClient(MetaWhatsAppConfig())


class OTPSendFailed(Exception):
    """Raised when the code was generated but the real WhatsApp send
    itself failed - distinct from OTPRateLimited, so main.py can surface
    a "try again" message instead of pretending a code went out."""

CODE_LENGTH = 6
WINDOW_SECONDS = 5 * 60
# Also accept the previous window - a code sent right before a window
# boundary shouldn't fail just because verification happens a few seconds
# into the next one. Net effective validity: 5-10 minutes, not 5-15.
WINDOW_LEEWAY = 1

MAX_SENDS_PER_HOUR = 5
MAX_VERIFY_ATTEMPTS_PER_HOUR = 10


class OTPRateLimited(Exception):
    """Raised when a phone number has requested/attempted too many codes recently."""


class OTPInvalid(Exception):
    """Raised for a wrong or expired code."""


def _time_step(window_seconds: int = WINDOW_SECONDS) -> int:
    return int(time.time() // window_seconds)


def _compute_code(phone_number: str, time_step: int) -> str:
    secret = get_settings().session.otp_secret_key.encode("utf-8")
    message = f"{phone_number}:{time_step}".encode()
    digest = hmac.new(secret, message, hashlib.sha256).digest()
    # Standard HOTP-style truncation: take the last 4 bytes as an integer,
    # mod 10**CODE_LENGTH - not a security-sensitive step (the digest
    # itself is what makes this unforgeable), just how a 32-byte hash
    # becomes a 6-digit number.
    number = int.from_bytes(digest[-4:], "big") % (10 ** CODE_LENGTH)
    return str(number).zfill(CODE_LENGTH)


async def generate_and_send_otp(raw_phone_number: str) -> None:
    """Sends the code as a real WhatsApp message - raises OTPSendFailed if
    that send itself fails (e.g. the number has no WhatsApp, or a Meta
    API outage), rather than silently reporting success. Returns nothing -
    the code is never handed back to the caller (see module docstring for
    why that made the whole scheme cosmetic).
    """
    phone_number = normalize_phone_number(raw_phone_number)

    allowed = await check_and_increment(
        f"otp_send:{phone_number}", MAX_SENDS_PER_HOUR, 3600
    )
    if not allowed:
        logger.info("OTP send rate limit hit for %s", phone_number)
        raise OTPRateLimited("Too many codes requested for this number. Please wait a while and try again.")

    code = _compute_code(phone_number, _time_step())
    # Meta's Send API expects digits only, no leading "+" - matches the
    # format every inbound from_number already arrives in throughout this
    # codebase; normalize_phone_number always adds "+" for E.164 storage/
    # comparison, so strip it back off just for this one call.
    to_number = phone_number.lstrip("+")
    result = await asyncio.to_thread(
        _whatsapp_client.send_otp_template, to_number, "wi_otp_v1", "en", code,
    )
    if not isinstance(result, Sent):
        logger.error("OTP WhatsApp send failed for %s: %r", phone_number, result)
        raise OTPSendFailed("Could not send the code over WhatsApp - please try again in a moment.")


async def verify_otp(raw_phone_number: str, submitted_code: str) -> None:
    phone_number = normalize_phone_number(raw_phone_number)

    allowed = await check_and_increment(
        f"otp_verify:{phone_number}", MAX_VERIFY_ATTEMPTS_PER_HOUR, 3600
    )
    if not allowed:
        logger.info("OTP verify rate limit hit for %s", phone_number)
        raise OTPRateLimited("Too many incorrect attempts. Please wait a while, or request a new code.")

    submitted = submitted_code.strip()
    current_step = _time_step()
    for step in range(current_step, current_step - WINDOW_LEEWAY - 1, -1):
        expected = _compute_code(phone_number, step)
        if secrets.compare_digest(expected, submitted):
            return
    # Failed sign-ins are security events (ASVS 7.2.1); the logger masks
    # the phone number (wi_common.utils.pii).
    logger.warning("OTP verify failed for %s", phone_number)
    raise OTPInvalid("Incorrect or expired code")
