"""The agent's answer/reply pipeline - channel-agnostic (meta_webhook.py
calls _answer_via_agent, send_fn is its own send_text_message).

Every signed-in user goes through the LangGraph agent (ainvoke_agent) -
its tools supersede the old hand-coded _answer_and_reply/asyncio.gather
orchestration (recommend_people, the old Circle+Social tool, was
removed entirely rather than kept pointed at synthetic data - see
wi_super_root/agent/tools/__init__.py). There is no separate demo
answer pipeline anymore (2026-11-02: removed along with demo.getwi.app's
cloned-Google-account mechanism, since that branch existed only to keep
a cloned demo credential away from the real agent's live Gmail/Calendar
tools - with no new account ever getting that cloned connection again,
the branch had nothing left to protect). The one remaining demo-specific
behavior is additive, not a branch: a phone number on
FeatureFlags.demo_phone_allowlist gets the Circle recommendation
carousel tacked onto its real agent answer - see the real branch below.

A user with no Google connection is NOT gated here (2026-10-26)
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
import contextlib
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, List, Optional

from langchain_core.messages import HumanMessage, ToolMessage

from wi_common.config import FeatureFlags
from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import QueryEvent, User
from wi_common.db.session import db_manager
from wi_meta import ReplyButton
from wi_nudges import service as nudges_service
from wi_rag.answer import get_user_by_phone, not_linked_message

from . import telemetry as agent_telemetry
from .config import get_settings as get_agent_settings
from .graph import ainvoke_agent, get_agent_graph
from .onboarding import handle_presignup
from .recommendations import compute_recommendation as compute_demo_recommendation
from .reply import AgentReply
from .tools.linkedin_tool import LINKEDIN_ARTIFACT_KIND
from .whatsapp_format import to_whatsapp

logger = logging.getLogger("wi_super_root")

# Error handling here: the broad "except Exception" blocks are deliberate.
# Each wraps a side step (recording a delivery status, marking a message
# done, writing a metric, disclosing an undelivered reminder) that must
# never stop the user getting their reply or make Meta resend the webhook.
# Every one logs the full error with exc_info, so nothing is hidden.

SOMETHING_WENT_WRONG = "Sorry, something went wrong on my end while looking that up. Please try again in a moment."
ACK_MESSAGE = "On it — give me a moment and I'll message you back with the answer."
NOT_YET_AVAILABLE_MESSAGE = "This number isn't enabled for the new assistant yet."
STILL_WORKING_MESSAGE = "Still working on it - this one is taking a little longer. I'll send the answer as soon as it's ready."
TOO_SLOW_MESSAGE = (
    "Sorry, that took too long and I had to stop. Please send it again. "
    "If you asked me to send or schedule something, check whether it went through first."
)

# Upper bound on how many separate WhatsApp messages one answer gets
# split into - enough to feel like it's arriving progressively rather
# than as one wall of text, without turning into a string of separate
# notification pings for the user.
_MAX_ANSWER_CHUNKS = 3
_CHUNK_SEND_DELAY_SECONDS = 1.0


def _split_into_chunks(text: str, max_chunks: int) -> list[str]:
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


# The channel's senders, injected by the webhook (meta_webhook.py passes
# Meta's). Senders run in a worker thread and return the sent message's id,
# or None when the send failed.
SendText = Callable[[str, str], str | None]  # (to_number, text)
SendButtons = Callable[[str, str, list[ReplyButton]], str | None]  # (to_number, text, buttons)
ConfirmDelivery = Callable[[str | None], Awaitable[None]]  # (wamid)
# (to_number, the recommendation's raw finalists/candidates, the question)
SendCarousel = Callable[[str, list[dict[str, Any]], str], Awaitable[None]]


async def _send_chunked(
    send_fn: SendText, from_number: str, text: str, confirm_fn: ConfirmDelivery | None = None,
) -> None:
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
    send_fn: SendText, send_buttons_fn: SendButtons | None, from_number: str, reply: AgentReply,
    confirm_fn: ConfirmDelivery | None = None,
) -> None:
    """Sends an AgentReply. A message with buttons goes out whole as one
    interactive message (never chunked); plain text is chunked as before.
    If the buttons send fails the text is still delivered, so the user
    never loses the message itself."""
    for index, message in enumerate(reply.messages):
        if index:
            await asyncio.sleep(_CHUNK_SEND_DELAY_SECONDS)   # keep multi-message replies in order
        text = to_whatsapp(message.text)   # models write Markdown; WhatsApp would show it raw
        if message.buttons and send_buttons_fn is not None:
            wamid = await asyncio.to_thread(send_buttons_fn, from_number, text, message.buttons)
            if wamid is None:
                await _send_chunked(send_fn, from_number, text, confirm_fn=confirm_fn)
            elif confirm_fn is not None:
                await confirm_fn(wamid)
        else:
            await _send_chunked(send_fn, from_number, text, confirm_fn=confirm_fn)


async def send_pending_nudge_disclosures(user_id: uuid.UUID, from_number: str, send_fn: SendText) -> None:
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


async def touch_nudge_window(user_id: uuid.UUID) -> None:
    """Records this inbound message as the start of the 24h WhatsApp
    window (free-form reminder buttons are only allowed inside it)."""
    try:
        await nudges_service.touch_inbound(user_id)
    except Exception:
        logger.error("failed to record inbound for the nudge window", exc_info=True)


@dataclass(frozen=True)
class _Turn:
    """One inbound question and the channel's senders for its answer."""
    from_number: str
    body: str
    send_fn: SendText
    profile_name: str | None = None
    message_id: str | None = None
    send_carousel_fn: SendCarousel | None = None
    send_expert_carousel_fn: SendCarousel | None = None


@dataclass
class _Outcome:
    """What answering a turn produced: the status recorded for monitoring,
    the answer (and the agent's full reply, when it ran), and any demo
    carousels to send after it."""
    status: str = "SUCCESS"
    answer: str = ""
    user_id: uuid.UUID | None = None
    error_message: str | None = None
    agent_reply: AgentReply | None = None
    # [(kind, sender, raw_data)] - sent after the main text answer, demo-only
    carousel_sends: list[tuple[str, SendCarousel, list[dict[str, Any]]]] = field(default_factory=list)


async def _record_agent_event(  # noqa: PLR0913 - one QueryEvent row's fields; tests call and stub this exact signature
    from_number: str, body: str, status: str, duration_ms: int, error_message: str | None,
    user_id: uuid.UUID | None = None,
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


async def _last_tool_message(user_id: uuid.UUID) -> tuple[str | None, Any]:
    """The name/artifact of the last tool THIS turn called, or (None,
    None) if this turn's reply was plain text with no tool call at all.
    Walking back from the end of the checkpoint's message list, the
    first ToolMessage found before any HumanMessage is this turn's own -
    a turn is always [HumanMessage, ...tool/AI pairs..., final AIMessage],
    never containing another HumanMessage partway through, so hitting one
    first means no tool ran.
    """
    graph = get_agent_graph()
    snapshot = await graph.aget_state({"configurable": {"thread_id": str(user_id)}})
    messages = snapshot.values.get("messages", []) if snapshot and snapshot.values else []
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return None, None
        if isinstance(message, ToolMessage):
            return message.name, getattr(message, "artifact", None)
    return None, None


async def _previous_human_message(user_id: uuid.UUID) -> str | None:
    """The human message BEFORE this turn's own - e.g. the career question
    that made career_context ask for LinkedIn in the first place, one
    turn before the one where connect_linkedin actually ran. Same "find
    the real question behind this turn" idea as channel/internal_api.py's
    _last_human_message for Google's connect flow, just read off the live
    checkpoint instead of reasoning about which tool preceded which.
    """
    graph = get_agent_graph()
    snapshot = await graph.aget_state({"configurable": {"thread_id": str(user_id)}})
    messages = snapshot.values.get("messages", []) if snapshot and snapshot.values else []
    human_seen = 0
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            human_seen += 1
            if human_seen == 2:
                return message.content if isinstance(message.content, str) else str(message.content)
    return None


async def _recommendation_query(turn: _Turn, user: User, outcome: _Outcome) -> str | None:
    """What to recommend against this turn, or None to skip the carousel.
    After connect_linkedin, the earlier question is replayed through the agent."""
    last_tool_name, last_tool_artifact = await _last_tool_message(user.id)
    # career_context just sent the LinkedIn connect prompt
    # (nothing was on file) - there's nothing to recommend
    # against yet, so skip the carousel this turn entirely
    # (confirmed live 2026-11-05: showing one here, before
    # the user has connected anything, looked premature).
    skip_recommendation = (
        last_tool_name == "career_context"
        and isinstance(last_tool_artifact, dict)
        and last_tool_artifact.get("kind") == LINKEDIN_ARTIFACT_KIND
    )
    # NOT also checking artifact["text"] here (confirmed
    # live 2026-11-05 as the actual bug): text is EMPTY on
    # the common success path (the real template already
    # covered it - see send_linkedin_connect_prompt's own
    # "" convention) and non-empty only on the plain-text
    # fallback - both outcomes equally mean "nothing
    # connected yet, don't recommend," so gating on kind
    # alone is correct; requiring truthy text too made
    # this only ever fire on the rare fallback case.
    recommendation_query = turn.body
    if last_tool_name == "connect_linkedin":
        previous_question = await _previous_human_message(user.id)
        if previous_question:
            # Mirrors the Google connect flow's own replay
            # (channel/internal_api.py's google_connected) -
            # just synchronous here, since LinkedIn connects
            # entirely in-band with no separate OAuth-
            # callback HTTP call to hang a replay off of.
            outcome.agent_reply = await ainvoke_agent(user.id, turn.from_number, previous_question)
            outcome.answer = outcome.agent_reply.text
            recommendation_query = previous_question
        else:
            skip_recommendation = True  # nothing to replay against
    return None if skip_recommendation else recommendation_query


async def _queue_demo_carousels(turn: _Turn, user: User, outcome: _Outcome) -> None:
    """Additive only - a whitelisted number's own real answer
    from the real agent is untouched; this just tacks the
    demo Circle "people you might ask" carousel onto it,
    sourced from the shared demo template graph (see
    circle/demo.py's resolve_circle_user_id on the
    wi_web_service side for the same allowlist check)."""
    recommendation_query = await _recommendation_query(turn, user, outcome)
    if recommendation_query is None:
        return
    for rec in await compute_demo_recommendation(user.id, recommendation_query):
        if turn.send_carousel_fn is not None and rec.kind == "circle_people" and len(rec.finalists) >= 2:
            outcome.carousel_sends.append(("circle", turn.send_carousel_fn, rec.finalists))
        elif turn.send_expert_carousel_fn is not None and rec.kind == "expert":
            outcome.carousel_sends.append(("expert", turn.send_expert_carousel_fn, rec.candidates))
        # No text-only fallback - a recommendation that
        # isn't carousel-worthy is just skipped rather
        # than blending demo-sourced text into a real
        # answer.


async def _answer_signed_in(turn: _Turn, user: User, flags: FeatureFlags, outcome: _Outcome) -> None:
    # Every signed-in account always goes through the real
    # agent now (2026-11-02: removed the branch that routed
    # GoogleConnection.is_demo accounts to wi_demo's synthetic
    # pipeline instead - demo.getwi.app no longer clones a
    # Google account, so that branch had no remaining accounts
    # to protect; see api/workspace.py's removed
    # _clone_demo_connection in wi_web_service for the
    # cleanup). Nudges, Gmail, Calendar - everything real,
    # unconditionally.
    outcome.user_id = user.id
    if flags.nudges_plumbing_enabled:
        await touch_nudge_window(user.id)
        await send_pending_nudge_disclosures(user.id, turn.from_number, turn.send_fn)
    outcome.agent_reply = await ainvoke_agent(user.id, turn.from_number, turn.body, inbound_message_id=turn.message_id)
    outcome.answer = outcome.agent_reply.text
    if flags.is_demo_phone(user.phone_number):
        await _queue_demo_carousels(turn, user, outcome)


async def _produce_answer(turn: _Turn, outcome: _Outcome) -> None:
    """Fills `outcome`: the agent is off, the number is not linked, a pre-signup chat, or the real agent."""
    from_number = turn.from_number
    if not get_data_access_settings().feature_flags.agent_enabled_for(from_number):
        outcome.status = "AGENT_DISABLED"
        outcome.answer = NOT_YET_AVAILABLE_MESSAGE
        return
    user = await get_user_by_phone(from_number)
    flags = get_data_access_settings().feature_flags
    if user is not None:
        await _answer_signed_in(turn, user, flags, outcome)
    elif not flags.whatsapp_onboarding_enabled_for(from_number):
        outcome.status = "NOT_LINKED"
        outcome.answer = not_linked_message()
    else:
        outcome.status = "PRESIGNUP"
        outcome.answer = await handle_presignup(from_number, turn.body, turn.profile_name)


async def _send_carousels(turn: _Turn, outcome: _Outcome) -> None:
    for kind, send_carousel, raw_data in outcome.carousel_sends:
        try:
            await send_carousel(turn.from_number, raw_data, turn.body)
        except Exception:
            logger.error("carousel send failed", exc_info=True, extra={"from_number": turn.from_number, "kind": kind})


# One turn at a time per phone number. Each WhatsApp message arrives as its
# own webhook call and runs as its own background task, so without this two
# quick messages ran side by side on the same conversation: the second could
# be answered first, or both replies arrive together. asyncio.Lock hands the
# lock over in arrival order, so replies go out in the order the messages
# came in. In-process is enough: wi-super-root runs a single replica (the
# Meta webhook is served there); with more replicas this needs a shared lock.
_turn_locks: dict[str, asyncio.Lock] = {}
_turn_waiters: dict[str, int] = {}


@contextlib.asynccontextmanager
async def _one_turn_at_a_time(from_number: str) -> AsyncIterator[None]:
    lock = _turn_locks.setdefault(from_number, asyncio.Lock())
    _turn_waiters[from_number] = _turn_waiters.get(from_number, 0) + 1
    if lock.locked():
        agent_telemetry.turns_queued.add(1)
    try:
        async with lock:
            yield
    finally:
        _turn_waiters[from_number] -= 1
        if not _turn_waiters[from_number]:       # nobody else waiting: forget the number
            _turn_waiters.pop(from_number, None)
            _turn_locks.pop(from_number, None)


class _StillWorkingNotice:
    """Sends STILL_WORKING_MESSAGE once if the answer isn't ready after
    `after_seconds`. stop() cancels it if it hasn't gone yet, or waits for
    a send already under way, so it can never arrive after the answer."""

    def __init__(self, send_fn: SendText, from_number: str, after_seconds: float) -> None:
        self._send_fn, self._from_number = send_fn, from_number
        self._sending: asyncio.Future[str | None] | None = None
        self._done = asyncio.Event()
        self._task = asyncio.create_task(self._run(after_seconds))

    async def _run(self, after_seconds: float) -> None:
        # Waits on the answer being done, not on a bare sleep: once stop()
        # has run, the note can't go out, whatever the timing.
        try:
            await asyncio.wait_for(self._done.wait(), timeout=after_seconds)
            return
        except TimeoutError:
            pass
        if self._done.is_set():
            return
        self._sending = asyncio.ensure_future(asyncio.to_thread(self._send_fn, self._from_number, STILL_WORKING_MESSAGE))
        await asyncio.shield(self._sending)

    async def stop(self) -> None:
        self._done.set()
        self._task.cancel()
        if self._sending is None:
            return
        try:
            await self._sending
            agent_telemetry.still_working_sent.add(1)
        except Exception:
            logger.warning("still-working message failed", exc_info=True, extra={"from_number": self._from_number})


async def _answer_via_agent(  # noqa: PLR0913 - every channel and test passes these senders by name; bundled into _Turn inside
    from_number: str, body: str, send_fn: SendText, confirm_delivery_fn: ConfirmDelivery | None = None,
    send_carousel_fn: SendCarousel | None = None, send_expert_carousel_fn: SendCarousel | None = None,
    profile_name: str | None = None, message_id: str | None = None, send_buttons_fn: SendButtons | None = None,
) -> None:
    """send_carousel_fn/send_expert_carousel_fn are optional, injected the
    same way send_fn is (see module docstring's channel-agnostic goal) -
    meta_webhook.py passes its own Meta-specific carousel senders;
    without them, this function behaves exactly as before. The
    recommendations (agent/recommendations/: Circle and Wi Expert) are
    tacked onto the real agent answer, additively, for a user whose phone
    is on FeatureFlags.demo_phone_allowlist (see _queue_demo_carousels).
    """
    async with _one_turn_at_a_time(from_number):
        await _answer_turn(
            _Turn(from_number, body, send_fn, profile_name, message_id, send_carousel_fn, send_expert_carousel_fn),
            confirm_delivery_fn, send_buttons_fn,
        )


async def _answer_turn(turn: _Turn, confirm_delivery_fn: ConfirmDelivery | None, send_buttons_fn: SendButtons | None) -> None:
    """One message, start to reply. Every path ends in a reply: the answer,
    SOMETHING_WENT_WRONG if it failed, or TOO_SLOW_MESSAGE if it ran past
    the time limit (with STILL_WORKING_MESSAGE sent on the way)."""
    from_number, body, send_fn = turn.from_number, turn.body, turn.send_fn
    settings = get_agent_settings().agent
    start = time.monotonic()
    outcome = _Outcome()
    notice = _StillWorkingNotice(send_fn, from_number, settings.still_working_seconds)
    try:
        await asyncio.wait_for(_produce_answer(turn, outcome), timeout=settings.turn_timeout_seconds)
    except TimeoutError:
        outcome.status = "TIMEOUT"
        outcome.error_message = f"no answer after {settings.turn_timeout_seconds:.0f}s"
        logger.error("agent turn timed out", extra={"from_number": from_number, "seconds": settings.turn_timeout_seconds})
        outcome.answer = TOO_SLOW_MESSAGE
    except Exception as error:
        outcome.status = "FAILED"
        outcome.error_message = f"{type(error).__name__}: {error}"
        logger.error("agent pipeline failed", exc_info=True, extra={"from_number": from_number})
        outcome.answer = SOMETHING_WENT_WRONG
    finally:
        await notice.stop()

    elapsed = time.monotonic() - start
    duration_ms = int(elapsed * 1000)
    agent_telemetry.replies.add(1, {"status": outcome.status})
    agent_telemetry.reply_duration.record(elapsed, {"status": outcome.status})
    await _record_agent_event(
        from_number, body, outcome.status, duration_ms, outcome.error_message, user_id=outcome.user_id,
    )
    agent_reply = outcome.agent_reply
    if agent_reply is None or outcome.status != "SUCCESS":
        agent_reply = AgentReply.from_text(outcome.answer)
    await send_agent_reply(send_fn, send_buttons_fn, from_number, agent_reply, confirm_fn=confirm_delivery_fn)
    await _send_carousels(turn, outcome)
