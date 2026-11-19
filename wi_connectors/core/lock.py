"""Prevents two syncs for the same (user, connector_type) from running at
once - e.g. two push notifications for the same mailbox arriving
together. Without this, both can pass the "not yet recorded" check for
the same email before either finishes, doing the work (LLM cleaning,
cleaning LLM call, ingestion event) twice.

Uses a Postgres advisory lock scoped to the connection that acquires it,
not the app process - if a sync crashes mid-run, Postgres releases the
lock the moment that connection drops, so there's no stale-lock
bookkeeping to get wrong (unlike a manual "sync in progress" status column,
which can get stuck forever if a process dies while holding it).
"""
import uuid
import zlib
from contextlib import asynccontextmanager
from typing import AsyncIterator

from sqlalchemy import text

from wi_common.db.session import db_manager


def _lock_key(user_id: uuid.UUID, connector_type: str) -> int:
    """pg_advisory_lock takes one bigint key - fold (user_id, connector_type)
    into one via crc32. A false-positive collision (two different
    connections hashing to the same key) would only ever cause an
    unnecessary skip, never incorrect data, so a 32-bit hash is more than
    wide enough here.
    """
    return zlib.crc32(f"{user_id}:{connector_type}".encode())


@asynccontextmanager
async def sync_lock(user_id: uuid.UUID, connector_type: str) -> AsyncIterator[bool]:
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
