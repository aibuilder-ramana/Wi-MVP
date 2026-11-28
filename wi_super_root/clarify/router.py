"""Before the agent answers: ask first if details are missing, then hand the
agent the message together with its criticality score. The agent decides
what to do with it (research_with_sources for critical advice, Gmail or
Calendar first when the question involves the user's own data, set_location
when the user says where they are).

Runs at the start of ainvoke_agent for numbers where it is on
(AgentConfig.clarify_first: "off", "demo" (demo numbers), or "all"):

1. Wi's previous reply was clarifying questions, and a one-word classifier
   says this message answers them (or says "just suggest") -> never a
   second round: the full question (original + answer) is scored with
   wi-criticality, and the agent gets a note saying what was asked, the
   score, and - if Wi asked where they are - to save it with set_location.
2. Otherwise the readiness check (readiness.py) on this message: a request
   or an action with blocking details missing -> Wi asks for exactly those
   (no set number; none when the message is clear). Ready -> the agent gets
   the message with this turn's score and, for a critical request, the
   verified details and what to assume.

The score is only available where Ramana's check runs in "gate" mode
(criticality_gate.active()); elsewhere the agent gets no score note. A reply
to a pending draft or reminder question is never checked (graph.ainvoke_agent
skips this for those).

The clarifying-questions reply is written into the thread like an agent
reply and marked (research/answer.clarify_message), so the next turn knows
what was asked.

Never raises: any failure leaves the turn to the agent, without a note.
"""
import logging
import uuid
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage

from wi_common.config import get_settings as get_data_access_settings
from wi_super_root.agent.memory import chat_memory
from wi_super_root.clarify import readiness
from wi_super_root.config import get_settings
from wi_super_root.criticality import client as criticality_client
from wi_super_root.criticality import context as criticality_context
from wi_super_root.criticality import gate as criticality_gate
from wi_super_root.research import answer as _research
from wi_super_root.whatsapp.reply import AgentReply

logger = logging.getLogger("wi_super_root.clarify.router")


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


def is_critical(verdict: criticality_client.Verdict | None) -> bool:
    if verdict is None or verdict.status != "ok":
        return False
    bands = {b.strip() for b in get_settings().agent.research_bands.split(",") if b.strip()}
    return verdict.band in bands


def score_note(verdict: criticality_client.Verdict | None) -> str:
    """"[Criticality: critical, 0.91]", or "" when there is no usable score."""
    if verdict is None or verdict.status != "ok" or verdict.score is None:
        return ""
    label = "critical" if is_critical(verdict) else verdict.band.replace("_", " ")
    return f"[Criticality: {label}, {verdict.score:.2f}]"


async def _rescore(question: str, answer: str) -> criticality_client.Verdict | None:
    """The full question, once the user has answered: the first message
    alone may have been too vague to judge."""
    prompt = criticality_context.prompt_for(f"{question}\n{answer}")
    return None if prompt is None else await criticality_client.classify(prompt, [])


async def _thread(graph: Any, user_id: uuid.UUID) -> list[BaseMessage]:
    snapshot = await graph.aget_state({"configurable": {"thread_id": str(user_id)}})
    return list((snapshot.values or {}).get("messages") or [])


async def _record(graph: Any, user_id: uuid.UUID, message: str, reply: BaseMessage) -> None:
    await graph.aupdate_state(
        {"configurable": {"thread_id": str(user_id)}}, {"messages": [chat_memory.user_message(message), reply]},
    )


def _user_messages(messages: list[BaseMessage], count: int = 4) -> list[str]:
    """The user's last few messages, oldest first, without Wi's own notes."""
    texts = [
        criticality_context.user_text(m.content)
        for m in messages if isinstance(m, HumanMessage) and isinstance(m.content, str)
    ]
    return [t for t in texts if t][-count:]


def answered_note(question: str, needs_location: bool = False, score: str = "") -> str:
    note = (f'[The user is answering Wi\'s clarifying questions about "{question}". '
            "Answer that question, using their answers.")
    if needs_location:
        note += " Wi asked where they are: if they said their area and city, save it with set_location first."
    note += "]"
    return f"{note} {score}".strip()


def details_note(check: readiness.Readiness) -> str:
    """For a critical request: what the user said and what to assume, for
    research_with_sources' details."""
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
    if not criticality_context.user_text(message):     # a scheduled task, not the user typing
        return PASS
    thread = await _thread(graph, user_id)
    earlier = _user_messages(thread)

    mark = _research.pending_mark(thread)
    asked_about = str(mark["question"]) if mark else None
    if asked_about is not None and await _research.answers_clarification(asked_about, message, user_id):
        verdict = await _rescore(asked_about, message) if criticality_gate.active() else None
        logger.info("clarify-first", extra={"route": "answered", "critical": is_critical(verdict)})
        return Decision(note=answered_note(asked_about, bool(mark and mark.get("needs_location")), score_note(verdict)))

    check = await readiness.check(message, earlier, profile_text, user_id=user_id)
    if not check.ready:
        logger.info("clarify-first", extra=readiness.record(check, "ask"))
        text = readiness.questions_message(check.missing)
        clarify = _research.clarify_message(text, message, chat_memory.stamped_id(), needs_location=check.asks_location)
        await _record(graph, user_id, message, clarify)
        return Decision(reply=AgentReply.from_text(text))

    verdict = await criticality_gate.turn_verdict() if criticality_gate.active() else None
    note = score_note(verdict)
    if note and is_critical(verdict) and check.kind == "request":
        note = f"{note} {details_note(check)}".strip()
    logger.info("clarify-first", extra={**readiness.record(check, "agent"), "critical": is_critical(verdict)})
    return Decision(note=note or None)
