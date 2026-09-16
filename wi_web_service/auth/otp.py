"""Phone-number one-time-code login: generate_and_send_otp + verify_otp are
the only two entry points main.py's /auth/otp/* routes need.

Stateless by design - no Redis, no database row, nothing stored or
expired anywhere. The code is deterministic: HMAC(otp_secret_key,
phone_number + current 5-minute time window), the same idea TOTP
authenticator apps use, just keyed by phone number instead of a
per-account secret. verify_otp recomputes the same value and compares -
there is nothing to look up. Trade-off, accepted for now: without a
stored record, a code can't be marked single-use or attempt-limited on
its own - the in-process rate limiter below is what stands in for that
until Redis-backed storage replaces it (see rate_limit.py's docstring).
"""
import hashlib
import hmac
import secrets
import time

from twilio.rest import Client

from wi_data_access.utils.phone import normalize_phone_number

from ..config import get_settings
from .rate_limit import check_and_increment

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


async def generate_and_send_otp(raw_phone_number: str) -> None:
    phone_number = normalize_phone_number(raw_phone_number)

    allowed = await check_and_increment(
        f"otp_send:{phone_number}", MAX_SENDS_PER_HOUR, 3600
    )
    if not allowed:
        raise OTPRateLimited(f"Too many OTP requests for {phone_number}")

    code = _compute_code(phone_number, _time_step())

    settings = get_settings().twilio
    client = Client(settings.account_sid, settings.auth_token)
    client.messages.create(
        to=phone_number,
        from_=settings.from_number,
        body=f"Your Wi verification code is {code}. It expires in 5 minutes.",
    )


async def verify_otp(raw_phone_number: str, submitted_code: str) -> None:
    phone_number = normalize_phone_number(raw_phone_number)

    allowed = await check_and_increment(
        f"otp_verify:{phone_number}", MAX_VERIFY_ATTEMPTS_PER_HOUR, 3600
    )
    if not allowed:
        raise OTPRateLimited(f"Too many verification attempts for {phone_number}")

    submitted = submitted_code.strip()
    current_step = _time_step()
    for step in range(current_step, current_step - WINDOW_LEEWAY - 1, -1):
        expected = _compute_code(phone_number, step)
        if secrets.compare_digest(expected, submitted):
            return
    raise OTPInvalid("Incorrect or expired code")
