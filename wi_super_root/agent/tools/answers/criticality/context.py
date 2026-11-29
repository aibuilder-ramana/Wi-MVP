"""What of a conversation may be sent to the criticality service: the current
question and at most two earlier messages the user wrote.

Never sent: tool calls or results (they hold email and calendar content), Wi's
replies, the retention summary, scheduled-task runs, or any id. Only human
messages are read, with the text Wi itself adds to them removed. The service
also masks emails, links and long numbers.
"""
import re
from collections.abc import Sequence
from datetime import datetime

from langchain_core.messages import BaseMessage, HumanMessage

from wi_super_root.agent.memory import messages as thread_messages

MAX_PROMPT_CHARS = 2000
MAX_CONTEXT_CHARS = 500
MAX_CONTEXT_MESSAGES = 2

# graph.py prefixes a "yes"/"no" answered to a pending draft with this.
_CLASSIFIER_NOTE = re.compile(r"^\s*\[Pending-action classifier: [A-Z]+\]\s*")
# The start of internal_api.py's SCHEDULED_TASK_NOTE (which imports
# the pipeline, so it can't be imported here; a test keeps the two in step).
SCHEDULED_TASK_PREFIX = "[Scheduled task the user set up earlier"
_LINK = re.compile(r"(?i)(?:https?://|www\.|(?:[a-z0-9\-]+\.)+[a-z]{2,}/)\S*")


def user_text(content: str) -> str:
    """The user's own words in a human message, or "" if Wi wrote it."""
    text = _CLASSIFIER_NOTE.sub("", content).strip()
    return "" if text.startswith(SCHEDULED_TASK_PREFIX) else text


def _only_links(text: str) -> bool:
    return not any(c.isalnum() for c in _LINK.sub("", text))


def prompt_for(content: str) -> str | None:
    """The question to classify, or None when there is nothing to judge: an
    empty message, or only links (a profile link names a person)."""
    text = user_text(content)
    if not text or _only_links(text):
        return None
    return text[:MAX_PROMPT_CHARS]


def earlier_messages(history: Sequence[BaseMessage]) -> list[str]:
    """Up to two of the user's most recent messages in `history`, oldest first."""
    found: list[str] = []
    for message in reversed(history):
        if len(found) == MAX_CONTEXT_MESSAGES:
            break
        if not isinstance(message, HumanMessage) or not isinstance(message.content, str):
            continue
        text = prompt_for(message.content)
        if text:
            found.append(text[:MAX_CONTEXT_CHARS])
    return found[::-1]


def added_before(messages: Sequence[BaseMessage], moment: datetime) -> list[BaseMessage]:
    """The messages added before `moment`, told by their stamped ids
    (messages.py). Unstamped ones predate stamping, so they are older."""
    moment = moment.replace(microsecond=moment.microsecond // 1000 * 1000)    # stamps are in milliseconds
    return [m for m in messages if (at := thread_messages.stamped_time(m)) is None or at < moment]


def history_before(history: Sequence[BaseMessage], question: str) -> Sequence[BaseMessage]:
    """The messages before the latest human message whose content is
    `question` (used when an earlier question is replayed)."""
    for index in range(len(history) - 1, -1, -1):
        if isinstance(history[index], HumanMessage) and history[index].content == question:
            return history[:index]
    return []
