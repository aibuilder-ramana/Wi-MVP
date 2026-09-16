"""Prevents two syncs for the same (user, connector_type) from running at
once - e.g. a just-triggered connect-time full sync and the 3-hour cron's
incremental sweep both picking up the same brand-new connection. Without
this, both can pass persistence.py's "not yet graphed" check
(graphiti_episode_uuid IS NULL) for the same document before either
finishes, and both call GraphService.add_episode on it - creating two
episodes for identical content in the graph.

Uses a Postgres advisory lock scoped to the connection that acquires it,
not the app process - if a sync crashes mid-run, Postgres releases the
lock the moment that connection drops, so there's no stale-lock
bookkeeping to get wrong (unlike a manual "sync in progress" status column,
which can get stuck forever if a process dies while holding it).
"""
import zlib
from contextlib import asynccontextmanager
from typing import AsyncIterator

from sqlalchemy import text

from wi_data_access.utils.database import db_manager


def _lock_key(user_id, connector_type: str) -> int:
    """pg_advisory_lock takes one bigint key - fold (user_id, connector_type)
    into one via crc32. A false-positive collision (two different
    connections hashing to the same key) would only ever cause an
    unnecessary skip, never incorrect data, so a 32-bit hash is more than
    wide enough here.
    """
    return zlib.crc32(f"{user_id}:{connector_type}".encode())


@asynccontextmanager
async def sync_lock(user_id, connector_type: str) -> AsyncIterator[bool]:
    """Non-blocking: yields True if the lock was acquired (caller should
    proceed with the sync), False if another sync for this exact
    (user, connector_type) is already in flight (caller should skip this
    run rather than wait for or race the other one - the next scheduled
    sweep or trigger will pick up whatever this run would have done).
    """
    key = _lock_key(user_id, connector_type)
    async with db_manager.engine.connect() as conn:
        acquired = bool(
            (await conn.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": key})).scalar()
        )
        try:
            yield acquired
        finally:
            if acquired:
                await conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
