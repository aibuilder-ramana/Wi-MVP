"""Critical questions: clarify first, every time, then research with Exa.

Runs at the start of ainvoke_agent, only in wi-criticality "gate" mode
(criticality_gate.routing sets it for the turn; demo numbers today):

1. Wi's previous reply was clarifying questions, and a narrow classifier
   says this message answers them (or says "just suggest") -> research the
   question with Exa (helpers/_research.research) and send that.
2. Otherwise, the service calls this turn critical (a band in
   AgentConfig.research_bands) and a narrow classifier says it asks for
   advice, a recommendation or a plan -> send clarifying questions (as many as the question needs).
3. Anything else -> None: the agent answers as it always has.

Both replies are produced here, not by the agent: tested live, the agent
model told to call a tool for this asked its own questions instead, or
answered "just suggest" from memory. The decision is code plus two
one-word classifier calls (the same pattern as the confirm/cancel
classifier), and each reply is written into the thread like any other, so
the agent sees it on later turns.

Never raises: any failure returns None and the agent answers as before.
"""
import logging
import uuid
from typing import Any

from langchain_core.messages import BaseMessage

from . import chat_memory, criticality_gate
from .config import get_settings
from .helpers import _research
from .reply import AgentReply

logger = logging.getLogger("wi_super_root.agent.research_turn")


async def _is_critical() -> tuple[bool, str]:
    verdict = await criticality_gate.turn_verdict()
    if verdict is None or verdict.status != "ok":
        return False, "unknown"
    bands = {b.strip() for b in get_settings().agent.research_bands.split(",") if b.strip()}
    return verdict.band in bands, verdict.band


async def _earlier_messages(graph: Any, user_id: uuid.UUID) -> list[BaseMessage]:
    snapshot = await graph.aget_state({"configurable": {"thread_id": str(user_id)}})
    return list((snapshot.values or {}).get("messages") or [])


async def _record(graph: Any, user_id: uuid.UUID, question: str, reply: BaseMessage) -> None:
    """The turn, in the thread, as if the agent had answered it."""
    await graph.aupdate_state(
        {"configurable": {"thread_id": str(user_id)}}, {"messages": [chat_memory.user_message(question), reply]},
    )


async def handle(graph: Any, user_id: uuid.UUID, question: str) -> AgentReply | None:
    if not criticality_gate.active():
        return None
    try:
        return await _handle(graph, user_id, question)
    except Exception:
        logger.exception("research turn failed, the agent answers instead")
        return None


async def _handle(graph: Any, user_id: uuid.UUID, question: str) -> AgentReply | None:
    earlier = await _earlier_messages(graph, user_id)
    asked_about = _research.pending_clarification(earlier)
    if asked_about is not None and await _research.answers_clarification(asked_about, question, user_id):
        details = f"what they've said: {_research.recent_user_messages(earlier)} | {question}"
        logger.info("research turn", extra={"route": "research"})
        text = await _research.research(asked_about, details, user_id)
        await _record(graph, user_id, question, chat_memory.assistant_message(text))
        return AgentReply.from_text(text)

    critical, band = await _is_critical()
    if not critical or not await _research.wants_advice(question, user_id):
        return None
    logger.info("research turn", extra={"route": "clarify", "band": band})
    context = _research.recent_user_messages(earlier)
    text = await _research.clarifying_questions(question, f"earlier messages: {context}" if context else "", user_id)
    await _record(graph, user_id, question, _research.clarify_message(text, question, chat_memory.stamped_id()))
    return AgentReply.from_text(text)
