"""Search over kept conversations (owner, 2026-12-30: chats are kept, and Wi
should find what was said months ago, past the 10-19 turns it is sent).

    index(user_id, thread_id, messages, times)   the retention sweep adds a
                                                 thread's messages (chat_search_entries)
    find(user_id, query)                         the best matches, newest first
    forget_thread(thread_id)                     when a thread is deleted

What is indexed: the user's own words and Wi's replies. Never a turn that used
Gmail or Calendar (Wi's reply there is built from email or events, which go
after 30 days), never tool results, Wi's notes or summaries. Keyword search
(Postgres full text, any of the words), no model call. Never raises: a failed
index or search only means less found.
"""
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from sqlalchemy import text

from wi_common.db.session import db_manager
from wi_super_root.agent.memory.chat import messages as thread_messages
from wi_super_root.agent.memory.chat.window import user_text

logger = logging.getLogger("wi_super_root.agent.memory.chat.search")

# Tools whose results hold Gmail or Calendar content (agent/tools/google/).
GOOGLE_TOOLS = frozenset({
    "get_recent_emails", "search_emails", "draft_send_email", "draft_reply_email",
    "get_upcoming_events", "find_events", "find_free_slots", "draft_create_event", "draft_update_event",
    "draft_delete_event", "draft_respond_to_invite",
})
MAX_TEXT = 2000
FOUND = 6

_INSERT = text(
    "INSERT INTO chat_search_entries (id, user_id, thread_id, message_id, role, said_at, text) "
    "VALUES (:id, :user_id, :thread_id, :message_id, :role, :said_at, :text) "
    "ON CONFLICT (thread_id, message_id) DO NOTHING"
)
# The best matches, each with the line beside it in the same chat: Wi's reply
# after a matching user line, the user's line before a matching reply. The
# answer rarely repeats the words asked about ("a quiet hotel in Goa" ->
# "Try Ahilya by the Sea"), so a match alone would miss it.
_FIND = text(
    "WITH q AS (SELECT replace(plainto_tsquery('english', :q)::text, '&', '|')::tsquery AS query), "
    "hits AS (SELECT e.id, e.thread_id, e.role, e.said_at FROM chat_search_entries e, q "
    "  WHERE e.user_id = :user_id AND e.search @@ q.query "
    "  ORDER BY ts_rank(e.search, q.query) DESC, e.said_at DESC LIMIT :limit), "
    "shown AS (SELECT id FROM hits UNION "
    "  SELECT n.id FROM hits h CROSS JOIN LATERAL (SELECT x.id FROM chat_search_entries x "
    "    WHERE x.thread_id = h.thread_id AND x.user_id = :user_id AND x.role <> h.role AND ("
    "      (h.role = 'user' AND x.said_at >= h.said_at) OR (h.role = 'wi' AND x.said_at <= h.said_at)) "
    "    ORDER BY CASE WHEN h.role = 'user' THEN x.said_at END ASC, "
    "             CASE WHEN h.role = 'wi' THEN x.said_at END DESC, x.message_id LIMIT 1) n) "
    "SELECT e.said_at, e.role, e.text FROM chat_search_entries e JOIN shown USING (id) "
    "ORDER BY e.said_at, e.role = 'wi', e.message_id"
)


@dataclass(frozen=True)
class Found:
    said_at: datetime
    role: str          # "user" | "wi"
    text: str


def _wi_text(message: AIMessage) -> str:
    content = message.content
    if isinstance(content, list):
        content = " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return str(content or "").strip()


def entries(messages: Sequence[BaseMessage], times: dict[str, datetime]) -> list[tuple[str, str, datetime, str]]:
    """(message id, role, time, text) worth indexing, in order."""
    out: list[tuple[str, str, datetime, str]] = []
    starts = [i for i, m in enumerate(messages) if isinstance(m, HumanMessage)] + [len(messages)]
    for start, end in zip(starts, starts[1:], strict=False):
        human = messages[start]
        at = times.get(human.id or "") or thread_messages.stamped_time(human)
        if at is None or not human.id:
            continue
        if words := user_text(human.content):
            out.append((human.id, "user", at, words[:MAX_TEXT]))
        turn = messages[start + 1:end]
        if any(isinstance(m, ToolMessage) and m.name in GOOGLE_TOOLS for m in turn):
            continue                 # Wi's reply came from email or calendar
        for message in turn:
            if isinstance(message, AIMessage) and not message.tool_calls and message.id and (said := _wi_text(message)):
                out.append((message.id, "wi", times.get(message.id) or at, said[:MAX_TEXT]))
    return out


async def index(user_id: uuid.UUID, thread_id: str, messages: Sequence[BaseMessage], times: dict[str, datetime]) -> int:
    rows = entries(messages, times)
    if not rows:
        return 0
    try:
        async with db_manager.session() as session:
            for message_id, role, at, said in rows:
                await session.execute(_INSERT, {"id": uuid.uuid4(), "user_id": user_id, "thread_id": thread_id[:80],
                                                "message_id": message_id[:80], "role": role, "said_at": at,
                                                "text": said})
            await session.commit()
    except Exception:
        logger.warning("could not index a chat for search", exc_info=True)
        return 0
    return len(rows)


async def find(user_id: uuid.UUID, query: str, limit: int = FOUND) -> list[Found]:
    if not query.strip():
        return []
    try:
        async with db_manager.session() as session:
            rows = (await session.execute(_FIND, {"q": query[:500], "user_id": user_id, "limit": limit})).all()
    except Exception:
        logger.warning("chat search failed", exc_info=True)
        return []
    return [Found(at, role, said) for at, role, said in rows]


async def forget_thread(thread_id: str) -> None:
    try:
        async with db_manager.session() as session:
            await session.execute(text("DELETE FROM chat_search_entries WHERE thread_id = :t"), {"t": thread_id})
            await session.commit()
    except Exception:
        logger.warning("could not remove a deleted chat from search", exc_info=True)
