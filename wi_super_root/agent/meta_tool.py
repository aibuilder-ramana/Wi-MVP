"""Outbound send for the direct Meta Graph API WhatsApp integration -
placed in tools/ per explicit direction, even though it's not an LLM-
selectable @tool (sending the final reply always happens, it's never the
LLM's own judgment call to make) - this is the one place that actually
calls out to Meta, used by meta_webhook.py after the agent has already
produced its answer.

Thin wrapper around wi_meta's shared client, bound to this service's own
config - the actual Graph API request-building (text, typing indicator,
carousels) lives there now, not duplicated here.
"""
from wi_meta import CarouselCard, CarouselReplyCard, MetaWhatsAppClient, ReplyButton

from ..config import get_settings

_client = MetaWhatsAppClient(get_settings().meta_whatsapp)

__all__ = [
    "CarouselCard",
    "CarouselReplyCard",
    "ReplyButton",
    "mark_read_with_typing_indicator",
    "send_carousel_message",
    "send_reply_carousel_message",
    "send_text_message",
]


def send_text_message(to_number: str, body: str) -> str | None:
    return _client.send_text_message(to_number, body)


def mark_read_with_typing_indicator(message_id: str) -> None:
    _client.mark_read_with_typing_indicator(message_id)


def send_carousel_message(to_number: str, body_text: str, cards: list[CarouselCard]) -> str | None:
    return _client.send_carousel_message(to_number, body_text, cards)


def send_reply_carousel_message(
    to_number: str, body_text: str, cards: list[CarouselReplyCard],
) -> str | None:
    return _client.send_reply_carousel_message(to_number, body_text, cards)
