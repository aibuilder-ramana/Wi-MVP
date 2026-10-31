"""The producer/consumer event log between wi_producer and its consumers
(wi_nudges, wi_personfinder, wi_rag, ...). Deliberately not called a
"queue": nothing is ever dequeued or removed, and the same row is read
independently by every consumer - it's an append-only log, each consumer
just tracks its own read position (cursor) through it, closer to a
Kafka-style log than a traditional work queue. See
wi_data_access/models/ingestion_event.py for the three tables this
operates on and why IngestionEvent.id is a plain bigint, not a UUID.

Producer side: emit_event - called once per newly-created-or-changed
IngestionDocument (wi_producer/sync/steps.py's RecordIngestionDocument is
the only caller, in the same transaction as the IngestionDocument write).

Consumer side: run_consumer_loop - a generic poll loop any consumer
package starts as a background task. Each consumer:
  - names itself (consumer_name - the ingestion_event_cursors row's key).
  - declares which SourceType values it cares about (source_types) -
    filtered at the query level, but the cursor still advances past every
    event in between, including ones it doesn't care about, so a
    consumer that only wants CALENDAR_EVENT doesn't stall or rescan
    forever through a long run of GMAIL_MESSAGE events.
  - provides process_fn(event) -> awaitable, called once per matching
    event, in id order.

Failure handling: a process_fn that raises is retried (that event's id
blocks the cursor from advancing past it) up to max_attempts times,
tracked per (consumer_name, event_id) in ingestion_event_failures - past
that, it's dead-lettered: logged at CRITICAL and skipped, so one
permanently-broken event can never block a consumer forever.
"""
import asyncio
import logging
from typing import Awaitable, Callable, Optional, Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from .models import IngestionEvent, IngestionEventCursor, IngestionEventFailure
from .storage import get_cold_storage
from .utils.database import db_manager

logger = logging.getLogger("wi_data_access.event_log")

DEFAULT_BATCH_SIZE = 200
DEFAULT_POLL_INTERVAL_SECONDS = 30.0
DEFAULT_MAX_ATTEMPTS = 5

ProcessFn = Callable[[IngestionEvent], Awaitable[None]]
# What every consumer actually implements: given an event and its content
# (already read from cold storage - no consumer touches content_location
# or get_cold_storage() itself), do whatever that package does with it.
# This is the one piece that's genuinely different per consumer; reading
# the event and the content behind it is identical for all of them, so
# that part lives once, here, in with_content below.
ContentHandler = Callable[[IngestionEvent, str], Awaitable[None]]


def with_content(handler: ContentHandler) -> ProcessFn:
    """Wraps a consumer's handler(event, content) into the process_fn
    shape run_consumer_loop expects - every consumer passes its handler
    through this, so the S3 read (and any future change to how/where
    content is stored) happens in exactly one place, not once per
    consumer package.
    """
    async def process_fn(event: IngestionEvent) -> None:
        content = await get_cold_storage().get_text(event.content_location)
        await handler(event, content)

    return process_fn


async def emit_event(
    session: AsyncSession,
    *,
    user_id: UUID,
    source_type: str,
    source_id: UUID,
    content_location: str,
    content_hash: str,
) -> None:
    """Idempotent: ON CONFLICT DO NOTHING on (source_type, source_id,
    content_hash) - a retry of the same already-committed content never
    produces a second event. Call this in the same session/transaction as
    the write it's describing, not a separate one - either both commit or
    neither does.
    """
    stmt = (
        pg_insert(IngestionEvent)
        .values(
            user_id=user_id,
            source_type=source_type,
            source_id=source_id,
            content_location=content_location,
            content_hash=content_hash,
        )
        .on_conflict_do_nothing(index_elements=["source_type", "source_id", "content_hash"])
    )
    await session.execute(stmt)


async def _get_cursor(session: AsyncSession, consumer_name: str) -> int:
    cursor = await session.get(IngestionEventCursor, consumer_name)
    if cursor is None:
        cursor = IngestionEventCursor(consumer_name=consumer_name, last_processed_event_id=0)
        session.add(cursor)
        await session.flush()
    return cursor.last_processed_event_id


async def _advance_cursor(session: AsyncSession, consumer_name: str, event_id: int) -> None:
    cursor = await session.get(IngestionEventCursor, consumer_name)
    cursor.last_processed_event_id = event_id


async def _record_failure(session: AsyncSession, consumer_name: str, event_id: int, error: str) -> int:
    """Upserts the per-(consumer, event) attempt counter, returns the new count."""
    stmt = (
        pg_insert(IngestionEventFailure)
        .values(consumer_name=consumer_name, event_id=event_id, attempt_count=1, last_error=error[:2000])
        .on_conflict_do_update(
            index_elements=["consumer_name", "event_id"],
            set_={
                "attempt_count": IngestionEventFailure.attempt_count + 1,
                "last_error": error[:2000],
                "last_attempted_at": func.now(),
            },
        )
        .returning(IngestionEventFailure.attempt_count)
    )
    result = await session.execute(stmt)
    return result.scalar_one()


async def _poll_once(
    consumer_name: str,
    source_type_set: set,
    process_fn: ProcessFn,
    batch_size: int,
    max_attempts: int,
) -> None:
    async with db_manager.session() as session:
        cursor = await _get_cursor(session, consumer_name)
        result = await session.execute(
            select(IngestionEvent)
            .where(IngestionEvent.id > cursor)
            .order_by(IngestionEvent.id)
            .limit(batch_size)
        )
        window = result.scalars().all()
        if not window:
            return

        safe_cursor = cursor
        for event in window:
            if event.source_type not in source_type_set:
                safe_cursor = event.id
                continue
            try:
                await process_fn(event)
                safe_cursor = event.id
            except Exception as exc:
                attempts = await _record_failure(session, consumer_name, event.id, repr(exc))
                if attempts >= max_attempts:
                    logger.critical(
                        "consumer=%s dead-lettering event_id=%s after %d attempts: %r",
                        consumer_name, event.id, attempts, exc,
                    )
                    safe_cursor = event.id
                    continue
                logger.warning(
                    "consumer=%s event_id=%s failed (attempt %d/%d), will retry: %r",
                    consumer_name, event.id, attempts, max_attempts, exc,
                )
                break

        await _advance_cursor(session, consumer_name, safe_cursor)


async def run_consumer_loop(
    consumer_name: str,
    source_types: Sequence[str],
    process_fn: ProcessFn,
    *,
    batch_size: int = DEFAULT_BATCH_SIZE,
    poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    stop: Optional[asyncio.Event] = None,
) -> None:
    """Runs forever - start as a background task alongside whatever else
    that service's process is already doing, gated by that consumer's own
    feature flag at the call site (see wi_data_access.config.FeatureFlags).
    Each poll fetches a raw window of up to batch_size events after the
    cursor regardless of source_type (so the cursor can advance through
    types this consumer doesn't care about), processes the matching ones
    in id order, and on the first non-dead-lettered failure stops and
    advances the cursor only up to the last confirmed-safe id - that
    event retries on the next poll.

    Pass the same stop Event the host process already uses for its own
    SIGTERM handling (see wi_nudges/worker.py's main()) so this task exits
    its sleep immediately on shutdown instead of finishing out a full
    poll_interval_seconds first.
    """
    source_type_set = set(source_types)
    while stop is None or not stop.is_set():
        await _poll_once(consumer_name, source_type_set, process_fn, batch_size, max_attempts)
        if stop is None:
            await asyncio.sleep(poll_interval_seconds)
        else:
            try:
                await asyncio.wait_for(stop.wait(), timeout=poll_interval_seconds)
            except asyncio.TimeoutError:
                pass
