"""How long the agent remembers a conversation, and the summary that stands
in for what it no longer keeps.

The agent's conversation is one LangGraph thread per account (checkpointer.py,
thread_id = str(user_id)): every message, Wi reply, tool call and tool result.
compact_thread() keeps only the last AGENT_CHAT_RETENTION_DAYS (30) of it:
older turns are replaced by one short summary message (what the user prefers,
what is still in progress - never email text, numbers or addresses), and the
older checkpoints that still held them are deleted.

A message's age comes from its id: messages Wi adds are stamped
(stamped_id). Messages from before stamping get their time from the thread's
checkpoint history, the only place it is recorded; after the first compaction
every kept message carries a stamped id, because that history is then pruned.
"""
import re
import time
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage

from llm_gateway.credits import current

SUMMARY_MESSAGE_ID = "wi-chat-summary"
SUMMARY_PREFIX = "Summary of this conversation before the last {days} days (older messages are no longer kept):\n"
_STAMP = re.compile(r"^wi(\d{13})-")


def stamped_id(at: datetime | None = None) -> str:
    """A message id that records when the message was added."""
    millis = int((at.timestamp() if at else time.time()) * 1000)
    return f"wi{millis:013d}-{uuid.uuid4().hex[:12]}"


def stamped_time(message: BaseMessage) -> datetime | None:
    match = _STAMP.match(message.id or "")
    return datetime.fromtimestamp(int(match.group(1)) / 1000, tz=UTC) if match else None


def user_message(content: str) -> HumanMessage:
    req = current()
    metadata = {"wi_request": str(req.request_id)} if req and req.channel == "web" else {}
    return HumanMessage(content=content, id=stamped_id(), response_metadata=metadata)


def assistant_message(content: str) -> AIMessage:
    return AIMessage(content=content, id=stamped_id())


def is_summary(message: BaseMessage) -> bool:
    return message.id == SUMMARY_MESSAGE_ID


def first_kept_index(messages: Sequence[BaseMessage], times: dict[str, datetime], cutoff: datetime) -> int:
    """Index of the first message to keep: the first message at or after
    `cutoff` that isn't a tool result (a kept tool result would answer a
    tool call that was dropped). A message with no known time is kept.
    Everything before it goes into the summary."""
    for index, message in enumerate(messages):
        if is_summary(message) or isinstance(message, ToolMessage):
            continue
        at = times.get(message.id or "")
        if at is None or at >= cutoff:
            return index
    return len(messages)


def transcript(messages: Sequence[BaseMessage], max_chars: int = 12_000, per_message: int = 600) -> str:
    """What the summary is written from: the user's messages and Wi's
    replies, never tool results (those hold email and calendar content).
    The most recent text wins when it has to be cut."""
    lines: list[str] = []
    for message in messages:
        if isinstance(message, HumanMessage):
            who = "User"
        elif isinstance(message, AIMessage):
            who = "Wi"
        else:
            continue
        text = " ".join(str(message.text).split())[:per_message]
        if text:
            lines.append(f"{who}: {text}")
    joined = "\n".join(lines)
    return joined[-max_chars:]


def summary_message(text: str, days: int) -> SystemMessage:
    return SystemMessage(content=SUMMARY_PREFIX.format(days=days) + text.strip(), id=SUMMARY_MESSAGE_ID)


def previous_summary(messages: Sequence[BaseMessage]) -> str:
    for message in messages:
        if is_summary(message):
            content = message.content if isinstance(message.content, str) else str(message.content)
            return content.split("\n", 1)[1] if "\n" in content else ""
    return ""
