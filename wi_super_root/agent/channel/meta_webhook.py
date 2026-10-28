"""Direct Meta Graph API webhook - inbound receiving + dispatch to the
agent, outbound send via meta_tool.py.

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
import re
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import PlainTextResponse

from wi_data_access.models import SocialMatchCandidate, User
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.whatsapp_signing import verify_token as verify_whatsapp_token

from ..config import get_settings
from ..pipeline import _answer_via_agent
from .carousel_cards import build_circle_cards, build_social_cards
from ..helpers.meta_tool import (
    mark_read_with_typing_indicator,
    send_carousel_message,
    send_reply_carousel_message,
    send_text_message,
)

logger = logging.getLogger("wi_super_root.agent.channel.meta_webhook")

router = APIRouter()

# How long a sent-but-untapped Social carousel card stays resolvable -
# generous relative to how long someone would plausibly take to read a
# WhatsApp message and tap a button, not a meaningful security boundary.
_SOCIAL_MATCH_TTL = timedelta(hours=24)

# Meta redelivers a webhook it didn't get a fast 2xx for - confirmed live
# as a real duplicate-send bug: a slow response (mark_read_with_typing_
# indicator and friends make real, blocking HTTP calls before this
# handler returns) gets the same inbound message delivered twice,
# reprocessed as two separate "yes" replies - e.g. two separate connect
# links minted and sent for one onboarding confirmation. Bounded,
# in-memory, single-replica (same scope as this service's own other
# short-lived, process-local state) - only needs to cover Meta's own
# redelivery window (seconds, not hours), not survive a restart.
_MAX_RECENT_MESSAGE_IDS = 2000
_recent_message_ids: deque = deque()
_recent_message_ids_set: set = set()


def _already_processed(message_id: str) -> bool:
    if not message_id:
        return False
    if message_id in _recent_message_ids_set:
        return True
    if len(_recent_message_ids) >= _MAX_RECENT_MESSAGE_IDS:
        oldest = _recent_message_ids.popleft()
        _recent_message_ids_set.discard(oldest)
    _recent_message_ids.append(message_id)
    _recent_message_ids_set.add(message_id)
    return False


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
            contacts = value.get("contacts", [])
            for message in value.get("messages", []):
                try:
                    _handle_message(message, contacts, background_tasks)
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
    carousel_cards.build_social_cards). Persists each match to Postgres
    (SocialMatchCandidate) so a later button tap can be resolved back to
    its candidate regardless of which replica/process handles that
    later webhook call.
    """
    cards, matches = build_social_cards(candidates)
    if matches:
        expires_at = datetime.now(timezone.utc) + _SOCIAL_MATCH_TTL
        async with db_manager.session() as session:
            for match_id, candidate in matches.items():
                session.add(SocialMatchCandidate(
                    match_id=match_id, from_number=from_number,
                    candidate=candidate, expires_at=expires_at,
                ))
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


async def _handle_social_button_tap(from_number: str, button_id: str) -> None:
    """Resolves a social_yes:<match_id> / social_no:<match_id> tap.
    "Yes" only ever acknowledges in text now - the old flow's automatic
    group-chat creation on accept was explicitly dropped as separate,
    bigger scope (there's no real second person behind a Social
    candidate to actually introduce anyone to).
    """
    action, _, match_id = button_id.partition(":")
    async with db_manager.session() as session:
        match = await session.get(SocialMatchCandidate, match_id)
        if match is None or match.expires_at < datetime.now(timezone.utc):
            logger.warning(
                "social response with no matching pending match",
                extra={"from_number": from_number, "match_id": match_id},
            )
            return
        candidate = match.candidate
        await session.delete(match)

    if action == "social_yes":
        send_text_message(from_number, f"Great, I'll make the introduction to {candidate['name']}!")
    else:
        send_text_message(from_number, "No problem - I won't make the introduction.")


# Matches wi_web_service's POST /api/whatsapp-link/start's stateless
# signed token (wi_data_access.utils.whatsapp_signing.mint_token's
# "{user_id}.{time_step}.{64-hex-char signature}" shape) -
# demo.getwi.app's signup flow prefills it into the wa.me message text.
_LINK_TOKEN_RE = re.compile(
    r"\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.\d+\.[0-9a-f]{64})\b",
    re.IGNORECASE,
)


def _profile_name_for(from_number: str, contacts: List[Dict[str, Any]]) -> Optional[str]:
    for contact in contacts:
        if contact.get("wa_id") == from_number:
            return (contact.get("profile") or {}).get("name")
    return None


async def _try_consume_whatsapp_link_token(from_number: str, token: str, display_name: Optional[str]) -> bool:
    """Verifies a demo.getwi.app signup's stateless link token against the
    message that just arrived - this is the only way to learn a visitor's
    real WhatsApp display name (the Cloud API never reveals it from the
    phone number alone). On success, writes the result directly onto that
    user's own row (User.whatsapp_linked_at/name) - no separate table
    (2026-10-26). Returns whether the token actually verified, so the
    caller can fall back to normal agent handling for a real user's
    message that just happens to contain something token-shaped - see
    _handle_possible_link_code below.
    """
    user_id = verify_whatsapp_token("link", token)
    if user_id is None:
        return False

    try:
        async with db_manager.session() as session:
            user = await session.get(User, user_id)
            if user is None:
                return False
            user.whatsapp_linked_at = datetime.now(timezone.utc)
            if display_name:
                user.name = display_name
    except Exception:
        logger.error("failed to consume whatsapp link token", exc_info=True, extra={"user_id": str(user_id)})
        return False

    greeting = f", {display_name}" if display_name else ""
    send_text_message(from_number, f"You're connected{greeting}! ✅ Head back to the demo to continue.")
    return True


async def _handle_possible_link_code(
    from_number: str, body: str, token: str, display_name: Optional[str],
) -> None:
    """Background-task entry point for a message containing a token-shaped
    substring: tries it as a linking token first, and only if it doesn't
    actually verify, treats the message as an ordinary question and
    forwards it to the agent - so a real user whose message happens to
    contain something that looks like a token is never silently dropped.
    """
    if await _try_consume_whatsapp_link_token(from_number, token, display_name):
        return
    await _answer_via_agent(
        from_number, body, send_text_message,
        send_carousel_fn=_send_recommendation_carousel,
        send_reply_carousel_fn=_send_social_match_carousel,
        profile_name=display_name,
    )


def _handle_message(message: dict, contacts: List[Dict[str, Any]], background_tasks: BackgroundTasks) -> None:
    from_number = message.get("from", "")
    message_id = message.get("id", "")

    # Meta redelivers a webhook call it didn't get a fast 2xx for - see
    # _already_processed's own docstring. Checked before anything else
    # (including the typing-indicator ack below) so a retried delivery
    # is a true no-op, not just deduped past the point something had
    # already been sent.
    if _already_processed(message_id):
        logger.info("duplicate webhook delivery ignored", extra={"from_number": from_number, "message_id": message_id})
        return

    # Marks the inbound message read and shows WhatsApp's native
    # "typing..." under Wi's name immediately - every branch below
    # eventually sends some kind of reply, so this is safe to fire
    # unconditionally rather than special-casing it per message type.
    # This is the only "still working on it" signal - no text fallback
    # ack follows it, however long the real answer takes.
    if message_id:
        mark_read_with_typing_indicator(message_id)

    message_type = message.get("type")

    if message_type == "interactive":
        interactive = message.get("interactive", {})
        if interactive.get("type") == "button_reply":
            button_id = interactive.get("button_reply", {}).get("id", "")
            if button_id.startswith("social_yes:") or button_id.startswith("social_no:"):
                background_tasks.add_task(_handle_social_button_tap, from_number, button_id)
        return

    if message_type != "text":
        return
    body = (message.get("text", {}).get("body") or "").strip()
    if not from_number or not body:
        return

    link_token_match = _LINK_TOKEN_RE.search(body)
    if link_token_match:
        # Likely a demo.getwi.app linking message ("Hi Wi, connect my
        # account <token>") - _handle_possible_link_code falls back to the
        # normal agent reply if the token doesn't actually verify, so an
        # ordinary message that happens to contain something token-shaped
        # is never silently dropped.
        background_tasks.add_task(
            _handle_possible_link_code,
            from_number, body, link_token_match.group(1), _profile_name_for(from_number, contacts),
        )
        return

    logger.info(
        "meta whatsapp message received",
        extra={"from_number": from_number, "body_preview": body[:80]},
    )
    background_tasks.add_task(
        _answer_via_agent, from_number, body, send_text_message,
        send_carousel_fn=_send_recommendation_carousel,
        send_reply_carousel_fn=_send_social_match_carousel,
        profile_name=_profile_name_for(from_number, contacts),
    )
