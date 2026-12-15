"""The one real implementation of the direct Meta Graph API WhatsApp
integration - sending text, the native typing indicator, and interactive
media carousels. Used to be copied near-identically into wi_connectors,
wi_demo, and wi_super_root (each its own small sender module calling the
same endpoints the same way); centralized here so there's exactly one
place that knows the actual Graph API request shapes.

Takes a MetaWhatsAppConfig explicitly rather than reading settings
itself - each service still owns its own config instance (same env vars,
read independently per deployment), this client just doesn't know or
care which service is holding it.
"""
import logging
from typing import Any, List, NotRequired, Optional, TypedDict

import httpx

from .config import MetaWhatsAppConfig
from .results import TRANSIENT_ERROR_CODES, Rejected, SendResult, Sent, Unknown

logger = logging.getLogger("wi_meta.client")


class CarouselCard(TypedDict):
    image_url: str
    body_text: str
    button_text: str
    button_url: str


class ReplyButton(TypedDict):
    id: str
    title: str
    description: NotRequired[str]     # list rows only (send_list)
    url: NotRequired[str]             # the website only: a button that opens this page, not a tap


class CarouselReplyCard(TypedDict):
    image_url: str
    body_text: str
    buttons: list[ReplyButton]


# WhatsApp's own limits for a reply-buttons message.
MAX_REPLY_BUTTONS = 3
MAX_BUTTON_TITLE_LENGTH = 20
MAX_LIST_ROWS = 10
MAX_LIST_ROW_TITLE = 24
MAX_LIST_ROW_DESCRIPTION = 72


class MetaWhatsAppClient:
    def __init__(self, config: MetaWhatsAppConfig):
        self._config = config

    def _graph_url(self, path: str) -> str:
        return f"https://graph.facebook.com/{self._config.api_version}/{self._config.phone_number_id}/{path}"

    def _post(self, payload: dict[str, Any]) -> dict[str, Any] | None:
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
        # The Graph API answers every /messages POST with a JSON object.
        body: dict[str, Any] = response.json()
        return body

    def _post_for_wamid(self, payload: dict[str, Any]) -> str | None:
        """Like _post, but extracts the sent message's own wamid from the
        response ({"messages": [{"id": "wamid...."}]}, the standard Graph API
        send-response shape).
        """
        response = self._post(payload)
        if not response:
            return None
        messages = response.get("messages") or []
        return messages[0]["id"] if messages else None

    def _post_checked(self, payload: dict[str, Any]) -> SendResult:
        """Like _post, but never returns None or raises for a send failure
        - every outcome is Sent, Rejected (definitely not delivered) or
        Unknown (may have been delivered). A connect-phase failure is
        Rejected/retryable (the request never left this machine); a
        timeout or reset after the request was written is Unknown.
        """
        if not self._config.access_token or not self._config.phone_number_id:
            return Rejected(None, "not_configured", "META_WHATSAPP_ACCESS_TOKEN/PHONE_NUMBER_ID not configured", False)
        try:
            response = httpx.post(
                self._graph_url("messages"),
                headers={"Authorization": f"Bearer {self._config.access_token}"},
                json=payload,
                timeout=20.0,
            )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as error:
            return Rejected(None, "connect_error", type(error).__name__, True)
        except httpx.TransportError as error:
            return Unknown(type(error).__name__)

        if response.is_error:
            code, message = None, response.text[:300]
            try:
                err = (response.json() or {}).get("error") or {}
                code = err.get("code")
                message = err.get("message") or message
            except (ValueError, AttributeError):  # not JSON, or JSON that isn't {"error": {...}}
                pass
            retryable = response.status_code >= 500 or response.status_code == 429 or code in TRANSIENT_ERROR_CODES
            logger.error(
                "meta whatsapp checked send rejected",
                extra={"status_code": response.status_code, "error_code": code},
            )
            return Rejected(response.status_code, str(code) if code is not None else "http_error", message, retryable)
        try:
            messages = response.json().get("messages") or []
            wamid = messages[0]["id"]
        except (ValueError, KeyError, IndexError, AttributeError):
            return Unknown("no_message_id_in_response")
        return Sent(wamid)

    def send_reply_buttons(self, to_number: str, body: str, buttons: list[ReplyButton]) -> SendResult:
        """Free-form interactive reply buttons (1-3, titles <= 20 chars) -
        only deliverable inside an open 24h session. A tap arrives as
        message.interactive.button_reply.{id,title}.
        """
        if not 1 <= len(buttons) <= MAX_REPLY_BUTTONS:
            raise ValueError(f"reply buttons need 1-{MAX_REPLY_BUTTONS} buttons, got {len(buttons)}")
        for button in buttons:
            if len(button["title"]) > MAX_BUTTON_TITLE_LENGTH:
                raise ValueError(f"button title {button['title']!r} exceeds {MAX_BUTTON_TITLE_LENGTH} characters")
        return self._post_checked({
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": body},
                "action": {
                    "buttons": [
                        {"type": "reply", "reply": {"id": b["id"], "title": b["title"]}}
                        for b in buttons
                    ],
                },
            },
        })

    def send_list(self, to_number: str, body: str, button_text: str, rows: list[ReplyButton]) -> SendResult:
        """An interactive list: one button that opens up to 10 rows (titles <=
        24 characters, descriptions <= 72) - for a choice of more than three.
        A tap arrives as message.interactive.list_reply.{id,title}."""
        if not 1 <= len(rows) <= MAX_LIST_ROWS:
            raise ValueError(f"a list needs 1-{MAX_LIST_ROWS} rows, got {len(rows)}")
        built = []
        for row in rows:
            if len(row["title"]) > MAX_LIST_ROW_TITLE:
                raise ValueError(f"row title {row['title']!r} exceeds {MAX_LIST_ROW_TITLE} characters")
            item: dict[str, str] = {"id": row["id"], "title": row["title"]}
            if row.get("description"):
                item["description"] = str(row.get("description"))[:MAX_LIST_ROW_DESCRIPTION]
            built.append(item)
        return self._post_checked({
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "interactive",
            "interactive": {
                "type": "list",
                "body": {"text": body},
                "action": {"button": button_text[:MAX_BUTTON_TITLE_LENGTH], "sections": [{"title": "Choose one", "rows": built}]},
            },
        })

    def send_text_checked(self, to_number: str, body: str) -> SendResult:
        """Free-form text with the full outcome (Sent / Rejected with Meta's
        error code / Unknown) - only deliverable inside an open 24h
        session. send_text_message hides the error code behind a None, which
        a caller that must tell "window closed" from "try again" cannot use.
        """
        return self._post_checked({
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "text",
            "text": {"body": body},
        })

    def send_template(
        self, to_number: str, name: str, language: str,
        body_params: list[str], button_payloads: list[str] | None = None,
    ) -> SendResult:
        """An approved message template - the only thing deliverable
        outside the 24h session. body_params fill {{1}}, {{2}}... in order;
        button_payloads are the payloads of the template's quick-reply
        buttons in order. A tap arrives as message.type == "button" with
        button.payload / button.text (NOT interactive.button_reply).
        """
        components: list[dict[str, Any]] = []
        if body_params:
            components.append({
                "type": "body",
                "parameters": [{"type": "text", "text": text} for text in body_params],
            })
        for index, payload in enumerate(button_payloads or []):
            components.append({
                "type": "button",
                "sub_type": "quick_reply",
                "index": str(index),
                "parameters": [{"type": "payload", "payload": payload}],
            })
        return self._post_checked({
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "template",
            "template": {"name": name, "language": {"code": language}, "components": components},
        })

    def send_carousel_template(
        self, to_number: str, name: str, language: str, cards: list[dict[str, Any]], body_params: list[str] | None = None,
    ) -> SendResult:
        """An approved media-card carousel template (MARKETING). Each card
        is {"image_url", "body_params", "url_param"}: the header image, the
        card body's {{1}}.. values, and the suffix for the card's single URL
        button. Meta requires exactly as many cards as the template was
        created with."""
        components: list[dict[str, Any]] = []
        if body_params:
            components.append({"type": "body", "parameters": [{"type": "text", "text": t} for t in body_params]})
        components.append({
            "type": "carousel",
            "cards": [
                {
                    "card_index": index,
                    "components": [
                        {"type": "header", "parameters": [{"type": "image", "image": {"link": card["image_url"]}}]},
                        {"type": "body", "parameters": [{"type": "text", "text": t} for t in card["body_params"]]},
                        {
                            "type": "button", "sub_type": "url", "index": "0",
                            "parameters": [{"type": "text", "text": card["url_param"]}],
                        },
                    ],
                }
                for index, card in enumerate(cards)
            ],
        })
        return self._post_checked({
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "template",
            "template": {"name": name, "language": {"code": language}, "components": components},
        })

    def send_cta_url_card(
        self, to_number: str, image_url: str, body_text: str, button_text: str, url: str,
    ) -> str | None:
        """One card: an image header, body text and a single URL button (an
        interactive cta_url message). For when there is one item to show,
        since a carousel needs at least two. Session only (24h window).
        Returns the wamid, or None if the send failed."""
        return self._post_for_wamid({
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "interactive",
            "interactive": {
                "type": "cta_url",
                "header": {"type": "image", "image": {"link": image_url}},
                "body": {"text": body_text},
                "action": {"name": "cta_url", "parameters": {"display_text": button_text, "url": url}},
            },
        })

    def send_cta_url_button(self, to_number: str, body_text: str, button_text: str, url: str) -> str | None:
        """Body text and one URL button (an interactive cta_url message, no
        header). Unlike a template's URL button, which can only append a
        suffix to an approved base URL, the whole URL is ours - so a
        one-time link can carry its token in the #fragment, which browsers
        never send to a server (CASA 2.1.1). Session only (24h window).
        Returns the wamid, or None if the send failed."""
        return self._post_for_wamid({
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "interactive",
            "interactive": {
                "type": "cta_url",
                "body": {"text": body_text},
                "action": {"name": "cta_url", "parameters": {"display_text": button_text, "url": url}},
            },
        })

    def send_otp_template(self, to_number: str, name: str, language: str, code: str) -> SendResult:
        """An AUTHENTICATION-category template with a COPY_CODE button -
        Meta requires exactly one such button on every authentication
        template (confirmed live: submitting one with none, or a
        different button type, is rejected outright). Deliberately a
        separate method from send_template rather than overloading its
        button_payloads param: the code fills BOTH the body's {{1}} and
        the button's own parameter, a different shape from quick-reply's
        per-button distinct payloads, and Meta's copy-code button is
        still, under the hood, sub_type "url" at send time - not
        "quick_reply".
        """
        return self._post_checked({
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "template",
            "template": {
                "name": name,
                "language": {"code": language},
                "components": [
                    {"type": "body", "parameters": [{"type": "text", "text": code}]},
                    {
                        "type": "button", "sub_type": "url", "index": "0",
                        "parameters": [{"type": "text", "text": code}],
                    },
                ],
            },
        })

    def send_url_button_template(self, to_number: str, name: str, language: str, url_param: str) -> SendResult:
        """A template whose only dynamic piece is a URL button's {{1}}
        suffix (e.g. wi_connect_google_v1's
        https://beta.getwi.app/connect/whatsapp/{{1}}) - no body
        parameters, unlike send_otp_template's button+body pair or
        send_template's quick-reply buttons. url_param is just the
        suffix (a token), not the full URL - Meta appends it to the
        button's own configured base URL.
        """
        return self._post_checked({
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "template",
            "template": {
                "name": name,
                "language": {"code": language},
                "components": [
                    {
                        "type": "button", "sub_type": "url", "index": "0",
                        "parameters": [{"type": "text", "text": url_param}],
                    },
                ],
            },
        })

    def send_text_message(self, to_number: str, body: str) -> str | None:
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
        self, to_number: str, body_text: str, cards: list[CarouselCard],
    ) -> str | None:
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
        self, to_number: str, body_text: str, cards: list[CarouselReplyCard],
    ) -> str | None:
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
