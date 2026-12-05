"""reply_to_user: the one tool for talking without doing anything - asking
the user a question Wi needs answered before it can act, or a short
greeting or thanks.

Why it exists: the agent's first step on every message must be a tool call
(graph.py, AGENT_REQUIRE_TOOL_FIRST), so gpt-4o can't answer from its own
knowledge - live it sent a generic "how to prepare for system design" list
instead of using get_answer (2026-12-04). It still needs a way to ask
"which one?" or say "you're welcome".

It can't become a way round that rule: code checks the length. Anything
longer than MAX_CHARS - an answer, advice or a plan - is not sent; the
user's own message goes to get_answer instead, and that reply is sent.
The text goes to the user exactly as given, and ends the turn.
"""
import logging
from typing import Annotated, Any

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from wi_super_root.agent.memory.chat import window as memory_context
from wi_super_root.agent.tools.answers import get_answer_tool

logger = logging.getLogger("wi_super_root.agent.tools.reply")

REPLY_ARTIFACT_KIND = "reply_to_user"
MAX_CHARS = 300


def latest_user_words(messages: list[Any]) -> str:
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return memory_context.user_text(message.content)
    return ""


@tool(response_format="content_and_artifact", return_direct=True)
async def reply_to_user(
    message: str, config: RunnableConfig, state: Annotated[dict[str, Any], InjectedState],
) -> tuple[str, dict[str, Any]]:
    """Send the user a short message when no other tool fits:
    - a question you need answered before you can act ("Who should the email go to, and what should it say?",
      "Which one - the email to Ravi or the dentist event?"), or what to do when a message is unclear;
    - a short greeting, thanks or acknowledgment ("You're welcome!").
    NEVER for answering a question, giving advice, information, steps or a plan - that is always get_answer,
    even if you know the answer. At most 300 characters; it is sent exactly as written and ends your turn."""
    text = message.strip()
    if text and len(text) <= MAX_CHARS:
        return text, {"kind": REPLY_ARTIFACT_KIND, "text": text}
    # Too long to be a question or a thanks: it's an answer from gpt-4o's own
    # knowledge. Send the user's message through get_answer instead.
    question = latest_user_words(state.get("messages") or [])
    logger.info("reply_to_user too long, sent to get_answer", extra={"chars": len(text)})
    content, artifact = await get_answer_tool.answer(question, "", config, state)
    if isinstance(artifact, dict) and artifact.get("text"):
        return content, artifact
    return content, {"kind": REPLY_ARTIFACT_KIND, "text": content}
