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


def _post_to(path: str, payload: dict) -> dict | None:
    """Like _post, but to an arbitrary path under the business phone
    number - "messages" for every regular send, "groups" for group
    management (see create_group), which has nothing to do with sending a
    message at all. Returns the parsed JSON body, since a Groups
    management call is the one case here a caller actually needs the
    synchronous response (today: none do - group creation's real result
    only arrives via the group_lifecycle_update webhook, see
    meta_whatsapp_webhook.py - but get/reset invite_link calls would).
    """
    settings = get_settings().meta_whatsapp
    if not settings.access_token or not settings.phone_number_id:
        logger.warning("META_WHATSAPP_ACCESS_TOKEN/PHONE_NUMBER_ID not configured - skipping send")
        return None

    response = httpx.post(
        _graph_url(path),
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
    return response.json()


def _post(payload: dict) -> str | None:
    """Like _post_to("messages", ...), but also extracts the sent
    message's own wamid from the response ({"messages": [{"id": "wamid...."}]},
    the standard Graph API send-response shape) - callers that need to
    wait for real delivery confirmation (see meta_whatsapp_webhook.py's
    _wait_for_delivery) key off this id, since Meta's delivery-status
    webhook events report it back the same way. None when the send itself
    failed or credentials aren't configured (_post_to already returned
    None) - a caller waiting on None just skips waiting, same as today's
    behavior with no confirmation step at all.
    """
    response = _post_to("messages", payload)
    if not response:
        return None
    messages = response.get("messages") or []
    return messages[0].get("id") if messages else None


def send_template_message(to_number: str, template_name: str, language_code: str = "en_US") -> str | None:
    """Business-initiated send - only kind allowed to open a conversation
    cold, and only once Meta has approved template_name. Returns the sent
    message's wamid (see _post), or None if the send failed/wasn't configured.
    """
    return _post({
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "template",
        "template": {"name": template_name, "language": {"code": language_code}},
    })


def send_list_message(to_number: str, body_text: str, button_text: str, rows: List[ListRow]) -> str | None:
    """Free-form interactive list - only deliverable inside an open 24h
    session (i.e. in reply to an inbound message/button tap), never as the
    cold opener. Returns the sent message's wamid (see _post).
    """
    return _post({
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


def send_text_message(to_number: str, body: str) -> str | None:
    """Returns the sent message's wamid (see _post) - callers sending a
    sequence of messages that must arrive in order (e.g. chunked_send's
    multi-message answer) wait on this before sending the next one.
    """
    return _post({
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "text",
        "text": {"body": body},
    })


def mark_read_with_typing_indicator(message_id: str) -> None:
    """Marks the inbound message read and shows WhatsApp's native
    "typing..." indicator under Wi's name - dismissed automatically once
    we send a reply, or after 25 seconds, whichever comes first (Meta's
    own limit, not configurable). Doesn't replace the existing text ack
    (ACK_MESSAGE) for genuinely long answers - this is the instant,
    native-feeling signal for the first few seconds; the text ack still
    carries the wait past where the indicator times out on its own.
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
    """Free-form interactive media carousel - same 24h-window rule as
    send_list_message. Every card uses a URL button (not quick-reply),
    since Meta requires identical button type/count across all cards in
    one carousel and a URL button needs no webhook round-trip to handle a
    tap - it just opens button_url (here, a wa.me direct-chat link, same
    _DEMO_CONTACT_NUMBER pattern as answer_pipeline._attach_contact_links)
    the same way a quick-reply would need its own handler added.

    2-10 cards required by the API; card_index is assigned by position,
    matching the order cards are passed in. Returns the sent message's
    wamid (see _post) - a carousel's images take real time for Meta to
    fetch before it's actually delivered, so a caller sending anything
    right after it (e.g. the Create Group Chat prompt) should wait for
    this to be confirmed delivered first, not just assume a fixed delay
    is long enough (see meta_whatsapp_webhook.py's _wait_for_delivery).
    """
    return _post({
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
    (confirmed against the real quick-reply carousel example: card-level
    "type" stays "cta_url" even for quick-reply cards - an odd but
    verified field name, not a typo). A tap arrives the same way a plain
    reply-buttons tap does: message.interactive.button_reply. Returns the
    sent message's wamid (see _post and send_carousel_message's docstring
    on why a caller sending anything right after this should wait for
    delivery confirmation first).
    """
    return _post({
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


def send_button_message(
    to_number: str, body_text: str, buttons: List[ReplyButton],
    header_image_url: str | None = None, footer_text: str | None = None,
) -> str | None:
    """Free-form interactive reply-buttons message - same 24h-window rule
    as send_list_message. Max 3 buttons; a tap arrives at the webhook as
    message.interactive.button_reply (distinct from both the template
    "button" type and a list's "list_reply" - see meta_whatsapp_webhook.
    py's _handle_message). header_image_url/footer_text are optional (the
    plain "Create Group Chat" prompt uses neither) - footer_text is a real
    WhatsApp field, max 60 characters, not something simulated with body
    text (see wi_social.py's use: "Your name and number stay private
    unless you accept." at 54 characters). Returns the sent message's
    wamid (see _post).
    """
    interactive: dict = {
        "type": "button",
        "body": {"text": body_text},
        "action": {
            "buttons": [
                {"type": "reply", "reply": {"id": b["id"], "title": b["title"]}}
                for b in buttons
            ],
        },
    }
    if header_image_url:
        interactive["header"] = {"type": "image", "image": {"link": header_image_url}}
    if footer_text:
        interactive["footer"] = {"text": footer_text}

    return _post({
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "interactive",
        "interactive": interactive,
    })


def create_group(subject: str, description: str = "") -> None:
    """Starts creating a group - the real result (success + invite_link,
    or failure) only ever arrives asynchronously via a
    group_lifecycle_update webhook (see meta_whatsapp_webhook.py), never
    in this call's own response. subject is also how that webhook gets
    correlated back to the request that triggered it (Meta assigns its
    own internal request_id, not something this call can set) - see
    _PENDING_GROUPS there.
    """
    payload = {"messaging_product": "whatsapp", "subject": subject}
    if description:
        payload["description"] = description
    _post_to("groups", payload)


def send_group_invite_template(
    to_number: str, template_name: str, group_id: str, text_params: List[str] = (), language_code: str = "en_US",
) -> None:
    """Sends the pre-approved "Group invite link" utility template (see
    config.py's MetaWhatsAppConfig.group_invite_template_name) - the only
    way to actually invite someone, since groups are invite-only and
    there's no "add participant directly" call. Meta resolves group_id
    into the real https://chat.whatsapp.com/... link at delivery time.

    text_params fills whatever {{text}} variables the chosen Template
    Library template has, BEFORE the group_id parameter - these templates
    are pre-made and can't be edited (see groups/reference's warning:
    "you cannot modify it when you copy it from template library to your
    WABA"), and the ones under "Group invite link" aren't all the same
    shape (e.g. "group_invite_link_concise" has 2 text variables plus
    group_id; others have 3). Parameter order must match left-to-right
    variable order in the template body, same positional rule every
    WhatsApp template follows - group_id is always last here because
    every one of these templates' own group_id placeholder comes last in
    its body text.
    """
    _post({
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": language_code},
            "components": [{
                "type": "body",
                "parameters": (
                    [{"type": "text", "text": t} for t in text_params]
                    + [{"type": "group_id", "group_id": group_id}]
                ),
            }],
        },
    })


def send_group_message(group_id: str, body: str) -> None:
    """Sends into an existing group, not a 1:1 chat - recipient_type:
    "group" plus a group_id (not a phone number) in "to" is what the
    Messages API extension for groups looks like (same /messages endpoint
    every other send here uses, just a different recipient shape).
    """
    _post({
        "messaging_product": "whatsapp",
        "recipient_type": "group",
        "to": group_id,
        "type": "text",
        "text": {"body": body},
    })
