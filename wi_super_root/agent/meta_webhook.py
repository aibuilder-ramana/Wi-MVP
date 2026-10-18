"""Direct Meta Graph API webhook - inbound receiving + dispatch to the
agent, outbound send via tools/meta_tool.py.

Trimmed down (2026-10, when wi_super_root became agent-only) from the
old meta/webhook.py, then partially revived the same day once the demo
branch started producing real Circle/Social recommendations again: the
native typing indicator (every inbound message) and the recommendation
carousel (demo only - the real agent has no recommend_people tool, see
tools/__init__.py). Briefs list and group-chat lifecycle handling are
still not revived - the former has no agent-side equivalent, the latter
was explicitly dropped as separate, bigger scope when the carousel came
back (see this session's plan: Social's "Yes" button just acknowledges
in text now, no group gets created).

Meta is the sole WhatsApp channel (2026-10, Twilio removed) - see
config.py's MetaWhatsAppConfig docstring.
"""
import asyncio
import hashlib
import hmac
import logging
from typing import Any, Dict, List

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import PlainTextResponse

from .config import get_settings
from .pipeline import _answer_via_agent
from .tools.carousel_cards import build_circle_cards, build_social_cards
from .tools.meta_tool import (
    mark_read_with_typing_indicator,
    send_carousel_message,
    send_reply_carousel_message,
    send_text_message,
)

logger = logging.getLogger("wi_super_root.agent.meta_webhook")

router = APIRouter()

# match_id -> candidate dict, populated when a Social carousel is sent,
# consumed by the social_yes:/social_no: button tap that follows it - an
# in-memory handoff between two separate webhook calls, not data that
# needs to survive a restart. Safe as plain process memory only because
# this service runs a single Railway replica; a second replica would
# need this in Redis/Postgres instead, since each instance would have
# its own, inconsistent copy.
_SOCIAL_MATCHES: Dict[str, Dict[str, Any]] = {}


@router.get("/webhooks/whatsapp-meta")
async def verify_webhook(request: Request):
    """Meta's one-time handshake when you save the webhook URL in the App
    Dashboard - echoes hub.challenge back only if hub.verify_token
    matches META_WHATSAPP_WEBHOOK_VERIFY_TOKEN.
    """
    params = request.query_params
    settings = get_settings().meta_whatsapp
    if params.get("hub.mode") == "subscribe" and params.get("hub.verify_token") == settings.webhook_verify_token:
        return PlainTextResponse(params.get("hub.challenge", ""))
    raise HTTPException(status_code=403, detail="Verification token mismatch")


async def _verify_meta_signature(request: Request, raw_body: bytes) -> None:
    settings = get_settings().meta_whatsapp
    if not settings.validate_signatures:
        return
    if not settings.app_secret:
        raise HTTPException(status_code=500, detail="META_WHATSAPP_APP_SECRET is not configured")

    signature = request.headers.get("x-hub-signature-256", "")
    expected = "sha256=" + hmac.new(settings.app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise HTTPException(status_code=403, detail="Invalid webhook signature")


@router.post("/webhooks/whatsapp-meta")
async def receive_webhook(request: Request, background_tasks: BackgroundTasks):
    raw_body = await request.body()
    await _verify_meta_signature(request, raw_body)
    payload = await request.json()

    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for message in value.get("messages", []):
                try:
                    _handle_message(message, background_tasks)
                except Exception:
                    # An unhandled error here must not propagate: Meta
                    # retries a non-2xx webhook response, resending the
                    # same message repeatedly instead of the single
                    # clean failure a try/except turns it into.
                    logger.error(
                        "failed to handle inbound message", exc_info=True,
                        extra={"from_number": message.get("from", "")},
                    )

    return {"status": "received"}


async def _send_recommendation_carousel(from_number: str, finalists: List[Dict[str, Any]], question: str) -> None:
    """send_carousel_fn for _answer_via_agent - Circle's raw finalists
    into one swipeable card per person (see carousel_cards.build_circle_cards).
    """
    cards = build_circle_cards(finalists, question)
    await asyncio.to_thread(
        send_carousel_message, from_number, "People who might help:", cards,
    )


async def _send_social_match_carousel(from_number: str, candidates: List[Dict[str, Any]], question: str) -> None:
    """send_reply_carousel_fn for _answer_via_agent - Social's raw
    candidates into one swipeable Yes/No card each (see
    carousel_cards.build_social_cards). Populates _SOCIAL_MATCHES so a
    later button tap can be resolved back to its candidate.
    """
    cards, matches = build_social_cards(candidates)
    _SOCIAL_MATCHES.update(matches)
    await asyncio.to_thread(
        send_reply_carousel_message,
        from_number,
        "New people Wi can introduce you to - your name and number stay private unless you accept:",
        cards,
    )
    logger.info(
        "social match carousel sent",
        extra={"from_number": from_number, "candidate_count": len(cards)},
    )


def _handle_social_button_tap(from_number: str, button_id: str) -> None:
    """Resolves a social_yes:<match_id> / social_no:<match_id> tap.
    "Yes" only ever acknowledges in text now - the old flow's automatic
    group-chat creation on accept was explicitly dropped as separate,
    bigger scope (there's no real second person behind a Social
    candidate to actually introduce anyone to).
    """
    action, _, match_id = button_id.partition(":")
    match = _SOCIAL_MATCHES.pop(match_id, None)
    if match is None:
        logger.warning(
            "social response with no matching pending match",
            extra={"from_number": from_number, "match_id": match_id},
        )
        return
    if action == "social_yes":
        send_text_message(from_number, f"Great, I'll make the introduction to {match['name']}!")
    else:
        send_text_message(from_number, "No problem - I won't make the introduction.")


def _handle_message(message: dict, background_tasks: BackgroundTasks) -> None:
    from_number = message.get("from", "")

    # Marks the inbound message read and shows WhatsApp's native
    # "typing..." under Wi's name immediately - every branch below
    # eventually sends some kind of reply, so this is safe to fire
    # unconditionally rather than special-casing it per message type.
    # This is the only "still working on it" signal - no text fallback
    # ack follows it, however long the real answer takes.
    message_id = message.get("id", "")
    if message_id:
        mark_read_with_typing_indicator(message_id)

    message_type = message.get("type")

    if message_type == "interactive":
        interactive = message.get("interactive", {})
        if interactive.get("type") == "button_reply":
            button_id = interactive.get("button_reply", {}).get("id", "")
            if button_id.startswith("social_yes:") or button_id.startswith("social_no:"):
                _handle_social_button_tap(from_number, button_id)
        return

    if message_type != "text":
        return
    body = (message.get("text", {}).get("body") or "").strip()
    if not from_number or not body:
        return
    logger.info(
        "meta whatsapp message received",
        extra={"from_number": from_number, "body_preview": body[:80]},
    )
    background_tasks.add_task(
        _answer_via_agent, from_number, body, send_text_message,
        send_carousel_fn=_send_recommendation_carousel,
        send_reply_carousel_fn=_send_social_match_carousel,
    )
