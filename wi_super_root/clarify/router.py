"""Before the agent answers: ask first if needed, then route by criticality.

Runs at the start of ainvoke_agent for numbers where it is on
(AgentConfig.clarify_first: "off", "demo" (demo numbers), or "all"):

1. Wi's previous reply was clarifying questions, and a one-word classifier
   says this message answers them (or says "just suggest") -> the question
   is complete; never a second round. Score the full question (original +
   answer) with wi-criticality: critical -> Exa research; otherwise the
   agent answers it, told what was asked and answered.
2. Otherwise the readiness check (readiness.py) on this message:
   - a request or an action with blocking details missing -> ask for
     exactly those (no set number; none when the message is clear);
   - ready -> this turn's criticality verdict: a critical request ->
     Exa research, with the verified details and stated assumptions;
     everything else -> the agent, as before.

Criticality is only used where Ramana's check runs in "gate" mode
(criticality_gate.active()); elsewhere ready messages go to the agent.
A reply to a pending draft or reminder question is never checked
(graph.ainvoke_agent skips this for those).

Replies made here are written into the thread like agent replies, so the
agent sees them later. The clarifying-questions reply is marked
(helpers/_research.clarify_message) so the next turn knows what was asked.

Never raises: any failure leaves the turn to the agent.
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
from wi_super_root.criticality import (
    client as criticality_client,
)
from wi_super_root.criticality import (
    context as criticality_context,
)
from wi_super_root.criticality import (
    gate as criticality_gate,
)
from wi_super_root.research import answer as _research
from wi_super_root.user import location as _location
from wi_super_root.user.profile import UserProfile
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


def _critical(verdict: criticality_client.Verdict | None) -> bool:
    if verdict is None or verdict.status != "ok":
        return False
    bands = {b.strip() for b in get_settings().agent.research_bands.split(",") if b.strip()}
    return verdict.band in bands


async def _rescore(question: str, answer: str) -> bool:
    """The full question, once the user has answered: the first message
    alone may have been too vague to judge."""
    prompt = criticality_context.prompt_for(f"{question}\n{answer}")
    if prompt is None:
        return False
    return _critical(await criticality_client.classify(prompt, []))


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


def answered_note(question: str) -> str:
    return (f'[The user is answering Wi\'s clarifying questions about "{question}". '
            "Answer that question, using their answers.]")


async def _research_reply(graph: Any, user_id: uuid.UUID, message: str, question: str, details: str) -> Decision:
    text = await _research.research(question, details, user_id)
    await _record(graph, user_id, message, chat_memory.assistant_message(text))
    return Decision(reply=AgentReply.from_text(text))


async def handle(graph: Any, user_id: uuid.UUID, from_number: str, message: str, profile: UserProfile) -> Decision:
    if not enabled_for(from_number):
        return PASS
    try:
        return await _handle(graph, user_id, message, profile)
    except Exception:
        logger.exception("clarify-first failed, the agent answers instead")
        return PASS


async def _handle(graph: Any, user_id: uuid.UUID, message: str, profile: UserProfile) -> Decision:
    if not criticality_context.user_text(message):     # a scheduled task, not the user typing
        return PASS
    thread = await _thread(graph, user_id)
    earlier = _user_messages(thread)

    mark = _research.pending_mark(thread)
    asked_about = str(mark["question"]) if mark else None
    if asked_about is not None and await _research.answers_clarification(asked_about, message, user_id):
        if mark and mark.get("needs_location"):
            profile = await _save_location_from(message, user_id, profile)
        critical = criticality_gate.active() and await _rescore(asked_about, message)
        logger.info("clarify-first", extra={"route": "answered", "critical": critical})
        if critical:
            details = _with_profile(f"what they've said: {' | '.join([*earlier, message])}", profile)
            return await _research_reply(graph, user_id, message, asked_about, details)
        return Decision(note=answered_note(asked_about))

    check = await readiness.check(message, earlier, profile.text(), user_id=user_id)
    if not check.ready:
        logger.info("clarify-first", extra=readiness.record(check, "ask"))
        text = readiness.questions_message(check.missing)
        clarify = _research.clarify_message(text, message, chat_memory.stamped_id(), needs_location=check.asks_location)
        await _record(graph, user_id, message, clarify)
        return Decision(reply=AgentReply.from_text(text))

    if check.kind == "request" and criticality_gate.active() and _critical(await criticality_gate.turn_verdict()):
        logger.info("clarify-first", extra=readiness.record(check, "research"))
        details = check.known_details()
        assumed = check.assumptions()
        if assumed:
            details = f"{details} | not given (assume and say so): {', '.join(assumed)}"
        return await _research_reply(graph, user_id, message, message, _with_profile(details, profile))

    logger.info("clarify-first", extra=readiness.record(check, "agent"))
    return PASS


def _with_profile(details: str, profile: UserProfile) -> str:
    known = profile.text().replace("\n", "; ")
    return f"{details} | about the user: {known}" if known else details


async def _save_location_from(message: str, user_id: uuid.UUID, profile: UserProfile) -> UserProfile:
    """Wi asked where they are: keep the answer (area + city only), so it
    never has to ask again."""
    location = await _location.extract(message, user_id)
    if location is None:
        return profile
    await _location.save_location(user_id, location)
    logger.info("location saved from a clarifying answer")
    return UserProfile(location, profile.timezone, profile.headline)
