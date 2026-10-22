"""The one real implementation of the direct Meta Graph API WhatsApp
integration - sending text, the native typing indicator, and interactive
media carousels. Used to be copied near-identically into wi_ingestion,
wi_demo, and wi_super_root (each its own small sender module calling the
same endpoints the same way); centralized here so there's exactly one
place that knows the actual Graph API request shapes.

Takes a MetaWhatsAppConfig explicitly rather than reading settings
itself - each service still owns its own config instance (same env vars,
read independently per deployment), this client just doesn't know or
care which service is holding it.
"""
import logging
from typing import List, Optional, TypedDict

import httpx

from .config import MetaWhatsAppConfig

logger = logging.getLogger("wi_meta.client")


class CarouselCard(TypedDict):
    image_url: str
    body_text: str
    button_text: str
    button_url: str


class ReplyButton(TypedDict):
    id: str
    title: str


class CarouselReplyCard(TypedDict):
    image_url: str
    body_text: str
    buttons: List[ReplyButton]


class MetaWhatsAppClient:
    def __init__(self, config: MetaWhatsAppConfig):
        self._config = config

    def _graph_url(self, path: str) -> str:
        return f"https://graph.facebook.com/{self._config.api_version}/{self._config.phone_number_id}/{path}"

    def _post(self, payload: dict) -> Optional[dict]:
        """POSTs to the business phone number's /messages endpoint. Returns
        the parsed JSON body, or None if the send failed or credentials
        aren't configured (callers that chain sends just skip waiting on a
        None).
        """
        if not self._config.access_token or not self._config.phone_number_id:
            logger.warning("META_WHATSAPP_ACCESS_TOKEN/PHONE_NUMBER_ID not configured - skipping send")
            return None

        response = httpx.post(
            self._graph_url("messages"),
            headers={"Authorization": f"Bearer {self._config.access_token}"},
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

    def _post_for_wamid(self, payload: dict) -> Optional[str]:
        """Like _post, but extracts the sent message's own wamid from the
        response ({"messages": [{"id": "wamid...."}]}, the standard Graph API
        send-response shape).
        """
        response = self._post(payload)
        if not response:
            return None
        messages = response.get("messages") or []
        return messages[0]["id"] if messages else None

    def send_text_message(self, to_number: str, body: str) -> Optional[str]:
        """Returns the sent message's wamid, or None if the send failed."""
        return self._post_for_wamid({
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "text",
            "text": {"body": body},
        })

    def mark_read_with_typing_indicator(self, message_id: str) -> None:
        """Marks the inbound message read and shows WhatsApp's native
        "typing..." indicator under Wi's name - dismissed automatically once
        we send a reply, or after 25 seconds, whichever comes first (Meta's
        own limit, not configurable). No text fallback ack for a slow
        answer - the indicator is the only signal shown while processing,
        for however long it takes.
        """
        self._post({
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": message_id,
            "typing_indicator": {"type": "text"},
        })

    def send_carousel_message(
        self, to_number: str, body_text: str, cards: List[CarouselCard],
    ) -> Optional[str]:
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
        return self._post_for_wamid({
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

    def send_reply_carousel_message(
        self, to_number: str, body_text: str, cards: List[CarouselReplyCard],
    ) -> Optional[str]:
        """Media carousel variant with quick-reply buttons per card (e.g.
        Yes/No) instead of a URL button - see send_carousel_message's
        docstring for the cta_url variant and the API's own "identical button
        type/count across every card" constraint, which still applies here
        (card-level "type" stays "cta_url" even for quick-reply cards - an
        odd but verified field name, not a typo). A tap arrives the same way
        a plain reply-buttons tap does: message.interactive.button_reply.
        Returns the sent message's wamid, or None if the send failed.
        """
        return self._post_for_wamid({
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
