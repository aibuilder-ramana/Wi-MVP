"""Postgres-backed conversation memory for the agent graph.

Without this, every WhatsApp message was handled as a brand-new,
isolated graph.ainvoke() call with no messages from earlier in the
conversation (confirmed live 2026-10-23: a user confirming a drafted
email with a bare "YES" did nothing, since the model had no record of
having drafted anything - draft_send_email/confirm_send_email's own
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

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg_pool import AsyncConnectionPool

from wi_common.config import get_settings as get_data_access_settings

logger = logging.getLogger("wi_super_root.agent.checkpointer")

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
