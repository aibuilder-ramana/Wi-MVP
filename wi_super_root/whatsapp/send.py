"""Outbound send for the direct Meta Graph API WhatsApp integration -
placed in tools/ per explicit direction, even though it's not an LLM-
selectable @tool (sending the final reply always happens, it's never the
LLM's own judgment call to make) - this is the one place that actually
calls out to Meta, used by whatsapp/webhook.py after the agent has already
produced its answer.

Thin wrapper around wi_meta's shared client, bound to this service's own
config - the actual Graph API request-building (text, typing indicator,
carousels) lives there now, not duplicated here.
"""
import logging
from typing import Any

from wi_meta import MAX_REPLY_BUTTONS, CarouselCard, CarouselReplyCard, MetaWhatsAppClient, ReplyButton, SendResult, Sent
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.tools.meta")

_client = MetaWhatsAppClient(get_settings().meta_whatsapp)

__all__ = [
    "CarouselCard",
    "CarouselReplyCard",
    "ReplyButton",
    "mark_read_with_typing_indicator",
    "send_carousel_message",
    "send_carousel_template",
    "send_cta_url_card",
    "send_reply_buttons_message",
    "send_reply_carousel_message",
    "send_text_message",
]


def send_text_message(to_number: str, body: str) -> str | None:
    return _client.send_text_message(to_number, body)


def mark_read_with_typing_indicator(message_id: str) -> None:
    _client.mark_read_with_typing_indicator(message_id)


def send_carousel_message(to_number: str, body_text: str, cards: list[CarouselCard]) -> str | None:
    return _client.send_carousel_message(to_number, body_text, cards)


def send_carousel_template(to_number: str, name: str, language: str, cards: list[dict[str, Any]]) -> SendResult:
    """An approved carousel template (see wi_meta's send_carousel_template).
    Returns the SendResult so the caller can fall back when it isn't Sent."""
    return _client.send_carousel_template(to_number, name, language, cards)


def send_cta_url_card(to_number: str, image_url: str, body_text: str, button_text: str, url: str) -> str | None:
    return _client.send_cta_url_card(to_number, image_url, body_text, button_text, url)


def send_reply_carousel_message(
    to_number: str, body_text: str, cards: list[CarouselReplyCard],
) -> str | None:
    return _client.send_reply_carousel_message(to_number, body_text, cards)


LIST_BUTTON = "Choose"


def send_reply_buttons_message(to_number: str, body: str, buttons: list[ReplyButton]) -> str | None:
    """Free-form reply buttons (1-3); more go out as a list ("Choose" opens
    them - "Is this about one of these?" with every waiting item). Returns
    the wamid, or None when the send did not go through - callers fall back
    to a plain text send so the user still sees the message."""
    if len(buttons) > MAX_REPLY_BUTTONS:
        result = _client.send_list(to_number, body, LIST_BUTTON, buttons)
    else:
        result = _client.send_reply_buttons(to_number, body, [{"id": b["id"], "title": b["title"]} for b in buttons])
    if isinstance(result, Sent):
        return result.wamid
    logger.error("reply buttons send did not complete", extra={"to_number": to_number, "result": repr(result)})
    return None
