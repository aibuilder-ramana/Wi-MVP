"""What may be sent to the criticality service, decided in one place,
agent/memory/chat/window.py:
- the question;
- the user's last 2 messages from the last 30 minutes (what bundles before
  v1.2 read);
- the agent's own window (what v1.2 reads): the older-turns summary and the
  last 10 turns as the user's and Wi's words (conversation_window), and
  what the user told Wi about themselves (about_user_text: identity,
  preferences, matched memories).

Never sent: tool calls or results (they hold email and calendar content),
scheduled-task runs, Wi's notes, the user's name, email or phone, or any
id. The service also masks emails, links and long numbers.
"""
import re
from collections.abc import Sequence
from datetime import datetime

from langchain_core.messages import BaseMessage, HumanMessage

from wi_super_root.agent.memory.chat import messages as thread_messages
from wi_super_root.agent.memory.chat import window as memory_context
from wi_super_root.agent.memory.chat.window import SCHEDULED_TASK_PREFIX, user_text  # noqa: F401 - re-exported

MAX_PROMPT_CHARS = 2000
# The service's limits on what goes with the question (wi_super_root/criticality/contract.py;
# tests_e2e/test_criticality_contract.py keeps the two in step). The policy
# itself lives in agent/memory/chat/window.py.
MAX_CONTEXT_CHARS = memory_context.CRITICALITY_CHARS
MAX_CONTEXT_MESSAGES = memory_context.CRITICALITY_MESSAGES
MAX_CONVERSATION_MESSAGES = 2 * memory_context.AGENT_TURNS      # a user and a Wi message per turn
MAX_CONVERSATION_CHARS = 600
MAX_SUMMARY_CHARS = 1500
MAX_ABOUT_USER_CHARS = 2000

_LINK = re.compile(r"(?i)(?:https?://|www\.|(?:[a-z0-9\-]+\.)+[a-z]{2,}/)\S*")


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
    """The user's recent messages in `history` that may go with the question."""
    return memory_context.recent_user_messages(history, keep=lambda text: prompt_for(text) is not None)


def conversation(history: Sequence[BaseMessage]) -> tuple[str, list[tuple[str, str]]]:
    """(summary, [(role, text)]) from the agent's own window, cut to the
    service's limits: the newest messages are kept when there are more."""
    summary, found = memory_context.conversation_window(history)
    pairs = [(e.role, e.text[:MAX_CONVERSATION_CHARS]) for e in found if e.text.strip()]
    return summary[:MAX_SUMMARY_CHARS], pairs[-MAX_CONVERSATION_MESSAGES:]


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
