"""Direct Meta Graph API webhook - inbound receiving + dispatch to the
agent, outbound send via whatsapp/send.py.

Trimmed down (2026-10, when wi_super_root became agent-only) from the
old meta/webhook.py, then partially revived the same day once the demo
branch started producing real Circle recommendations again: the
native typing indicator (every inbound message) and the recommendation
carousel (demo only - the real agent has no recommend_people tool, see
tools/__init__.py). Briefs list and group-chat lifecycle handling are
still not revived - the former has no agent-side equivalent, the latter
was explicitly dropped as separate, bigger scope when the carousel came
back. Wi Expert cards (2026-11-11, replacing Wi Social) use URL buttons
that open the expert chat, so they need no tap handling here.

Meta is the sole WhatsApp channel (2026-10, Twilio removed) - see
config.py's MetaWhatsAppConfig docstring.
"""
import asyncio
import hashlib
import hmac
import logging
import re
import sys
from collections import deque
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timezone
from typing import Any, Dict, List, Optional, TypeVar

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import PlainTextResponse

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_common.experts.generated import for_card
from wi_common.security.whatsapp_signing import verify_token as verify_whatsapp_token
from wi_meta import Sent
from wi_nudges import NudgeReply
from wi_nudges import payloads as nudge_payloads
from wi_nudges import service as nudges_service
from wi_rag.answer import get_user_by_phone
from wi_super_root.agent.graph import record_assistant_message
from wi_super_root.agent.tools.answers import plan as answer_buttons
from wi_super_root.agent.tools.reminders import reminders_tool
from wi_super_root.agent.waiting import open_items
from wi_super_root.config import get_settings
from wi_super_root.onboarding import WELCOME_BUTTON_QUERIES
from wi_super_root.whatsapp import inbound
from wi_super_root.whatsapp.cards import expert_template
from wi_super_root.whatsapp.cards.carousel_cards import build_circle_cards, build_expert_cards, expert_page_url
from wi_super_root.whatsapp.reply import AgentReply, OutboundMessage
from wi_super_root.whatsapp.send import (
    mark_read_with_typing_indicator,
    send_carousel_message,
    send_carousel_template,
    send_cta_url_card,
    send_reply_buttons_message,
    send_text_message,
)
from wi_super_root.whatsapp.turns import (
    _answer_via_agent,
    send_agent_reply,
    send_pending_nudge_disclosures,
    touch_nudge_window,
)

logger = logging.getLogger("wi_super_root.whatsapp.webhook")

# Error handling here: the broad "except Exception" blocks are deliberate.
# Each wraps a side step (recording a delivery status, marking a message
# done, writing a metric, disclosing an undelivered reminder) that must
# never stop the user getting their reply or make Meta resend the webhook.
# Every one logs the full error with exc_info, so nothing is hidden.

router = APIRouter()

# Pauses between retries of an idempotent webhook step (a tap, a status).
_RETRY_DELAYS = (0.5, 2.0)


def _plumbing_on() -> bool:
    """FEATURE_NUDGES_PLUMBING_ENABLED - the master switch for everything in
    this file that is new with Nudges and runs for ALL users: durable
    dedupe, status handling, window tracking and nudge taps. Off, this
    webhook behaves exactly as it did before Nudges existed."""
    return get_data_access_settings().feature_flags.nudges_plumbing_enabled

# FALLBACK ONLY (2026-10-29): duplicate-delivery protection is now durable
# (inbound.claim_inbound -> the inbound_messages table, survives restarts
# and works across replicas). This in-memory guard is used only if that
# database check itself fails, so a DB hiccup degrades to the old
# behavior instead of dropping or double-processing messages.
#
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
_recent_message_ids: deque[str] = deque()
_recent_message_ids_set: set[str] = set()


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


@router.get("/webhooks/whatsapp-meta", response_model=None)
async def verify_webhook(request: Request) -> PlainTextResponse:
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


@router.post("/webhooks/whatsapp-meta", response_model=None)
async def receive_webhook(request: Request, background_tasks: BackgroundTasks) -> dict[str, str]:
    raw_body = await request.body()
    await _verify_meta_signature(request, raw_body)
    payload = await request.json()

    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            contacts = value.get("contacts", [])
            if _plumbing_on():
                for event in inbound.parse_statuses(value):
                    background_tasks.add_task(_handle_status, event)
            for message in value.get("messages", []):
                try:
                    await _handle_message(message, contacts, background_tasks)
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


_T = TypeVar("_T")


async def _with_retries(fn: Callable[[], Awaitable[_T]], delays: Sequence[float] = _RETRY_DELAYS) -> _T:
    """Runs `fn`, retrying after each delay on any exception (a transient
    database error is the realistic cause); re-raises the last one. Only for
    idempotent work."""
    last: BaseException | None = None
    for delay in (0.0, *delays):
        if delay:
            await asyncio.sleep(delay)
        try:
            return await fn()
        except Exception:
            last = sys.exc_info()[1]
            logger.warning("webhook handler step failed - will retry", exc_info=True)
    if last is None:  # the first attempt (delay 0.0) always runs
        raise RuntimeError("webhook handler retries ended without an error to re-raise")
    raise last


async def _handle_status(event: inbound.StatusEvent) -> None:
    """A delivery-status event (sent/delivered/read/failed). `failed` is
    stored durably before it is applied (wi_nudges.record_status), so a
    database blip, or a status that beats the worker's commit of the message
    id, is picked up by the worker's sweep instead of being lost. A wamid
    that isn't a reminder is ignored."""
    try:
        await _with_retries(lambda: nudges_service.record_status(
            event.wamid, event.status, event.timestamp, event.error_code, event.error_message,
        ))
    except Exception:
        logger.error("failed to apply delivery status", exc_info=True, extra={"wamid": event.wamid})


_TAP_FAILED_MESSAGE = "I couldn't do that just now - please tap the button again in a moment."


async def _handle_nudge_tap(from_number: str, payload: str, message_id: str) -> None:
    """A nudge button tap (Done / Got it / Snooze / Ask Wi / confirmation),
    routed straight to wi_nudges - the model never sees it. Taps work
    whatever the creation flag says: reminders already promised must keep
    working.

    The tap itself is retried (it is transactional and idempotent, keyed by
    this message's id). If it still fails the user is told - a silent
    failure would look like a dead button - and the error is re-raised so
    the inbound message is recorded FAILED and a redelivery is processed."""
    async def resolve() -> tuple[User | None, NudgeReply | None]:
        user = await get_user_by_phone(from_number)
        if user is None:
            return None, None
        # A tap may resume a reminder whose time is read again (wi_nudges/reading.py).
        return user, await nudges_service.handle_tap(user.id, from_number, payload, message_id,
                                                     llm_complete=reminders_tool._llm_complete)

    try:
        user, reply = await _with_retries(resolve)
    except Exception:
        logger.error("nudge tap failed after retries", exc_info=True, extra={"from_number": from_number})
        try:
            await asyncio.to_thread(send_text_message, from_number, _TAP_FAILED_MESSAGE)
        except Exception:
            logger.error("could not tell the user their tap failed", exc_info=True)
        raise
    if user is None:
        return
    if reply is None:  # resolve() returns a reply whenever it found the user
        raise RuntimeError("resolve() found the user but returned no reply")
    await touch_nudge_window(user.id)
    await send_pending_nudge_disclosures(user.id, from_number, send_text_message)
    await send_agent_reply(
        send_text_message, send_reply_buttons_message, from_number,
        AgentReply([OutboundMessage(reply.text, [{"id": b.id, "title": b.title} for b in reply.buttons])]),
    )
    await record_assistant_message(user.id, from_number, reply.text)   # the agent's thread never saw this tap


async def _finish(message_id: str) -> None:
    if not message_id or not _plumbing_on():
        return
    try:
        await inbound.finish_inbound(message_id)
    except Exception:
        logger.error("failed to mark inbound message done", exc_info=True, extra={"message_id": message_id})


async def _fail(message_id: str) -> None:
    if not message_id or not _plumbing_on():
        return
    try:
        await inbound.fail_inbound(message_id)
    except Exception:
        logger.error("failed to mark inbound message failed", exc_info=True, extra={"message_id": message_id})


async def _run_and_finish(wamid: str, fn: Callable[..., Awaitable[None]], *args: Any, **kwargs: Any) -> None:
    """Runs a background handler. DONE only if it succeeded; if it raised,
    the message is recorded FAILED (and the error propagates to be logged),
    so a redelivery is reprocessed rather than suppressed as finished.
    (Named `wamid`, not `message_id`, so it can't swallow a message_id=
    keyword meant for `fn`.)"""
    try:
        await fn(*args, **kwargs)
    except Exception:
        await _fail(wamid)
        raise
    await _finish(wamid)


def _schedule(
    background_tasks: BackgroundTasks, plumbing: bool, wamid: str, fn: Callable[..., Awaitable[None]], /,
    *args: Any, **kwargs: Any,
) -> None:
    """Queues a background handler. With the plumbing on it is wrapped so
    the inbound message is recorded DONE/FAILED; off, it is queued bare, as
    it was before Nudges. (`wamid` and the positional-only marker keep this
    from swallowing a message_id= keyword meant for `fn`.)"""
    if plumbing:
        background_tasks.add_task(_run_and_finish, wamid, fn, *args, **kwargs)
    else:
        background_tasks.add_task(fn, *args, **kwargs)


async def _send_recommendation_carousel(from_number: str, finalists: list[dict[str, Any]], question: str) -> None:
    """send_carousel_fn for _answer_via_agent - Circle's raw finalists
    into one swipeable card per person (see carousel_cards.build_circle_cards).
    """
    cards = build_circle_cards(finalists, question)
    await asyncio.to_thread(
        send_carousel_message, from_number, "People who might help:", cards,
    )


# Sent as its own message just before the expert card (demo), so the
# answer above and the expert below read as two different things.
EXPERT_INTRO = "Here is the Wi Expert who can help"
EXPERT_INTRO_MESSAGE = f"━━━━━━━━━━━━━━\n👇 *{EXPERT_INTRO}*\n_Ask them your question, or book a call._"


async def _send_expert_carousel(from_number: str, cards: list[dict[str, Any]], question: str) -> None:
    """send_expert_carousel_fn for _answer_via_agent - Wi Expert's picks
    (already saved, see recommendations/expert.py) as one card each, whose
    button opens the expert's page: the approved template when there are 2
    or 3, else the session carousel; a single expert goes out as one image
    card (a carousel needs two)."""
    base_url = get_settings().app.web_service_url
    built = build_expert_cards(cards, base_url)
    template_name = expert_template.TEMPLATE_NAMES.get(len(built))
    if template_name:
        # The approved wi_expert_N_v1 template first; until Meta approves it
        # (or if a send is rejected), the same cards as a session carousel.
        result = await asyncio.to_thread(
            send_carousel_template, from_number, template_name, expert_template.LANGUAGE,
            expert_template.template_cards(cards, base_url),
        )
        if isinstance(result, Sent):
            logger.info("expert template sent", extra={"from_number": from_number, "template": template_name})
            return
        logger.warning("expert template send failed, using session carousel",
                       extra={"from_number": from_number, "template": template_name, "result": repr(result)})
    if len(built) >= 2:
        await asyncio.to_thread(
            send_carousel_message, from_number, "Experts who can help - see how they'd answer:", built,
        )
    elif built:
        # One expert: the same card as a single image card (a carousel needs
        # two). Plain text with the link only if that send fails.
        card = built[0]
        await asyncio.to_thread(send_text_message, from_number, EXPERT_INTRO_MESSAGE)
        wamid = await asyncio.to_thread(
            send_cta_url_card, from_number, card["image_url"], card["body_text"], card["button_text"], card["button_url"],
        )
        if wamid is None:
            expert = for_card(cards[0])
            if expert is None:
                logger.warning("expert card fallback skipped: unknown expert", extra={"expert_id": cards[0]["expert_id"]})
                return
            send_text_message(
                from_number,
                f"{expert.name} ({expert.title}). "
                f"Ask {expert.first_name}: {expert_page_url(base_url, cards[0]['token'])}",
            )
    logger.info("expert carousel sent", extra={"from_number": from_number, "expert_count": len(built)})


# Matches wi_web_service's POST /api/whatsapp-link/start's stateless
# signed token (wi_common.security.whatsapp_signing.mint_token's
# "{user_id}.{time_step}.{64-hex-char signature}" shape) -
# demo.getwi.app's signup flow prefills it into the wa.me message text.
_LINK_TOKEN_RE = re.compile(
    r"\b([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.\d+\.[0-9a-f]{64})\b",
    re.IGNORECASE,
)


def _profile_name_for(from_number: str, contacts: list[dict[str, Any]]) -> str | None:
    for contact in contacts:
        if contact.get("wa_id") == from_number:
            return (contact.get("profile") or {}).get("name")
    return None


async def _try_consume_whatsapp_link_token(from_number: str, token: str, display_name: str | None) -> bool:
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
            user.whatsapp_linked_at = datetime.now(UTC)
            if display_name:
                user.name = display_name
    except Exception:
        logger.error("failed to consume whatsapp link token", exc_info=True, extra={"user_id": str(user_id)})
        return False

    greeting = f", {display_name}" if display_name else ""
    send_text_message(from_number, f"You're connected{greeting}! ✅ Head back to the demo to continue.")
    return True


async def _handle_possible_suggestion_toggle(
    from_number: str, body: str, display_name: str | None, message_id: str | None,
) -> None:
    """"stop suggesting promises" / "suggest deadlines again": a setting,
    applied directly; anything else goes to the agent as usual. (An answer
    to a suggestion - yes, no, details - is the agent's one yes/no step,
    like every other answer: agent/reply/router.py.)"""
    async def resolve() -> tuple[User | None, NudgeReply | None]:
        user = await get_user_by_phone(from_number)
        if user is None:
            return None, None
        return user, await nudges_service.handle_suggestion_toggle(user.id, from_number, body, message_id)

    user, reply = await _with_retries(resolve)
    if reply is None:
        await _answer_via_agent(
            from_number, body, send_text_message,
            send_carousel_fn=_send_recommendation_carousel,
            send_expert_carousel_fn=_send_expert_carousel,
            profile_name=display_name,
            message_id=message_id, send_buttons_fn=send_reply_buttons_message,
        )
        return
    if user is None:  # resolve() only returns a reply for a found user
        raise RuntimeError("resolve() returned a reply without a user")
    await touch_nudge_window(user.id)
    await send_pending_nudge_disclosures(user.id, from_number, send_text_message)
    await send_agent_reply(
        send_text_message, send_reply_buttons_message, from_number,
        AgentReply([OutboundMessage(reply.text, [{"id": b.id, "title": b.title} for b in reply.buttons])]),
    )
    await record_assistant_message(user.id, from_number, reply.text)   # the agent's thread never saw this exchange


async def _handle_possible_link_code(
    from_number: str, body: str, token: str, display_name: str | None, message_id: str | None = None,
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
        send_expert_carousel_fn=_send_expert_carousel,
        profile_name=display_name,
        message_id=message_id, send_buttons_fn=send_reply_buttons_message,
    )


@dataclass(frozen=True)
class _Delivery:
    """One inbound webhook message, as the routing steps below need it."""
    message: dict[str, Any]
    contacts: list[dict[str, Any]]
    background_tasks: BackgroundTasks
    plumbing: bool

    @property
    def from_number(self) -> str:
        from_number: str = self.message.get("from", "")
        return from_number

    @property
    def message_id(self) -> str:
        message_id: str = self.message.get("id", "")
        return message_id

    def schedule_agent_answer(self, query: str) -> None:
        """Answers `query` through the agent, in the background."""
        from_number, message_id = self.from_number, self.message_id
        _schedule(
            self.background_tasks, self.plumbing, message_id, _answer_via_agent, from_number, query, send_text_message,
            send_carousel_fn=_send_recommendation_carousel,
            send_expert_carousel_fn=_send_expert_carousel,
            profile_name=_profile_name_for(from_number, self.contacts),
            message_id=message_id, send_buttons_fn=send_reply_buttons_message,
        )


async def _first_delivery(message_id: str, from_number: str, plumbing: bool) -> bool:
    """False for a redelivery of a message already handled. With the plumbing on
    this is durable (inbound_messages); off, the original in-memory guard."""
    if plumbing:
        try:
            return await inbound.claim_inbound(message_id, from_number)
        except Exception:
            logger.error("durable duplicate check failed - using the in-memory guard", exc_info=True)
    return not _already_processed(message_id)


async def _handle_tap(delivery: _Delivery) -> None:
    """Two shapes of the same thing: a session reply-button tap
    (interactive.button_reply.id) and a template quick-reply tap
    (button.payload). Routed by payload prefix, before the model."""
    message_id = delivery.message_id
    tap = inbound.normalize_tap(delivery.message)
    if tap is not None and delivery.plumbing and nudge_payloads.is_nudge_payload(tap.payload):
        _schedule(
            delivery.background_tasks, delivery.plumbing, message_id, _handle_nudge_tap,
            delivery.from_number, tap.payload, message_id,
        )
    elif tap is not None and tap.payload.startswith(open_items.TAP_PREFIX):
        # A button that carries its open item's id (agent/waiting/open_items.py):
        # the agent entry point sends it straight to that item.
        delivery.schedule_agent_answer(tap.payload)
    elif tap is not None and tap.payload in answer_buttons.TAP_MESSAGES:
        # "Just suggest" on clarifying questions, "Make it a plan" / "No
        # thanks" after an answer (agent/tools/answers/plan.py): the same as
        # typing those words.
        delivery.schedule_agent_answer(answer_buttons.TAP_MESSAGES[tap.payload])
    elif tap is not None and tap.payload.startswith("welcome_action:"):
        # A wi_welcome_v1 quick-reply tap ("Set a reminder" etc.) -
        # not a special action of its own, just routed through the
        # exact same path a typed message would take. Uses the
        # payload's own mapped query (WELCOME_BUTTON_QUERIES), not
        # the button's raw display text - confirmed live (2026-11-01)
        # that "Emails to act on" alone gave the model nothing
        # concrete to translate into a real tool call; falls back to
        # the display text only if the payload isn't recognized
        # (shouldn't normally happen).
        delivery.schedule_agent_answer(WELCOME_BUTTON_QUERIES.get(tap.payload, tap.title))
    else:
        await _finish(message_id)


async def _handle_text(delivery: _Delivery, body: str) -> None:
    """A typed message: a link code, a deadline answer, or a question for the agent."""
    from_number, message_id, plumbing = delivery.from_number, delivery.message_id, delivery.plumbing
    link_token_match = _LINK_TOKEN_RE.search(body)
    if link_token_match:
        # Likely a demo.getwi.app linking message ("Hi Wi, connect my
        # account <token>") - _handle_possible_link_code falls back to the
        # normal agent reply if the token doesn't actually verify, so an
        # ordinary message that happens to contain something token-shaped
        # is never silently dropped.
        _schedule(
            delivery.background_tasks, plumbing, message_id, _handle_possible_link_code,
            from_number, body, link_token_match.group(1), _profile_name_for(from_number, delivery.contacts), message_id,
        )
        return

    logger.info(
        "meta whatsapp message received",
        extra={"from_number": from_number, "body_preview": body[:80]},
    )
    if plumbing and nudges_service.is_suggestion_toggle(body):
        _schedule(
            delivery.background_tasks, plumbing, message_id, _handle_possible_suggestion_toggle, from_number, body,
            _profile_name_for(from_number, delivery.contacts), message_id,
        )
        return
    delivery.schedule_agent_answer(body)


async def _handle_message(message: dict[str, Any], contacts: list[dict[str, Any]], background_tasks: BackgroundTasks) -> None:
    delivery = _Delivery(message, contacts, background_tasks, _plumbing_on())
    from_number, message_id, plumbing = delivery.from_number, delivery.message_id, delivery.plumbing

    # Meta redelivers a webhook call it didn't get a fast 2xx for - see
    # _already_processed's own docstring. With the plumbing on this is
    # durable (inbound_messages): a restart or another replica can't make a
    # redelivery act twice. Off, it is the original in-memory guard. Checked
    # before anything else (including the typing-indicator ack below) so a
    # retried delivery is a true no-op.
    if message_id and not await _first_delivery(message_id, from_number, plumbing):
        logger.info("duplicate webhook delivery ignored", extra={"from_number": from_number, "message_id": message_id})
        return

    # Marks the inbound message read and shows WhatsApp's native
    # "typing..." under Wi's name immediately - every branch below
    # eventually sends some kind of reply, so this is safe to fire
    # unconditionally rather than special-casing it per message type.
    # This is the only "still working on it" signal - no text fallback
    # ack follows it, however long the real answer takes.
    if message_id:
        if plumbing:
            await asyncio.to_thread(mark_read_with_typing_indicator, message_id)
        else:
            mark_read_with_typing_indicator(message_id)

    message_type = message.get("type")

    if message_type in ("interactive", "button"):
        await _handle_tap(delivery)
        return

    if message_type != "text":
        await _finish(message_id)
        return
    body = (message.get("text", {}).get("body") or "").strip()
    if not from_number or not body:
        await _finish(message_id)
        return
    await _handle_text(delivery, body)
