"""One turn at a time per person across processes: a Postgres advisory lock
held for the turn, on top of turns.py's in-process lock.

One process serves the webhook, but during a deploy the old one drains
for up to ~200 s while the new one already takes messages (Railway), and
a redelivered webhook can land on either - so two turns for the same person
could run side by side: two routers reading the same waiting items, two
"yes" handlers racing (waiting/store.claim stops a double send; this stops
the rest - interleaved replies, a draft answered while it is being made).

The lock is per phone number, session-level (pg_try_advisory_lock on a
connection held for the turn), released when the turn ends or the
connection drops (a crashed process frees it). It never blocks a reply for
good: after `wait_seconds` without it - or with no database - the turn runs
anyway and it is logged and counted.
"""
import asyncio
import contextlib
import hashlib
import logging
import time
from collections.abc import AsyncIterator

from sqlalchemy import text

from wi_common.db.session import db_manager
from wi_super_root import telemetry

logger = logging.getLogger("wi_super_root.whatsapp.turn_lock")

POLL_SECONDS = 0.25


def lock_key(from_number: str) -> int:
    """A stable signed 64-bit key for the number (Python's hash() changes per process)."""
    digest = hashlib.sha256(f"wi-turn:{from_number}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


@contextlib.asynccontextmanager
async def across_processes(from_number: str, wait_seconds: float) -> AsyncIterator[bool]:
    """Yields True with the lock held, False if the turn runs without it."""
    key = lock_key(from_number)
    try:
        conn = await db_manager.engine.connect()
    except Exception:
        logger.warning("no database for the turn lock; running the turn without it", exc_info=True)
        telemetry.turn_lock.add(1, {"outcome": "no_database"})
        yield False
        return
    held = False
    try:
        deadline = time.monotonic() + wait_seconds
        while True:
            held = bool((await conn.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": key})).scalar())
            if held or time.monotonic() >= deadline:
                break
            await asyncio.sleep(POLL_SECONDS)
        if not held:
            logger.warning("another process kept this person's turn lock; running the turn anyway",
                           extra={"waited_seconds": wait_seconds})
        telemetry.turn_lock.add(1, {"outcome": "held" if held else "timed_out"})
        yield held
    finally:
        try:
            if held:
                await conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
        except Exception:
            logger.warning("could not release the turn lock (freed when the connection closes)", exc_info=True)
        finally:
            await conn.close()
