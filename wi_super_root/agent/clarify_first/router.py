"""Before the agent: ask first if details are missing. The one place Wi
asks clarifying questions about a request or an action.

Runs at the start of ainvoke_agent for numbers where it is on
(AgentConfig.clarify_first: "off", "demo" (demo numbers), or "all"). It
never scores: the criticality service is called only by the agent's
get_answer tool, on the complete question (criticality/gate.py).

1. Wi's previous reply was clarifying questions, and a one-word classifier
   says this message answers them (or says "just suggest") -> never a
   second round: the agent gets a note saying what was asked and - if Wi
   asked where they are - to save it with set_location.
2. Otherwise the readiness check (readiness.py) on this message:
   - a possible emergency -> never a question: the agent gets the message
     with URGENT_NOTE (what to do right now comes first);
   - a request, a situation or an action with blocking details missing ->
     Wi asks for exactly those (no set number; none when the message is
     clear);
   - ready -> the agent gets the message and, for a request or a
     situation, the verified details and what to assume.

A reply to a pending draft or reminder question is never checked
(graph.ainvoke_agent skips this for those). Questions a tool finds only
after a lookup ("two events match, which one?") stay with that tool.

The clarifying-questions reply is written into the thread like an agent
reply and marked (clarify/pending.clarify_message), so the next turn knows
what was asked.

Never raises: any failure leaves the turn to the agent, without a note.
"""
import logging
import uuid
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage

from wi_common.config import get_settings as get_data_access_settings
from wi_super_root.agent.clarify_first import pending, readiness
from wi_super_root.agent.memory import context as memory_context
from wi_super_root.agent.memory import messages as thread_messages
from wi_super_root.config import get_settings
from wi_super_root.whatsapp.reply import AgentReply

logger = logging.getLogger("wi_super_root.agent.clarify_first.router")


@dataclass(frozen=True)
class Decision:
    """A reply made here (the agent doesn't run), or a note to put in front
    of the user's message for the agent, or neither."""
    reply: AgentReply | None = None
    note: str | None = None


PASS = Decision()


def enabled_for(from_number: str) -> bool:
    mode = get_settings().agent.clarify_first.strip().lower()
    if mode == "all":
        return True
    return mode == "demo" and get_data_access_settings().feature_flags.is_demo_phone(from_number)


async def _record(graph: Any, user_id: uuid.UUID, message: str, reply: BaseMessage) -> None:
    await graph.aupdate_state(
        {"configurable": {"thread_id": str(user_id)}}, {"messages": [thread_messages.user_message(message), reply]},
    )


ANSWERED_PREFIX = "[The user is answering Wi's clarifying questions about "


def answered_note(question: str, needs_location: bool = False) -> str:
    note = (f'{ANSWERED_PREFIX}"{question}". '
            "Answer that question, using their answers.")
    if needs_location:
        note += " Wi asked where they are: if they said their area and city, save it with set_location first."
    return note + "]"


def clarified_question(thread: list[BaseMessage]) -> str | None:
    """When the user's latest message in `thread` answered Wi's clarifying
    questions: their original message, word for word, so the two can be
    shown together as they wrote them. Else None."""
    last = next((i for i in range(len(thread) - 1, -1, -1) if isinstance(thread[i], HumanMessage)), None)
    if last is None or not str(thread[last].content).startswith(ANSWERED_PREFIX):
        return None
    return pending.pending_clarification(thread[:last])


URGENT_NOTE = (
    "[This may be an emergency. Answer now, without asking first. Start with what to do right now: "
    "if it could be serious (a stroke, a heart problem, a poisoning, a bad fall), tell them to call the "
    "local emergency number or go to the nearest emergency room - or, for a pet, to call a vet or an "
    "emergency animal hospital now. Pass \"possible emergency\" in get_answer's details. Ask at most one "
    "short question, at the end, and only if the answer changes what they should do.]"
)


def details_note(check: readiness.Readiness) -> str:
    """For a request: what the user said and what to assume, for
    get_answer's details."""
    known, assumed = check.known_details(), check.assumptions()
    parts = []
    if known:
        parts.append(f"details they gave: {known}")
    if assumed:
        parts.append(f"not given (assume and say so): {', '.join(assumed)}")
    return f"[{'; '.join(parts)}]" if parts else ""


async def handle(graph: Any, user_id: uuid.UUID, from_number: str, message: str, profile_text: str) -> Decision:
    if not enabled_for(from_number):
        return PASS
    try:
        return await _handle(graph, user_id, message, profile_text)
    except Exception:
        logger.exception("clarify-first failed, the agent answers instead")
        return PASS


async def _handle(graph: Any, user_id: uuid.UUID, message: str, profile_text: str) -> Decision:
    if not memory_context.user_text(message):     # a scheduled task, not the user typing
        return PASS
    thread = await memory_context.load_thread(graph, str(user_id))
    earlier = memory_context.recent_exchanges(thread, memory_context.CLARIFY_TURNS)

    mark = pending.pending_mark(thread)
    asked_about = str(mark["question"]) if mark else None
    if asked_about is not None and await pending.answers_clarification(asked_about, message, user_id):
        logger.info("clarify-first", extra={"route": "answered"})
        return Decision(note=answered_note(asked_about, bool(mark and mark.get("needs_location"))))

    check = await readiness.check(message, earlier, profile_text, user_id=user_id)
    if check.urgent:
        logger.info("clarify-first", extra=readiness.record(check, "urgent"))
        details = details_note(check)
        return Decision(note=f"{URGENT_NOTE} {details}".strip())
    if not check.ready:
        logger.info("clarify-first", extra=readiness.record(check, "ask"))
        text = readiness.questions_message(check.missing)
        clarify = pending.clarify_message(text, message, thread_messages.stamped_id(), needs_location=check.asks_location)
        await _record(graph, user_id, message, clarify)
        return Decision(reply=AgentReply.from_text(text))

    note = details_note(check) if check.kind in ("request", "situation") else ""
    logger.info("clarify-first", extra=readiness.record(check, "agent"))
    return Decision(note=note or None)
