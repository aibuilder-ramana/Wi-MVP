"""Phone-number one-time-code login: generate_and_send_otp + verify_otp are
the only two entry points main.py's /auth/otp/* routes need.

Stateless scheme (2026-10, Twilio removed): HMAC(otp_secret_key,
phone_number + current 5-minute time window), the same idea TOTP
authenticator apps use. verify_otp recomputes the same value and
compares - nothing stored, nothing to look up. The code is handed
straight back to the caller instead of being sent anywhere - there is no
real SMS/WhatsApp delivery; the caller (main.py) is responsible for
getting it to the user. The in-process rate limiter below still applies.
"""
import hashlib
import hmac
import logging
import secrets
import time
from typing import Optional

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


async def generate_and_send_otp(raw_phone_number: str) -> Optional[str]:
    """Always returns the code directly - there is no real delivery
    mechanism (see module docstring). The caller is responsible for
    getting it to the user (today: handed back in the API response).
    """
    phone_number = normalize_phone_number(raw_phone_number)

    allowed = await check_and_increment(
        f"otp_send:{phone_number}", MAX_SENDS_PER_HOUR, 3600
    )
    if not allowed:
        logger.info("OTP send rate limit hit for %s", phone_number)
        raise OTPRateLimited("Too many codes requested for this number. Please wait a while and try again.")

    return _compute_code(phone_number, _time_step())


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
    raise OTPInvalid("Incorrect or expired code")
