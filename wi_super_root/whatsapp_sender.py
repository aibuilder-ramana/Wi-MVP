"""Outbound WhatsApp send via Twilio's REST API - the async half of the
reply flow (see main.py's whatsapp_webhook docstring for why the answer
isn't just returned inline as TwiML anymore).
"""
import logging

from twilio.base.exceptions import TwilioException
from twilio.rest import Client

from .config import get_settings

logger = logging.getLogger("wi_super_root.whatsapp_sender")

# Twilio rejects a message body over 1600 characters outright (error 21617)
# rather than splitting it - observed for real against the "raw facts dump"
# fallback answer_query uses when synthesis fails, which has no length cap
# of its own. Truncating here is the last line of defense regardless of
# which caller or answer path produced the text.
MAX_BODY_LENGTH = 1600
_TRUNCATION_SUFFIX = "… (truncated)"


def _fit_to_limit(body: str) -> str:
    if len(body) <= MAX_BODY_LENGTH:
        return body
    return body[: MAX_BODY_LENGTH - len(_TRUNCATION_SUFFIX)] + _TRUNCATION_SUFFIX


def send_whatsapp_message(to_number: str, body: str) -> None:
    settings = get_settings().twilio
    if not (settings.account_sid and settings.auth_token and settings.from_number):
        logger.warning(
            "Twilio outbound isn't configured - can't send the async reply",
            extra={"to_number": to_number},
        )
        return

    to_wire = to_number if to_number.startswith("whatsapp:") else f"whatsapp:{to_number}"
    from_wire = (
        settings.from_number
        if settings.from_number.startswith("whatsapp:")
        else f"whatsapp:{settings.from_number}"
    )
    try:
        Client(settings.account_sid, settings.auth_token).messages.create(
            to=to_wire, from_=from_wire, body=_fit_to_limit(body),
        )
    except TwilioException:
        logger.error(
            "failed to send WhatsApp reply", exc_info=True,
            extra={"to_number": to_number},
        )
