"""Outbound send for the direct Meta Graph API WhatsApp integration -
placed in tools/ per explicit direction, even though it's not an LLM-
selectable @tool (sending the final reply always happens, it's never the
LLM's own judgment call to make) - this is the one place that actually
calls out to Meta, used by meta_webhook.py after the agent has already
produced its answer.

Trimmed down (2026-10, when wi_super_root became agent-only) from the old
meta/sender.py, then partially revived (2026-10, same day) once the demo
branch started producing real Circle/Social recommendations again -
mark_read_with_typing_indicator/send_carousel_message/
send_reply_carousel_message are copied forward from that old file
unchanged (proven correct there); group/list/template sends are not
revived - still out of scope.
"""
import logging
from typing import List, TypedDict

import httpx

from ..config import get_settings

logger = logging.getLogger("wi_super_root.agent.tools.meta_tool")


def _graph_url(path: str) -> str:
    settings = get_settings().meta_whatsapp
    return f"https://graph.facebook.com/{settings.api_version}/{settings.phone_number_id}/{path}"


def _post(payload: dict) -> dict | None:
    """POSTs to the business phone number's /messages endpoint. Returns
    the parsed JSON body, or None if the send failed or credentials
    aren't configured (callers that chain sends just skip waiting on a
    None).
    """
    settings = get_settings().meta_whatsapp
    if not settings.access_token or not settings.phone_number_id:
        logger.warning("META_WHATSAPP_ACCESS_TOKEN/PHONE_NUMBER_ID not configured - skipping send")
        return None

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
        return None
    response.raise_for_status()
    return response.json()


def _post_for_wamid(payload: dict) -> str | None:
    """Like _post, but extracts the sent message's own wamid from the
    response ({"messages": [{"id": "wamid...."}]}, the standard Graph API
    send-response shape).
    """
    response = _post(payload)
    if not response:
        return None
    messages = response.get("messages") or []
    return messages[0]["id"] if messages else None


def send_text_message(to_number: str, body: str) -> str | None:
    """Returns the sent message's wamid, or None if the send failed."""
    return _post_for_wamid({
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "text",
        "text": {"body": body},
    })


def mark_read_with_typing_indicator(message_id: str) -> None:
    """Marks the inbound message read and shows WhatsApp's native
    "typing..." indicator under Wi's name - dismissed automatically once
    we send a reply, or after 25 seconds, whichever comes first (Meta's
    own limit, not configurable). No text fallback ack for a slow
    answer - the indicator is the only signal shown while processing,
    for however long it takes.
    """
    _post({
        "messaging_product": "whatsapp",
        "status": "read",
        "message_id": message_id,
        "typing_indicator": {"type": "text"},
    })


class CarouselCard(TypedDict):
    image_url: str
    body_text: str
    button_text: str
    button_url: str


def send_carousel_message(to_number: str, body_text: str, cards: List[CarouselCard]) -> str | None:
    """Free-form interactive media carousel - only deliverable inside an
    open 24h session (i.e. in reply to an inbound message), never as a
    cold opener. Every card uses a URL button (not quick-reply), since
    Meta requires identical button type/count across all cards in one
    carousel and a URL button needs no webhook round-trip to handle a
    tap - it just opens button_url (here, a wa.me direct-chat link).

    2-10 cards required by the API; card_index is assigned by position,
    matching the order cards are passed in. Returns the sent message's
    wamid, or None if the send failed.
    """
    return _post_for_wamid({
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


class ReplyButton(TypedDict):
    id: str
    title: str


class CarouselReplyCard(TypedDict):
    image_url: str
    body_text: str
    buttons: List[ReplyButton]


def send_reply_carousel_message(to_number: str, body_text: str, cards: List[CarouselReplyCard]) -> str | None:
    """Media carousel variant with quick-reply buttons per card (e.g.
    Yes/No) instead of a URL button - see send_carousel_message's
    docstring for the cta_url variant and the API's own "identical button
    type/count across every card" constraint, which still applies here
    (card-level "type" stays "cta_url" even for quick-reply cards - an
    odd but verified field name, not a typo). A tap arrives the same way
    a plain reply-buttons tap does: message.interactive.button_reply.
    Returns the sent message's wamid, or None if the send failed.
    """
    return _post_for_wamid({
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
                            "buttons": [
                                {"type": "quick_reply", "quick_reply": {"id": b["id"], "title": b["title"]}}
                                for b in card["buttons"]
                            ],
                        },
                    }
                    for index, card in enumerate(cards)
                ],
            },
        },
    })
