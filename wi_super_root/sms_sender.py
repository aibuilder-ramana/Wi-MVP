"""Outbound SMS send via Twilio's REST API - the SMS counterpart to
whatsapp_sender.py's send_whatsapp_message, called from the same
_answer_and_reply background task in main.py but for the /webhooks/sms
path. Reuses whatsapp_sender's chunking helper directly: Twilio's 1600-
character body cap (error 21617) is identical for SMS and WhatsApp, so
there's no reason for a second copy of that logic to exist.
"""
import logging

from twilio.base.exceptions import TwilioException
from twilio.rest import Client

from .config import get_settings
from .whatsapp_sender import MAX_BODY_LENGTH, _split_into_chunks

logger = logging.getLogger("wi_super_root.sms_sender")


def send_sms_message(to_number: str, body: str) -> None:
    settings = get_settings().twilio
    if not (settings.account_sid and settings.auth_token and settings.sms_from_number):
        logger.warning(
            "Twilio SMS outbound isn't configured - can't send the async reply",
            extra={"to_number": to_number},
        )
        return

    client = Client(settings.account_sid, settings.auth_token)
    for chunk in _split_into_chunks(body, MAX_BODY_LENGTH):
        try:
            client.messages.create(to=to_number, from_=settings.sms_from_number, body=chunk)
        except TwilioException:
            logger.error(
                "failed to send SMS reply", exc_info=True,
                extra={"to_number": to_number},
            )
            return
