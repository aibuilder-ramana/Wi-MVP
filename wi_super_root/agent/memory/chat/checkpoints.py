"""Postgres-backed conversation memory for the agent graph.

Without this, every WhatsApp message was handled as a brand-new,
isolated graph.ainvoke() call with no messages from earlier in the
conversation (confirmed live 2026-10-23: a user confirming a drafted
email with a bare "YES" did nothing, since the model had no record of
having drafted anything - draft_send_email/confirm_pending's own
Postgres-backed pending-action lookup papered over this for that one
case, but any other reference back to an earlier turn - "his email
again", "move that to 3pm" - had nothing to resolve against).

AsyncPostgresSaver persists the full LangGraph message history per
thread_id (see graph.py - thread_id is str(user_id), not the channel
address, so a conversation survives across separate webhook calls,
across restarts/redeploys, and across channels for the same account -
not just within one process's memory).
"""
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, ToolCall, ToolMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg_pool import AsyncConnectionPool

from wi_common.config import get_settings as get_data_access_settings

logger = logging.getLogger("wi_super_root.agent.memory.chat.checkpoints")

_pool: AsyncConnectionPool | None = None
_checkpointer: AsyncPostgresSaver | None = None


def _psycopg_dsn() -> str:
    # wi_common's DATABASE_URL is an asyncpg DSN (postgresql+asyncpg://...) -
    # psycopg3 wants the plain postgresql:// scheme.
    return get_data_access_settings().database.url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def init_checkpointer() -> AsyncPostgresSaver:
    """Opens the connection pool and ensures the checkpoint tables exist -
    call once from the app's lifespan startup, before any graph.ainvoke().
    setup() is idempotent (CREATE TABLE IF NOT EXISTS under the hood), so
    safe to run on every deploy.
    """
    global _pool, _checkpointer
    _pool = AsyncConnectionPool(conninfo=_psycopg_dsn(), open=False, kwargs={"autocommit": True})
    await _pool.open()
    # The saver opens its own dict_row cursors, so a plain pool works at
    # runtime; its type hint only accepts pools declared with dict rows.
    _checkpointer = AsyncPostgresSaver(_pool)  # type: ignore[arg-type]  # pool rows are not dict_row-typed, see above
    await _checkpointer.setup()
    logger.info("checkpointer initialized")
    return _checkpointer


def get_checkpointer() -> AsyncPostgresSaver:
    if _checkpointer is None:
        raise RuntimeError("checkpointer not initialized - call init_checkpointer() from app startup first")
    return _checkpointer


async def close_checkpointer() -> None:
    global _pool, _checkpointer
    if _pool is not None:
        await _pool.close()
    _pool = None
    _checkpointer = None


# ------------------------------------------------------------ interrupted turns

# The process stopped (a crash, a restart) while a tool was running: the
# saved thread ends with the model's tool call and no result. The model
# APIs refuse a tool call without a result, so every later turn of that
# account would fail (confirmed 2026-11-29 against the real model). The
# repair answers each such call with this, once, before the next turn.
INTERRUPTED_RESULT = (
    "Interrupted: Wi restarted while this was running, so it did not finish and its result is unknown. "
    "If the user still needs it, run it again (for a send or a booking, check first whether it went through)."
)
PROCESS_STARTED = datetime.now(UTC)


def unanswered_tool_calls(messages: Sequence[BaseMessage]) -> list[ToolCall]:
    """The tool calls of the thread's last tool-calling AI message that have
    no ToolMessage after them (only the last one can be: a turn always runs
    its tools before the model speaks again)."""
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if isinstance(message, AIMessage) and message.tool_calls:
            answered = {m.tool_call_id for m in messages[index + 1:] if isinstance(m, ToolMessage)}
            return [call for call in message.tool_calls if call.get("id") not in answered]
    return []


def _dead(saved_at: datetime | None, now: datetime, turn_timeout_seconds: float) -> bool:
    """The run that wrote this checkpoint can no longer be in progress: it was
    written before this process started (the process that ran it is gone),
    or longer ago than any turn may run (turns.py stops a turn then).
    Within one process, the per-person turn lock means no other turn of this
    account is running while this one starts."""
    if saved_at is None:
        return True
    return saved_at < PROCESS_STARTED or (now - saved_at).total_seconds() > turn_timeout_seconds


async def repair_interrupted_turn(graph: Any, thread_id: str, *, turn_timeout_seconds: float, now: datetime | None = None) -> int:
    """Answers the tool calls an interrupted run left without a result, so
    the thread is valid again. Returns how many were answered (0 almost
    always: one read of the thread's latest checkpoint)."""
    config = {"configurable": {"thread_id": thread_id}}
    snapshot = await graph.aget_state(config)
    messages = list((snapshot.values or {}).get("messages") or [])
    missing = unanswered_tool_calls(messages)
    saved_at = datetime.fromisoformat(snapshot.created_at) if snapshot.created_at else None
    if not missing or not _dead(saved_at, now or datetime.now(UTC), turn_timeout_seconds):
        return 0
    results = [
        ToolMessage(INTERRUPTED_RESULT, tool_call_id=str(call["id"]), name=str(call.get("name") or ""), status="error")
        for call in missing
    ]
    # Written as the tools step, so the thread reads exactly as if the tools
    # had returned; the next turn's input then starts a new run as usual.
    await graph.aupdate_state(config, {"messages": results}, as_node="tools")
    logger.warning("repaired an interrupted turn", extra={
        "thread_prefix": thread_id[:8], "tool_calls": len(results), "tools": sorted({r.name or "" for r in results}),
    })
    return len(results)
