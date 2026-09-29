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
# of its own. Rather than truncate (which silently dropped real content -
# reported 2026-09-30 against a "people who might help" reply cut off
# mid-link), a body over the limit is split into several messages instead,
# so nothing is ever lost, just delivered as more than one WhatsApp message.
MAX_BODY_LENGTH = 1600


def _split_into_chunks(body: str, limit: int) -> list[str]:
    if len(body) <= limit:
        return [body]
    chunks = []
    remaining = body
    while len(remaining) > limit:
        # Prefer the last paragraph/line/word boundary within the limit,
        # so a chunk break doesn't land mid-sentence or mid-word when a
        # reasonable place to split exists; only a single "word" longer
        # than the whole limit forces a hard cut.
        cut = remaining.rfind("\n\n", 0, limit)
        if cut <= 0:
            cut = remaining.rfind("\n", 0, limit)
        if cut <= 0:
            cut = remaining.rfind(" ", 0, limit)
        if cut <= 0:
            cut = limit
        chunks.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip()
    if remaining:
        chunks.append(remaining)
    return chunks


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
    client = Client(settings.account_sid, settings.auth_token)
    for chunk in _split_into_chunks(body, MAX_BODY_LENGTH):
        try:
            client.messages.create(to=to_wire, from_=from_wire, body=chunk)
        except TwilioException:
            logger.error(
                "failed to send WhatsApp reply", exc_info=True,
                extra={"to_number": to_number},
            )
            return
