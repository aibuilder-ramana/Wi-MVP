"""The agent's answer/reply pipeline - channel-agnostic (whatsapp/webhook.py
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
FeatureFlags.demo_phone_allowlist gets Circle and Wi Expert carousels
after its real agent answer has been sent - see _send_recommendations.
For those numbers the wi-criticality service can also decide whether the
carousels are worth computing (criticality/gate.py).

A user with no Google connection is NOT gated here (2026-10-26)
- they still reach the real agent for anything that doesn't need Google
at all (general knowledge, web search). Each Google-touching tool
(get_recent_emails/search_emails/get_upcoming_events/confirm_pending - see agent/connections/google.py's
not_connected_message) returns its own real connect/reconnect link
inline only when actually invoked, so the prompt to connect is specific
to whatever question triggered it rather than blocking every single
message from an unconnected user regardless of what they asked.

Generic WhatsApp-delivery helpers (_send_chunked; splitting is in
whatsapp_format.split_for_whatsapp) and
QueryEvent logging moved here from the old answer_pipeline.py - still
needed regardless of which orchestration approach produces the answer.
"""
import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, List, Optional

from langchain_core.messages import HumanMessage, ToolMessage

from llm_gateway import budget
from llm_gateway import credits as billing
from wi_common import credits
from wi_common.config import FeatureFlags
from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import QueryEvent, User
from wi_common.db.session import db_manager
from wi_meta import ReplyButton
from wi_nudges import service as nudges_service
from wi_rag.answer import get_user_by_phone, not_linked_message
from wi_super_root import telemetry as agent_telemetry
from wi_super_root.agent.answers import expert_offer
from wi_super_root.agent.answers.criticality import context as criticality_context
from wi_super_root.agent.answers.criticality import gate as criticality_gate
from wi_super_root.agent.clarify.question import CLARIFY_ARTIFACT_KIND
from wi_super_root.agent.connections.linkedin_tool import LINKEDIN_ARTIFACT_KIND
from wi_super_root.agent.graph import ainvoke_agent, get_agent_graph, record_assistant_message
from wi_super_root.agent.memory.chat import window as memory_context
from wi_super_root.agent.memory.chat.threads import WEB, on_channel, thread_id_for
from wi_super_root.agent.waiting import open_items
from wi_super_root.config import get_settings as get_agent_settings
from wi_super_root.demo import compute_recommendation as compute_demo_recommendation
from wi_super_root.onboarding import sign_up
from wi_super_root.whatsapp import inbound, inbox, turn_lock
from wi_super_root.whatsapp.formatting import (
    BUTTON_BODY_MAX_CHARS,
    WHATSAPP_MAX_CHARS,
    split_for_whatsapp,
    to_whatsapp,
)
from wi_super_root.whatsapp.reply import AgentReply, OutboundMessage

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

_CHUNK_SEND_DELAY_SECONDS = 1.0
# The thread is read, alongside the agent, for the criticality check's
# context. Past this the check goes without context.
_HISTORY_READ_TIMEOUT_SECONDS = 1.0


# The channel's senders, injected by the webhook (whatsapp/webhook.py passes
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
    """Sends text as one message when it fits, otherwise as whole sections
    in up to 3 messages, each within WhatsApp's limit (whatsapp_format.
    split_for_whatsapp). confirm_fn is optional (whatsapp/webhook.py doesn't
    pass one today - no delivery-status wiring yet) - when given, each
    part's send is confirmed delivered before the next one goes out instead
    of a fixed delay. With chunked delivery off, a reply that fits goes out
    whole; one over the limit is still split, or Meta would refuse it.
    """
    chunked = get_data_access_settings().feature_flags.chunked_delivery_enabled
    if not chunked and len(text) <= WHATSAPP_MAX_CHARS:
        await asyncio.to_thread(send_fn, from_number, text)
        return
    chunks = split_for_whatsapp(text) if chunked else split_for_whatsapp(text, target=WHATSAPP_MAX_CHARS - 100)
    for index, chunk in enumerate(chunks):
        wamid = await asyncio.to_thread(send_fn, from_number, chunk)
        if confirm_fn is not None:
            await confirm_fn(wamid)
        elif index < len(chunks) - 1:
            await asyncio.sleep(_CHUNK_SEND_DELAY_SECONDS)


async def send_agent_reply(
    send_fn: SendText, send_buttons_fn: SendButtons | None, from_number: str, reply: AgentReply,
    confirm_fn: ConfirmDelivery | None = None,
) -> None:
    """Sends an AgentReply, converted to WhatsApp formatting. A message with
    buttons goes out as one interactive message; if its text is over
    WhatsApp's 1,024-character limit for those, the start goes as plain
    text and the last section carries the buttons. Plain text is split
    by split_for_whatsapp. If the buttons send fails the text is still
    delivered, so the user never loses the message itself."""
    for index, message in enumerate(reply.messages):
        if index:
            await asyncio.sleep(_CHUNK_SEND_DELAY_SECONDS)   # keep multi-message replies in order
        text = to_whatsapp(message.text)   # models write Markdown; WhatsApp would show it raw
        if message.buttons and send_buttons_fn is not None and len(text) > BUTTON_BODY_MAX_CHARS:
            # Too long for a buttons message: the start goes as text, the
            # last section carries the buttons (if it fits; else all text).
            parts = split_for_whatsapp(text, target=BUTTON_BODY_MAX_CHARS, max_messages=99)
            if len(parts) > 1 and len(parts[-1]) <= BUTTON_BODY_MAX_CHARS:
                await _send_chunked(send_fn, from_number, "\n\n".join(parts[:-1]), confirm_fn=confirm_fn)
                await asyncio.sleep(_CHUNK_SEND_DELAY_SECONDS)
                text = parts[-1]
        if message.buttons and send_buttons_fn is not None and len(text) <= BUTTON_BODY_MAX_CHARS:
            wamid = await asyncio.to_thread(send_buttons_fn, from_number, text, message.buttons)
            if wamid is None:
                await _send_chunked(send_fn, from_number, text, confirm_fn=confirm_fn)
            else:
                # So a swipe-reply to this message goes to its item (reply/handle.for_swipe).
                await open_items.remember_sent(message.buttons, wamid)
                if confirm_fn is not None:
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
    # Every message this turn answers (several sent close together, inbox.py).
    message_ids: tuple[str, ...] = ()
    # The previous message this one continues: it came in before that reply went out.
    follows: str | None = None
    # The WhatsApp id of Wi's message this one swipe-replies to, if any.
    reply_to: str | None = None


@dataclass
class _Outcome:
    """What answering a turn produced: the status recorded for monitoring,
    the answer (and the agent's full reply, when it ran), and, for a demo
    number, what to recommend against once the answer has been sent."""
    credit_request: billing.CreditRequest | None = None
    status: str = "SUCCESS"
    answer: str = ""
    user_id: uuid.UUID | None = None
    error_message: str | None = None
    agent_reply: AgentReply | None = None
    # Demo only. None: no carousels this turn.
    recommendation_query: str | None = None
    replayed: bool = False          # an earlier question was answered instead (LinkedIn replay)
    # Demo only, when the criticality check is on (criticality/gate.py).
    classification: criticality_gate.Classification | None = None
    # get_answer decided "research" this turn: an expert may follow (both channels).
    researched: bool = False
    question: str = ""


# (kind, sender, raw_data) - one carousel ready to send
_Carousel = tuple[str, SendCarousel, list[dict[str, Any]]]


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


async def _thread_messages(user_id: uuid.UUID) -> list[Any]:
    """The account's conversation as the checkpoint has it now."""
    return await memory_context.load_thread(get_agent_graph(), thread_id_for(user_id))


async def _history_before_turn(user_id: uuid.UUID, turn_started: datetime) -> list[Any]:
    """The thread as it was before this turn, or [] if it can't be read
    quickly. The agent may already be adding this turn, so anything added
    since it started is left out. Never raises: only the criticality check's
    context depends on it."""
    try:
        messages = await asyncio.wait_for(_thread_messages(user_id), _HISTORY_READ_TIMEOUT_SECONDS)
        return criticality_context.added_before(messages, turn_started)
    except Exception:
        logger.warning("could not read the thread for the criticality check", exc_info=True)
        return []


async def _last_tool_message(user_id: uuid.UUID) -> tuple[str | None, Any]:
    """The name/artifact of the last tool THIS turn called, or (None,
    None) if this turn's reply was plain text with no tool call at all.
    Walking back from the end of the checkpoint's message list, the
    first ToolMessage found before any HumanMessage is this turn's own -
    a turn is always [HumanMessage, ...tool/AI pairs..., final AIMessage],
    never containing another HumanMessage partway through, so hitting one
    first means no tool ran.
    """
    for message in reversed(await _thread_messages(user_id)):
        if isinstance(message, HumanMessage):
            return None, None
        if isinstance(message, ToolMessage):
            return message.name, getattr(message, "artifact", None)
    return None, None


async def _previous_human_message(user_id: uuid.UUID) -> str | None:
    """The human message BEFORE this turn's own - e.g. the career question
    that made career_context ask for LinkedIn in the first place, one
    turn before the one where connect_linkedin actually ran. Same "find
    the real question behind this turn" idea as internal_api.py's
    _last_human_message for Google's connect flow, just read off the live
    checkpoint instead of reasoning about which tool preceded which.
    """
    human_seen = 0
    for message in reversed(await _thread_messages(user_id)):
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
    # get_answer asked the user questions first (agent/clarify/question.py): the
    # expert card waits for the answer that follows their reply.
    if last_tool_name == "get_answer" and isinstance(last_tool_artifact, dict) \
            and last_tool_artifact.get("kind") == CLARIFY_ARTIFACT_KIND:
        return None
    recommendation_query = turn.body
    # The question research answered: after clarifying questions the user's
    # message is only their answers ("Kerala, 4 days").
    if last_tool_name == "get_answer" and isinstance(last_tool_artifact, dict) \
            and last_tool_artifact.get("question"):
        recommendation_query = str(last_tool_artifact["question"])
    if last_tool_name == "connect_linkedin":
        previous_question = await _previous_human_message(user.id)
        if previous_question:
            # Mirrors the Google connect flow's own replay
            # (internal_api.py's google_connected) -
            # just synchronous here, since LinkedIn connects
            # entirely in-band with no separate OAuth-
            # callback HTTP call to hang a replay off of.
            outcome.agent_reply = await ainvoke_agent(user.id, turn.from_number, previous_question)
            outcome.answer = outcome.agent_reply.text
            outcome.replayed = True
            recommendation_query = previous_question
        else:
            skip_recommendation = True  # nothing to replay against
    return None if skip_recommendation else recommendation_query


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
    key = uuid.uuid5(uuid.NAMESPACE_URL, f"wi:whatsapp:{turn.message_id}") if turn.message_id else None
    try:
        outcome.credit_request = await credits.start(user.id, "whatsapp", key=key)
    except credits.DuplicateRequest:
        outcome.status = "DUPLICATE"
        return
    except credits.CreditError as error:
        outcome.status = "FAILED"
        outcome.answer = error.detail["message"]
        return
    with billing.charged_to(outcome.credit_request):
        await _run_agent(turn, user, flags, outcome)
    if flags.is_demo_phone(user.phone_number):
        # Before sending: a LinkedIn replay replaces the answer.
        query = outcome.recommendation_query = await _recommendation_query(turn, user, outcome)
        if outcome.classification is not None and query is not None \
                and criticality_gate.needs_retarget(outcome.classification, query, turn.body,
                                                    replayed=outcome.replayed):
            outcome.classification.retarget(query)


async def _run_agent(turn: _Turn, user: User, flags: FeatureFlags, outcome: _Outcome) -> None:
    """The agent's answer to the turn, with the criticality check alongside -
    shared by WhatsApp and the website (answer_on_web)."""
    outcome.user_id = user.id
    mode = flags.criticality_mode_for(user.phone_number)
    if mode != "off":
        # The read and the call both run alongside the agent; the verdict is
        # awaited only once the answer is ready.
        history = _history_before_turn(user.id, datetime.now(UTC))
        # Gate mode: nothing is scored unless the agent calls get_answer
        # (criticality/gate.py); shadow mode scores now.
        outcome.classification = criticality_gate.start(mode, turn.body, history, deferred=mode == "gate")
    with criticality_gate.routing(outcome.classification), criticality_gate.recording_decision() as decisions:
        follow_up = {"follows": turn.follows} if turn.follows else {}
        if turn.reply_to:
            follow_up["reply_to"] = turn.reply_to
        outcome.agent_reply = await ainvoke_agent(user.id, turn.from_number, turn.body, inbound_message_id=turn.message_id,
                                                  **follow_up)
    # The last complete question get_answer saw this turn decides (none: no expert).
    if decisions:
        outcome.researched, outcome.question = decisions[-1]
    outcome.answer = outcome.agent_reply.text


async def _produce_answer(turn: _Turn, outcome: _Outcome) -> None:
    """Fills `outcome`: the agent is off, the number is not linked, a new number signing up, or the real agent."""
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
        await _sign_up_and_answer(turn, flags, outcome)


async def _sign_up_and_answer(turn: _Turn, flags: FeatureFlags, outcome: _Outcome) -> None:
    """A new number: its account is created and the welcome sent (onboarding/
    signup.py), then its first message is answered like any other - never
    lost behind the welcome. Wi full: that is the whole reply."""
    signup = await sign_up(turn.from_number, turn.profile_name)
    user = await get_user_by_phone(turn.from_number) if signup.created else None
    if user is None:
        outcome.status = "PRESIGNUP"
        outcome.answer = signup.welcome
        return
    await _answer_signed_in(turn, user, flags, outcome)
    if signup.welcome and outcome.agent_reply is not None:
        # The template didn't go out: its plain-text stand-in comes first.
        outcome.agent_reply = AgentReply([OutboundMessage(signup.welcome), *outcome.agent_reply.messages],
                                         billable=outcome.agent_reply.billable)
        outcome.answer = outcome.agent_reply.text


async def _compute_carousels(turn: _Turn, user_id: uuid.UUID, query: str, *, decided: bool = False) -> list[_Carousel]:
    """Additive only - a whitelisted number's own real answer
    from the real agent is untouched; this just tacks the
    demo Circle "people you might ask" and Wi Expert carousels
    after it, sourced from the shared demo template graph (see
    circle/demo.py's resolve_circle_user_id on the
    wi_web_service side for the same allowlist check)."""
    carousels: list[_Carousel] = []
    for rec in await compute_demo_recommendation(user_id, query, decided=decided):
        if turn.send_carousel_fn is not None and rec.kind == "circle_people" and len(rec.finalists) >= 2:
            carousels.append(("circle", turn.send_carousel_fn, rec.finalists))
        # The generated-expert carousel is gone: a researched answer is followed by
        # a real listed expert instead (_offer_expert), as on the website.
        # No text-only fallback - a recommendation that
        # isn't carousel-worthy is just skipped rather
        # than blending demo-sourced text into a real
        # answer.
    return carousels


async def _send_carousels(turn: _Turn, carousels: list[_Carousel], query: str) -> None:
    for kind, send_carousel, raw_data in carousels:
        try:
            await send_carousel(turn.from_number, raw_data, query)
        except Exception:
            logger.error("carousel send failed", exc_info=True, extra={"from_number": turn.from_number, "kind": kind})


async def _recommend(turn: _Turn, user_id: uuid.UUID, query: str, mode: str, *, decided: bool = False) -> set[str]:
    """Computes and sends the carousels; returns which sources produced one."""
    started = time.monotonic()
    carousels = await _compute_carousels(turn, user_id, query, decided=decided)
    agent_telemetry.recommendation_duration.record(time.monotonic() - started, {"mode": mode})
    await _send_carousels(turn, carousels, query)
    return {kind for kind, _, _ in carousels}


async def _send_recommendations(turn: _Turn, outcome: _Outcome) -> None:
    """Demo only, after the answer has gone out. In criticality "gate" mode
    the carousels follow only a question get_answer researched; "shadow"
    only records what it would have done. A failure here is logged and nothing more: the user
    already has their answer."""
    query, user_id = outcome.recommendation_query, outcome.user_id
    if outcome.status != "SUCCESS" or query is None or user_id is None:
        return
    classification = outcome.classification
    try:
        if classification is None:
            await _recommend(turn, user_id, query, "off")
            return
        mode = classification.mode
        verdict = await classification.verdict() if mode == "gate" else None
        # Gate mode: the cards follow get_answer's one decision for this turn
        # (research or not). No get_answer, no score, no cards.
        if mode == "gate" and not criticality_gate.cards_follow(classification, verdict):
            criticality_gate.record(mode, verdict, None)
            return
        # Already decided: the card sources don't check relevance again.
        produced = await _recommend(turn, user_id, query, mode, decided=mode == "gate")
        if mode == "shadow":
            verdict = await classification.verdict()
        criticality_gate.record(mode, verdict, produced)
    except Exception:
        logger.error("recommendations failed", exc_info=True, extra={"from_number": turn.from_number})


async def _recommend_within(turn: _Turn, outcome: _Outcome, seconds: float) -> None:
    """_send_recommendations with what is left of the turn's time limit: this
    number's next message waits for it (_one_turn_at_a_time)."""
    try:
        await asyncio.wait_for(_send_recommendations(turn, outcome), timeout=max(seconds, 1.0))
    except TimeoutError:
        logger.error("recommendations timed out", extra={"from_number": turn.from_number, "seconds": round(seconds)})


async def _with_criticality_note(reply: AgentReply, outcome: _Outcome) -> AgentReply:
    """For testing (FEATURE_CRITICALITY_SHOW_SCORE): the reply with the
    criticality score under it, for a turn that was checked (demo numbers).
    The note is only sent - it never enters the conversation history."""
    classification = outcome.classification
    if classification is None or outcome.status != "SUCCESS":
        return reply
    if not get_data_access_settings().feature_flags.criticality_show_score:
        return reply
    try:
        note = criticality_gate.score_note(
            classification.mode, await classification.verdict(), outcome.recommendation_query is not None,
            classification.deep,
        )
    except Exception:
        logger.error("criticality note failed", exc_info=True)
        return reply
    return reply.with_note(note)


# One turn at a time per phone number. Each WhatsApp message arrives as its
# own webhook call and runs as its own background task, so without this two
# quick messages ran side by side on the same conversation: the second could
# be answered first, or both replies arrive together. asyncio.Lock hands the
# lock over in arrival order, so replies go out in the order the messages
# came in. One replica serves the webhook, but a deploy overlaps the old and
# new process for a while: turn_lock.py adds a Postgres advisory lock so a
# second process waits too.
_turn_locks: dict[str, asyncio.Lock] = {}
_turn_waiters: dict[str, int] = {}
_INBOX = inbox.Inbox()


@contextlib.asynccontextmanager
async def _one_turn_at_a_time(from_number: str) -> AsyncIterator[None]:
    lock = _turn_locks.setdefault(from_number, asyncio.Lock())
    _turn_waiters[from_number] = _turn_waiters.get(from_number, 0) + 1
    if lock.locked():
        agent_telemetry.turns_queued.add(1)
    asked = time.monotonic()
    try:
        async with lock, turn_lock.across_processes(from_number, get_agent_settings().agent.turn_timeout_seconds):
            agent_telemetry.turn_wait.record(time.monotonic() - asked)
            agent_telemetry.turns_in_progress.add(1)
            try:
                yield
            finally:
                agent_telemetry.turns_in_progress.add(-1)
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


async def _answer_and_send(
    turn: _Turn, outcome: _Outcome, send_buttons_fn: SendButtons | None, confirm_fn: ConfirmDelivery | None,
) -> None:
    """Produces the answer, records the turn and sends the reply. Every path
    ends in a reply: the answer, SOMETHING_WENT_WRONG if it failed, or
    TOO_SLOW_MESSAGE if it ran past the time limit (with
    STILL_WORKING_MESSAGE sent on the way)."""
    from_number = turn.from_number
    settings = get_agent_settings().agent
    start = time.monotonic()
    notice = _StillWorkingNotice(turn.send_fn, from_number, settings.still_working_seconds)
    try:
        await asyncio.wait_for(_produce_answer(turn, outcome), timeout=settings.turn_timeout_seconds)
    except budget.LLMBudgetExceeded as exc:
        outcome.status = "FAILED"
        outcome.answer = budget.TASK_MESSAGE if isinstance(exc, budget.TaskLimitReached) else budget.DAILY_MESSAGE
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

    if outcome.status == "DUPLICATE":
        return
    _apply_refusal(outcome, outcome.credit_request)
    elapsed = time.monotonic() - start
    duration_ms = int(elapsed * 1000)
    agent_telemetry.replies.add(1, {"status": outcome.status})
    agent_telemetry.reply_duration.record(elapsed, {"status": outcome.status})
    await _record_agent_event(
        from_number, turn.body, outcome.status, duration_ms, outcome.error_message, user_id=outcome.user_id,
    )
    agent_reply = outcome.agent_reply
    if agent_reply is None or outcome.status != "SUCCESS":
        agent_reply = AgentReply.from_text(outcome.answer)
    agent_reply = await _with_criticality_note(agent_reply, outcome)
    await _deliver(turn, outcome, agent_reply, send_buttons_fn, confirm_fn)
    _INBOX.replied(from_number, turn.body)
    await _offer_expert(turn, outcome, confirm_fn)
    for message_id in turn.message_ids or (turn.message_id,):
        await _mark_replied(message_id)


def _apply_refusal(outcome: _Outcome, req: billing.CreditRequest | None) -> None:
    if req and req.refusal:
        outcome.status = "FAILED"
        outcome.answer = budget.refusal_message(req.refusal)
        outcome.researched = False


async def _deliver(turn: _Turn, outcome: _Outcome, reply: AgentReply,
                   buttons: SendButtons | None, confirm: ConfirmDelivery | None) -> None:
    """Charge only once Meta has accepted every part of the reply, including its cost line."""
    req = outcome.credit_request
    if not req or req.blocked or outcome.status != "SUCCESS" or not reply.messages or not reply.billable:
        await send_agent_reply(turn.send_fn, buttons, turn.from_number, reply, confirm_fn=confirm)
        return

    # Sent exactly as an unpaid reply would be (a refused part never stops the turn); only
    # a reply Meta accepted in full is charged.
    accepted = True

    def tracked_send(number: str, body: str) -> str | None:
        nonlocal accepted
        sent = turn.send_fn(number, body)
        accepted = accepted and bool(sent)
        return sent

    original = reply
    welcome = None
    try:
        async with db_manager.session() as session:
            receipt = await credits.charge(session, req, preview=True)
            if billing.visible(req.payer):
                welcome = await credits.take_welcome(session, req.payer, preview=True)
            if welcome:
                reply = reply.with_note(welcome)
            if receipt:
                reply = reply.with_note(credits.line(receipt))
    except Exception:
        logger.exception("Wallet unavailable at delivery, sending the answer free")
        await send_agent_reply(turn.send_fn, buttons, turn.from_number, original, confirm_fn=confirm)
        return
    await send_agent_reply(tracked_send, buttons, turn.from_number, reply, confirm_fn=confirm)
    if not accepted:
        logger.warning("WhatsApp did not accept the whole reply, not charged", extra={"request_id": str(req.request_id)})
        return
    try:
        async with db_manager.session() as session:
            await credits.charge(session, req)
            if welcome:
                await credits.take_welcome(session, req.payer)
    except Exception:
        logger.exception("Delivered WhatsApp answer could not settle", extra={"request_id": str(req.request_id)})


async def _offer_expert(turn: _Turn, outcome: _Outcome, confirm_fn: ConfirmDelivery | None) -> None:
    """After a researched answer (get_answer's decision, the same as the
    website's card): the listed expert who fits, with a link into the user's
    chat with them (agent/answers/expert_offer.py). Never fails the turn."""
    if outcome.status != "SUCCESS" or not outcome.researched or outcome.user_id is None:
        return
    try:
        text = await expert_offer.offer(outcome.user_id, outcome.question or turn.body, outcome.answer)
        if text:
            await _send_chunked(turn.send_fn, turn.from_number, text, confirm_fn)
            # Kept in the conversation, as on the website (owner, 2026-12-15), without the link.
            await record_assistant_message(outcome.user_id, turn.from_number, expert_offer.kept_text(text))
    except Exception:
        logger.error("expert offer failed", exc_info=True, extra={"from_number": turn.from_number})


async def _mark_replied(message_id: str | None) -> None:
    """So the restart recovery (recovery.py) never apologises for a message
    whose answer was already sent. Best effort: a failure only means an
    unneeded apology if the process then dies before the turn ends."""
    if not message_id or not get_data_access_settings().feature_flags.nudges_plumbing_enabled:
        return
    try:
        await inbound.mark_replied(message_id)
    except Exception:
        logger.warning("could not mark the inbound message replied", exc_info=True)


async def _answer_via_agent(  # noqa: PLR0913 - every channel and test passes these senders by name; bundled into _Turn inside
    from_number: str, body: str, send_fn: SendText, confirm_delivery_fn: ConfirmDelivery | None = None,
    send_carousel_fn: SendCarousel | None = None, send_expert_carousel_fn: SendCarousel | None = None,
    profile_name: str | None = None, message_id: str | None = None, send_buttons_fn: SendButtons | None = None,
    reply_to: str | None = None,
) -> None:
    """send_carousel_fn/send_expert_carousel_fn are optional, injected the
    same way send_fn is (see module docstring's channel-agnostic goal) -
    whatsapp/webhook.py passes its own Meta-specific carousel senders;
    without them, this function behaves exactly as before. The
    recommendations (agent/recommendations/: Circle and Wi Expert) are
    sent after the real agent answer, additively, for a user whose phone
    is on FeatureFlags.demo_phone_allowlist (see _send_recommendations).
    """
    item = inbox.Inbound(body, message_id, tap=open_items.parse_tap(body) is not None, reply_to=reply_to)
    _INBOX.add(from_number, item)
    settings = get_agent_settings().agent
    async with _one_turn_at_a_time(from_number):
        taken = await _INBOX.take(from_number, item, settings.message_merge_seconds, settings.message_merge_max_seconds)
        if taken is None:
            return              # answered together with an earlier message (inbox.py)
        if len(taken.items) > 1:
            agent_telemetry.messages_merged.add(len(taken.items) - 1)
        await _answer_turn(
            _Turn(from_number, taken.body, send_fn, profile_name, taken.items[0].message_id, send_carousel_fn,
                  send_expert_carousel_fn, taken.message_ids, taken.follows, taken.reply_to),
            confirm_delivery_fn, send_buttons_fn,
        )


async def _answer_turn(turn: _Turn, confirm_delivery_fn: ConfirmDelivery | None, send_buttons_fn: SendButtons | None) -> None:
    """One message, start to finish: the reply, then (demo) the carousels."""
    deadline = time.monotonic() + get_agent_settings().agent.turn_timeout_seconds
    outcome = _Outcome()
    try:
        await _answer_and_send(turn, outcome, send_buttons_fn, confirm_delivery_fn)
        await _recommend_within(turn, outcome, deadline - time.monotonic())
    finally:
        if outcome.classification is not None:
            outcome.classification.cancel()   # a call nothing is waiting for any more


def _not_sent(_to: str, _text: str) -> str | None:
    """The website's turn sends nothing on WhatsApp: its reply goes back to the page."""
    return None


async def answer_on_web(user: User, body: str, chat_id: uuid.UUID | None = None) -> AgentReply:
    """See _answer_on_web: the whole turn runs in that web chat's own
    conversation (memory/chat/threads.py)."""
    with on_channel(WEB, chat_id):
        return await _answer_on_web(user, body)


async def _answer_on_web(user: User, body: str) -> AgentReply:
    """A message typed on the website (wi_web_service /api/chat): the same
    agent, conversation and waiting list as WhatsApp, under the same
    one-turn-at-a-time lock, so a web message and a WhatsApp message never
    run side by side on one conversation. The reply is returned, not sent:
    nothing goes out on WhatsApp, and the WhatsApp-only steps (the 24-hour
    reminder window, undelivered-reminder notes, demo carousels, merging
    messages sent close together) are left out. Every path returns a reply:
    the answer, SOMETHING_WENT_WRONG or TOO_SLOW_MESSAGE."""
    from_number = user.phone_number or ""
    flags = get_data_access_settings().feature_flags
    if not flags.agent_enabled_for(from_number):
        return AgentReply.from_text(NOT_YET_AVAILABLE_MESSAGE)
    settings = get_agent_settings().agent
    turn = _Turn(from_number, body, _not_sent)
    outcome = _Outcome()
    # A website account without a WhatsApp number (signed in with Google, or a
    # guest) has no number to lock on: its turns are serialised by account.
    # The website is its own conversation (memory/chat/threads.py): every
    # thread read and write in this turn is the web thread.
    async with _one_turn_at_a_time(from_number or f"web:{user.id}"):
        start = time.monotonic()
        try:
            await asyncio.wait_for(_run_agent(turn, user, flags, outcome), timeout=settings.turn_timeout_seconds)
        except budget.LLMBudgetExceeded as exc:
            outcome.status = "FAILED"
            outcome.answer = budget.TASK_MESSAGE if isinstance(exc, budget.TaskLimitReached) else budget.DAILY_MESSAGE
        except TimeoutError:
            outcome.status, outcome.error_message = "TIMEOUT", f"no answer after {settings.turn_timeout_seconds:.0f}s"
            logger.error("web turn timed out", extra={"user_id": str(user.id)})
            outcome.answer = TOO_SLOW_MESSAGE
        except Exception as error:
            outcome.status, outcome.error_message = "FAILED", f"{type(error).__name__}: {error}"
            logger.error("web turn failed", exc_info=True, extra={"user_id": str(user.id)})
            outcome.answer = SOMETHING_WENT_WRONG
        _apply_refusal(outcome, billing.current())
        elapsed = time.monotonic() - start
        agent_telemetry.replies.add(1, {"status": outcome.status, "channel": "web"})
        agent_telemetry.reply_duration.record(elapsed, {"status": outcome.status, "channel": "web"})
        await _record_agent_event(from_number, body, outcome.status, int(elapsed * 1000), outcome.error_message,
                                  user_id=user.id)
        try:
            reply = outcome.agent_reply if outcome.agent_reply is not None and outcome.status == "SUCCESS" \
                else AgentReply.from_text(outcome.answer)
            noted = await _with_criticality_note(reply, outcome)
            noted.researched = outcome.researched and outcome.status == "SUCCESS"
            noted.question = outcome.question
            noted.billable = outcome.status == "SUCCESS" and reply.billable
            return noted
        finally:
            if outcome.classification is not None:
                outcome.classification.cancel()
