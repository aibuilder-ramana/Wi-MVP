"""Phone-number one-time-code login: generate_and_send_otp + verify_otp are
the only two entry points main.py's /auth/otp/* routes (and account
deletion's re-check) need.

Each code is 6 random digits from `secrets` (CASA 1.3.3), stored only as
an HMAC in Postgres (auth.store, table auth_login_codes) with a 5-minute
expiry (1.3.1). It works once: a correct guess deletes it, and so do
MAX_CODE_ATTEMPTS wrong ones (1.3.2, 1.3.4). Asking again replaces the
previous code. On top of that, per-phone limits on sends and verifies.

Sent as a real WhatsApp message through the approved wi_otp_v1
AUTHENTICATION template (deliverable outside the 24h window), never
returned in an API response. The template's code_expiration_minutes
matches CODE_TTL (5 min) - keep them in sync.
"""
import asyncio
import logging
import secrets
from datetime import UTC, datetime, timedelta

from wi_common.utils.phone import normalize_phone_number
from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig, Sent
from wi_web_service.auth import store
from wi_web_service.auth.rate_limit import check_and_increment

logger = logging.getLogger("wi_web_service.otp")

_whatsapp_client = MetaWhatsAppClient(MetaWhatsAppConfig())


class OTPSendFailed(Exception):
    """Raised when the code was generated but the real WhatsApp send
    itself failed - distinct from OTPRateLimited, so main.py can surface
    a "try again" message instead of pretending a code went out."""

CODE_LENGTH = 6
CODE_TTL = timedelta(minutes=5)
MAX_CODE_ATTEMPTS = store.MAX_CODE_ATTEMPTS

MAX_SENDS_PER_HOUR = 5
MAX_VERIFY_ATTEMPTS_PER_HOUR = 10


class OTPRateLimited(Exception):
    """Raised when a phone number has requested/attempted too many codes recently."""


class OTPInvalid(Exception):
    """Raised for a wrong or expired code."""


def _now() -> datetime:
    return datetime.now(UTC)


def _new_code() -> str:
    return f"{secrets.randbelow(10 ** CODE_LENGTH):0{CODE_LENGTH}d}"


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

    code = _new_code()
    await store.current().save_code(phone_number, code, _now() + CODE_TTL)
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

    outcome = await store.current().check_code(phone_number, submitted_code.strip(), _now())
    if outcome == "ok":
        return
    # Failed sign-ins are security events (ASVS 7.2.1); the logger masks
    # the phone number (wi_common.utils.pii).
    logger.warning("OTP verify failed for %s", phone_number)
    raise OTPInvalid("Incorrect or expired code")
