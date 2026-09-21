"""Phone-number one-time-code login: generate_and_send_otp + verify_otp are
the only two entry points main.py's /auth/otp/* routes need.

Real delivery goes through Twilio Verify (settings.twilio.verify_service_sid)
rather than this codebase generating/sending its own code - Verify owns
code generation, expiry, and single-use matching on Twilio's side, and its
WhatsApp channel sends through a pre-approved authentication template
instead of a freeform message (which WhatsApp would otherwise reject for a
cold OTP to someone who hasn't messaged first). Which channel it sends
through - WhatsApp today, SMS later - is settings.twilio.otp_channel, a
config flip rather than a code change.

Dev mode (no verify_service_sid configured) falls back to the old
stateless scheme: HMAC(otp_secret_key, phone_number + current 5-minute
time window), the same idea TOTP authenticator apps use. verify_otp
recomputes the same value and compares - nothing stored, nothing to look
up, and the code is handed straight back to the caller instead of being
sent anywhere. The in-process rate limiter below applies either way.
"""
import hashlib
import hmac
import logging
import secrets
import time
from typing import Optional

from twilio.base.exceptions import TwilioException
from twilio.rest import Client

from wi_data_access.utils.phone import normalize_phone_number

from ..config import get_settings
from .rate_limit import check_and_increment

logger = logging.getLogger("wi_web_service.otp")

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


class OTPDeliveryFailed(Exception):
    """Raised when Twilio itself rejects or fails to send the SMS (bad/
    missing credentials, invalid from_number, carrier rejection, ...) -
    kept distinct from OTPInvalid/OTPRateLimited so callers can return a
    503-style "delivery unavailable" instead of a client-error status.
    """


def _time_step(window_seconds: int = WINDOW_SECONDS) -> int:
    return int(time.time() // window_seconds)


def _compute_code(phone_number: str, time_step: int) -> str:
    secret = get_settings().session.otp_secret_key.encode("utf-8")
    message = f"{phone_number}:{time_step}".encode("utf-8")
    digest = hmac.new(secret, message, hashlib.sha256).digest()
    # Standard HOTP-style truncation: take the last 4 bytes as an integer,
    # mod 10**CODE_LENGTH - not a security-sensitive step (the digest
    # itself is what makes this unforgeable), just how a 32-byte hash
    # becomes a 6-digit number.
    number = int.from_bytes(digest[-4:], "big") % (10 ** CODE_LENGTH)
    return str(number).zfill(CODE_LENGTH)


def _verify_wire_number(phone_number: str, channel: str) -> str:
    """Verify's WhatsApp channel requires the "whatsapp:" wire prefix on
    `to` (same convention as wi_super_root's own outbound sends) - plain
    E.164 for every other channel.
    """
    if channel == "whatsapp" and not phone_number.startswith("whatsapp:"):
        return f"whatsapp:{phone_number}"
    return phone_number


async def generate_and_send_otp(raw_phone_number: str) -> Optional[str]:
    """Returns the code only when Twilio Verify isn't configured (dev mode)
    - the real-Verify path returns None since the whole point there is that
    the code only ever reaches the user's phone. The instant
    TWILIO_ACCOUNT_SID/AUTH_TOKEN/VERIFY_SERVICE_SID are set, this silently
    stops applying and every caller falls back to real delivery
    automatically.
    """
    phone_number = normalize_phone_number(raw_phone_number)

    allowed = await check_and_increment(
        f"otp_send:{phone_number}", MAX_SENDS_PER_HOUR, 3600
    )
    if not allowed:
        raise OTPRateLimited(f"Too many OTP requests for {phone_number}")

    settings = get_settings().twilio
    if not (settings.account_sid and settings.auth_token and settings.verify_service_sid):
        code = _compute_code(phone_number, _time_step())
        logger.warning(
            "Twilio Verify isn't configured - returning the OTP for %s directly instead of sending it.",
            phone_number,
        )
        return code

    try:
        client = Client(settings.account_sid, settings.auth_token)
        client.verify.v2.services(settings.verify_service_sid).verifications.create(
            to=_verify_wire_number(phone_number, settings.otp_channel),
            channel=settings.otp_channel,
        )
    except TwilioException as error:
        logger.error("Twilio Verify failed to send an OTP to %s: %s", phone_number, error)
        raise OTPDeliveryFailed("Could not send the verification code - try again shortly") from error
    return None


async def verify_otp(raw_phone_number: str, submitted_code: str) -> None:
    phone_number = normalize_phone_number(raw_phone_number)

    allowed = await check_and_increment(
        f"otp_verify:{phone_number}", MAX_VERIFY_ATTEMPTS_PER_HOUR, 3600
    )
    if not allowed:
        raise OTPRateLimited(f"Too many verification attempts for {phone_number}")

    submitted = submitted_code.strip()
    settings = get_settings().twilio
    if not (settings.account_sid and settings.auth_token and settings.verify_service_sid):
        current_step = _time_step()
        for step in range(current_step, current_step - WINDOW_LEEWAY - 1, -1):
            expected = _compute_code(phone_number, step)
            if secrets.compare_digest(expected, submitted):
                return
        raise OTPInvalid("Incorrect or expired code")

    try:
        client = Client(settings.account_sid, settings.auth_token)
        check = client.verify.v2.services(settings.verify_service_sid).verification_checks.create(
            to=_verify_wire_number(phone_number, settings.otp_channel),
            code=submitted,
        )
    except TwilioException as error:
        # Twilio 404s a check against an expired/already-consumed/nonexistent
        # verification - same "wrong or expired code" outcome as far as the
        # caller's concerned, not a delivery failure.
        logger.info("Twilio Verify check failed for %s: %s", phone_number, error)
        raise OTPInvalid("Incorrect or expired code") from error

    if check.status != "approved":
        raise OTPInvalid("Incorrect or expired code")
