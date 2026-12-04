"""Wi's clarifying-questions message in the thread, and whether the user's
next message answers it (agent/clarify_first/router.py).

The message is marked in its response_metadata (kept by the checkpointer,
never sent to the model provider), so the next turn knows what was asked.
"""
import logging
import uuid
from collections.abc import Sequence

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from llm_gateway.clients import acomplete
from llm_gateway.usage import Feature, LLMUsage
from wi_super_root.agent.llm import fast_client

logger = logging.getLogger("wi_super_root.agent.clarify_first.pending")

# The value is stored in existing threads: keep it as it is.
CLARIFY_MARK = "wi_research_clarify"


def clarify_message(text: str, question: str, message_id: str, needs_location: bool = False) -> AIMessage:
    mark = {"question": question, "needs_location": needs_location}
    return AIMessage(content=text, id=message_id, response_metadata={CLARIFY_MARK: mark})


def pending_mark(messages: Sequence[BaseMessage]) -> dict[str, object] | None:
    """What Wi asked about in its reply to the user's latest message, if
    that reply was clarifying questions: {"question", "needs_location"}."""
    last = _last_human_index(messages)
    if last is None:
        return None
    for message in messages[last + 1:]:
        mark = message.response_metadata.get(CLARIFY_MARK) if isinstance(message, AIMessage) else None
        if isinstance(mark, dict) and mark.get("question"):
            return mark
    return None


def _last_human_index(messages: Sequence[BaseMessage]) -> int | None:
    return next((i for i in range(len(messages) - 1, -1, -1) if isinstance(messages[i], HumanMessage)), None)


def pending_clarification(messages: Sequence[BaseMessage]) -> str | None:
    """The question Wi asked clarifying questions about, when that was Wi's
    reply to the user's latest message in `messages`; else None."""
    mark = pending_mark(messages)
    return str(mark["question"]) if mark else None


_FOLLOWUP_PROMPT = """The assistant asked the user clarifying questions about their question, and this is the user's next message. Answer with exactly one word.

ANSWER - it answers some of those questions, adds details, or tells the assistant to go ahead ("just suggest", "anything is fine", "skip").
OTHER - it is a different request or question."""


async def _one_word(system: str, prompt: str, labels: tuple[str, str], default: str, user_id: uuid.UUID) -> str:
    try:
        client = fast_client(LLMUsage(Feature.AGENT_RESEARCH, user_id))
        label = (await acomplete(client, system, prompt, 5, None, 0.0)).strip().upper()
    except Exception:
        logger.warning("clarify classifier failed", exc_info=True)
        return default
    return label if label in labels else default


async def answers_clarification(question: str, message: str, user_id: uuid.UUID) -> bool:
    """On failure: True - the user was just asked, so their reply most
    likely answers it."""
    prompt = f"The user's question: {question}\nTheir next message: {message}"
    return await _one_word(_FOLLOWUP_PROMPT, prompt, ("ANSWER", "OTHER"), "ANSWER", user_id) == "ANSWER"
