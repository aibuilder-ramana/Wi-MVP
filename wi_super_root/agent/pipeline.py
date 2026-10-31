"""The agent's answer/reply pipeline - channel-agnostic (meta_webhook.py
calls _answer_via_agent, send_fn is its own send_text_message).

Real users go through the LangGraph agent (ainvoke_agent) - its tools
supersede the old hand-coded _answer_and_reply/asyncio.gather
orchestration (recommend_people, the old Circle+Social tool, was
removed entirely rather than kept pointed at synthetic data - see
wi_super_root/agent/tools/__init__.py). Demo users are branched off
BEFORE any of that (2026-10) - a demo message never enters the agent
loop at all, and never reaches wi_answer_query either. This file calls
exactly one package for a demo answer - wi_demo, which now also owns
the former Circle/Social recommendation logic (wi_people_recommendation
was deleted and folded in) - and does its own gather+merge, the same
shape wi_demo/pipeline.py's own standalone _answer_and_reply uses for
its own (non-wi_super_root) path. This is a deliberate early decision,
not a tool the agent could choose or skip.

A user with no Google connection is NOT gated here anymore (2026-10-26)
- they still reach the real agent for anything that doesn't need Google
at all (general knowledge, web search). Each Google-touching tool
(get_recent_emails/search_emails/get_upcoming_events/confirm_send_email/
confirm_create_event - see helpers/_google_connection.py's
not_connected_message) returns its own real connect/reconnect link
inline only when actually invoked, so the prompt to connect is specific
to whatever question triggered it rather than blocking every single
message from an unconnected user regardless of what they asked.

Generic WhatsApp-delivery helpers (_split_into_chunks/_send_chunked) and
QueryEvent logging moved here from the old answer_pipeline.py - still
needed regardless of which orchestration approach produces the answer.
"""
import asyncio
import logging
import time
from typing import List, Optional

from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import QueryEvent
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.demo import is_demo_user
from wi_answer_query import get_user_by_phone, not_linked_message
from wi_demo.pipeline import (
    compute_answer as compute_demo_answer,
    compute_recommendation as compute_demo_recommendation,
    merge_answer_and_recommendation,
)

from wi_nudges import service as nudges_service

from .graph import ainvoke_agent
from .onboarding import handle_presignup
from .reply import AgentReply

logger = logging.getLogger("wi_super_root")

SOMETHING_WENT_WRONG = "Sorry, something went wrong on my end while looking that up. Please try again in a moment."
ACK_MESSAGE = "On it — give me a moment and I'll message you back with the answer."
NOT_YET_AVAILABLE_MESSAGE = "This number isn't enabled for the new assistant yet."

# Upper bound on how many separate WhatsApp messages one answer gets
# split into - enough to feel like it's arriving progressively rather
# than as one wall of text, without turning into a string of separate
# notification pings for the user.
_MAX_ANSWER_CHUNKS = 3
_CHUNK_SEND_DELAY_SECONDS = 1.0


def _split_into_chunks(text: str, max_chunks: int) -> List[str]:
    """Splits on paragraph boundaries (blank lines) first. If there are
    more paragraphs than max_chunks, merges from the end backward until
    within budget - overflow always merges into a later chunk, never
    drops content.
    """
    paragraphs = [p for p in text.split("\n\n") if p.strip()]
    if not paragraphs:
        return [text] if text else []
    while len(paragraphs) > max_chunks:
        paragraphs[-2] = paragraphs[-2] + "\n\n" + paragraphs[-1]
        paragraphs.pop()
    return paragraphs


async def _send_chunked(send_fn, from_number: str, text: str, confirm_fn=None) -> None:
    """Sends text as up to _MAX_ANSWER_CHUNKS separate messages instead of
    one wall of text. confirm_fn is optional (meta_webhook.py doesn't pass
    one today - no delivery-status wiring yet) - when given, each chunk's
    send is confirmed delivered before the next one goes out instead of a
    fixed delay.
    """
    if not get_data_access_settings().feature_flags.chunked_delivery_enabled:
        await asyncio.to_thread(send_fn, from_number, text)
        return
    chunks = _split_into_chunks(text, _MAX_ANSWER_CHUNKS)
    for chunk in chunks:
        wamid = await asyncio.to_thread(send_fn, from_number, chunk)
        if confirm_fn is not None:
            await confirm_fn(wamid)
        else:
            await asyncio.sleep(_CHUNK_SEND_DELAY_SECONDS)


async def send_agent_reply(
    send_fn, send_buttons_fn, from_number: str, reply: AgentReply, confirm_fn=None,
) -> None:
    """Sends an AgentReply. A message with buttons goes out whole as one
    interactive message (never chunked); plain text is chunked as before.
    If the buttons send fails the text is still delivered, so the user
    never loses the message itself."""
    for index, message in enumerate(reply.messages):
        if index:
            await asyncio.sleep(_CHUNK_SEND_DELAY_SECONDS)   # keep multi-message replies in order
        if message.buttons and send_buttons_fn is not None:
            wamid = await asyncio.to_thread(send_buttons_fn, from_number, message.text, message.buttons)
            if wamid is None:
                await _send_chunked(send_fn, from_number, message.text, confirm_fn=confirm_fn)
            elif confirm_fn is not None:
                await confirm_fn(wamid)
        else:
            await _send_chunked(send_fn, from_number, message.text, confirm_fn=confirm_fn)


async def send_pending_nudge_disclosures(user_id, from_number: str, send_fn) -> None:
    """Before handling a user's new message, tell them about any reminder
    that failed to deliver (once each) - they must not find out by
    silence. Never blocks the message that triggered it."""
    try:
        items = await nudges_service.pending_disclosures(user_id)
        disclosed = []
        for item in items:
            if await asyncio.to_thread(send_fn, from_number, item.text):
                disclosed.append(item.occurrence_id)
        if disclosed:
            await nudges_service.mark_disclosed(disclosed)
    except Exception:
        logger.error("failed to disclose undelivered reminders", exc_info=True, extra={"from_number": from_number})


async def touch_nudge_window(user_id) -> None:
    """Records this inbound message as the start of the 24h WhatsApp
    window (free-form reminder buttons are only allowed inside it)."""
    try:
        await nudges_service.touch_inbound(user_id)
    except Exception:
        logger.error("failed to record inbound for the nudge window", exc_info=True)


async def _record_agent_event(
    from_number: str, body: str, status: str, duration_ms: int, error_message: str | None,
    user_id=None,
) -> None:
    """Feeds the internal monitoring dashboard - the only place a
    WhatsApp question's outcome and timing get recorded. A failure here
    is logged, never allowed to block the reply itself.
    """
    try:
        async with db_manager.session() as session:
            session.add(QueryEvent(
                user_id=user_id,
                phone_number=from_number,
                question_preview=body[:200],
                status=status,
                duration_ms=duration_ms,
                error_message=error_message[:2000] if error_message else None,
            ))
    except Exception:
        logger.error("failed to record query_event", exc_info=True)


async def _answer_via_agent(
    from_number: str, body: str, send_fn, confirm_delivery_fn=None,
    send_carousel_fn=None, send_reply_carousel_fn=None, profile_name: Optional[str] = None,
    message_id: Optional[str] = None, send_buttons_fn=None,
) -> None:
    """send_carousel_fn/send_reply_carousel_fn are optional, injected the
    same way send_fn is (see module docstring's channel-agnostic goal) -
    meta_webhook.py passes its own Meta-specific carousel senders;
    without them (or on a non-demo message, where recommendations never
    happen at all), this function behaves exactly as before. Only ever
    called for the demo branch below, since only wi_demo currently
    produces recommendation data with per-finalist/candidate detail to
    build a carousel from.
    """
    start = time.monotonic()
    user_id = None
    status = "SUCCESS"
    error_message = None
    carousel_sends: list = []  # [(kind, raw_data)] - sent after the main text answer, demo-only
    agent_reply: Optional[AgentReply] = None
    try:
        if not get_data_access_settings().feature_flags.agent_enabled_for(from_number):
            status = "AGENT_DISABLED"
            answer = NOT_YET_AVAILABLE_MESSAGE
        else:
            user = await get_user_by_phone(from_number)
            flags = get_data_access_settings().feature_flags
            if user is None:
                if not flags.whatsapp_onboarding_enabled_for(from_number):
                    status = "NOT_LINKED"
                    answer = not_linked_message()
                else:
                    status = "PRESIGNUP"
                    answer = await handle_presignup(from_number, body, profile_name)
            elif await is_demo_user(user.id):
                # Decided here, before the agent ever runs - not as a
                # branch inside a tool (see rag_tool.py, untouched by
                # this). A demo message never reaches ainvoke_agent, and
                # never reaches wi_answer_query - compute_demo_answer and
                # compute_demo_recommendation are wi_demo's own
                # independent pipelines.
                user_id = user.id
                answer, recommendations = await asyncio.gather(
                    compute_demo_answer(user.id, body),
                    compute_demo_recommendation(user.id, body),
                )
                text_only = []
                for rec in recommendations:
                    # A carousel needs >=2 cards (Meta's own Carousel API
                    # minimum) - a lone Circle finalist falls back to
                    # plain text same as a "nothing to add" result would.
                    # Social always reaches _TARGET_SOCIAL_CANDIDATES (3)
                    # once it fires at all, so it's always carousel-worthy.
                    if send_carousel_fn is not None and rec.kind == "circle_people" and len(rec.finalists) >= 2:
                        carousel_sends.append(("circle", rec.finalists))
                    elif send_reply_carousel_fn is not None and rec.kind == "social":
                        carousel_sends.append(("social", rec.candidates))
                    else:
                        text_only.append(rec)
                answer = merge_answer_and_recommendation(answer, text_only)
            else:
                user_id = user.id
                if flags.nudges_plumbing_enabled:
                    await touch_nudge_window(user.id)
                    await send_pending_nudge_disclosures(user.id, from_number, send_fn)
                agent_reply = await ainvoke_agent(user.id, from_number, body, inbound_message_id=message_id)
                answer = agent_reply.text
    except Exception as error:
        status = "FAILED"
        error_message = f"{type(error).__name__}: {error}"
        logger.error("agent pipeline failed", exc_info=True, extra={"from_number": from_number})
        answer = SOMETHING_WENT_WRONG

    duration_ms = int((time.monotonic() - start) * 1000)
    await _record_agent_event(from_number, body, status, duration_ms, error_message, user_id=user_id)
    if agent_reply is None or status != "SUCCESS":
        agent_reply = AgentReply.from_text(answer)
    await send_agent_reply(send_fn, send_buttons_fn, from_number, agent_reply, confirm_fn=confirm_delivery_fn)
    for kind, raw_data in carousel_sends:
        try:
            if kind == "circle":
                await send_carousel_fn(from_number, raw_data, body)
            else:
                await send_reply_carousel_fn(from_number, raw_data, body)
        except Exception:
            logger.error("carousel send failed", exc_info=True, extra={"from_number": from_number, "kind": kind})
