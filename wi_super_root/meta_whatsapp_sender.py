"""Outbound sends for the direct Meta Graph API WhatsApp integration -
separate from whatsapp_sender.py (Twilio), see config.py's MetaWhatsAppConfig
docstring for why these two paths coexist rather than one replacing the
other.
"""
import logging
from typing import List, TypedDict

import httpx

from .config import get_settings

logger = logging.getLogger("wi_super_root.meta_whatsapp_sender")


class ListRow(TypedDict):
    id: str
    title: str
    description: str


def _graph_url(path: str) -> str:
    settings = get_settings().meta_whatsapp
    return f"https://graph.facebook.com/{settings.api_version}/{settings.phone_number_id}/{path}"


def _post(payload: dict) -> None:
    settings = get_settings().meta_whatsapp
    if not settings.access_token or not settings.phone_number_id:
        logger.warning("META_WHATSAPP_ACCESS_TOKEN/PHONE_NUMBER_ID not configured - skipping send")
        return

    response = httpx.post(
        _graph_url("messages"),
        headers={"Authorization": f"Bearer {settings.access_token}"},
        json=payload,
        timeout=20.0,
    )
    if response.is_error:
        logger.error(
            "meta whatsapp send failed",
            extra={"status_code": response.status_code, "response_body": response.text},
        )
    response.raise_for_status()


def send_template_message(to_number: str, template_name: str, language_code: str = "en_US") -> None:
    """Business-initiated send - only kind allowed to open a conversation
    cold, and only once Meta has approved template_name.
    """
    _post({
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "template",
        "template": {"name": template_name, "language": {"code": language_code}},
    })


def send_list_message(to_number: str, body_text: str, button_text: str, rows: List[ListRow]) -> None:
    """Free-form interactive list - only deliverable inside an open 24h
    session (i.e. in reply to an inbound message/button tap), never as the
    cold opener.
    """
    _post({
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "body": {"text": body_text},
            "action": {
                "button": button_text,
                "sections": [{"rows": rows}],
            },
        },
    })


def send_text_message(to_number: str, body: str) -> None:
    _post({
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "text",
        "text": {"body": body},
    })


class CarouselCard(TypedDict):
    image_url: str
    body_text: str
    button_text: str
    button_url: str


def send_carousel_message(to_number: str, body_text: str, cards: List[CarouselCard]) -> None:
    """Free-form interactive media carousel - same 24h-window rule as
    send_list_message. Every card uses a URL button (not quick-reply),
    since Meta requires identical button type/count across all cards in
    one carousel and a URL button needs no webhook round-trip to handle a
    tap - it just opens button_url (here, a wa.me direct-chat link, same
    _DEMO_CONTACT_NUMBER pattern as answer_pipeline._attach_contact_links)
    the same way a quick-reply would need its own handler added.

    2-10 cards required by the API; card_index is assigned by position,
    matching the order cards are passed in.
    """
    _post({
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "interactive",
        "interactive": {
            "type": "carousel",
            "body": {"text": body_text},
            "action": {
                "cards": [
                    {
                        "card_index": index,
                        "type": "cta_url",
                        "header": {"type": "image", "image": {"link": card["image_url"]}},
                        "body": {"text": card["body_text"]},
                        "action": {
                            "name": "cta_url",
                            "parameters": {
                                "display_text": card["button_text"],
                                "url": card["button_url"],
                            },
                        },
                    }
                    for index, card in enumerate(cards)
                ],
            },
        },
    })
