"""Sync a user's new emails / calendar events. Called by the push consumers
(wi_google/push_consumer.py, calendar_push_consumer.py) once per
notification from Google.

    sync_user(user_id, ["gmail"])
      1. connect          connections.connect: fresh token -> GmailConnector
      2. lock             one sync per (user, source) at a time (core/lock.py)
      3. open a SyncJob   a durable record of this run (admin dashboard,
                          account deletion's cancel)
      4. for each new item from the connector (several at once):
             skip it if the connector marked it as noise, else ingest_item()
             (core/ingest.py), and log one IngestionItemEvent
      5. finish           no errors -> save the new checkpoint (historyId /
                          syncToken); any error -> keep the old one so the
                          next sync retries the same items
"""
import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, AsyncIterator

from wi_common.db.models import IngestionItemEvent
from wi_common.db.session import db_manager
from wi_common.telemetry import get_meter, get_tracer
from wi_connectors.config import get_settings
from wi_connectors.core import persistence
from wi_connectors.core.connections import connect
from wi_connectors.core.connector import BaseConnector
from wi_connectors.core.ingest import ingest_item
from wi_connectors.core.lock import sync_lock

logger = logging.getLogger("wi_connectors.core.sync")

_tracer = get_tracer("wi.sync")
_meter = get_meter("wi.sync")
# Labels are bounded: source is a registered source name, status one of a
# few fixed values. Never a user id.
_items = _meter.create_counter("wi.sync.items", unit="{item}", description="Synced items, by source and status")
_item_duration = _meter.create_histogram(
    "wi.sync.item.duration", unit="s", description="Time to clean, store and publish one item",
)
_runs = _meter.create_counter("wi.sync.runs", unit="{run}", description="Sync runs, by source and final status")


async def sync_user(user_id: uuid.UUID, source_names: list[str]) -> dict[str, dict[str, Any]]:
    """One incremental sync per source, run side by side. Returns each
    source's outcome, including its connection_id (the push consumers use
    it to renew the watch)."""
    connectors = await connect(user_id, source_names)
    outcomes = await asyncio.gather(*(
        _sync_locked(user_id, name, connector) for name, connector in connectors.items()
    ))
    return dict(zip(connectors, outcomes, strict=True))


async def _sync_locked(user_id: uuid.UUID, name: str, connector: BaseConnector) -> dict[str, Any]:
    outcome: dict[str, Any]
    async with sync_lock(user_id, name) as acquired:
        if not acquired:
            outcome = {"processed": 0, "errors": 0, "skipped": "another sync for this connection is already in progress"}
        else:
            try:
                outcome = await sync_connector(user_id, connector, name, connector.fetch_new_items_since_checkpoint())
            except Exception as e:
                logger.exception("sync crashed", extra={"user_id": str(user_id), "connector_type": name})
                outcome = {"processed": 0, "errors": 1, "error": str(e)}
    return {**outcome, "connection_id": connector.config.connection_id}


@dataclass(frozen=True)
class _Job:
    """The sync run every per-item step records against."""
    job_id: uuid.UUID
    user_id: uuid.UUID
    connection_id: uuid.UUID
    name: str


@dataclass
class _Tally:
    processed: int = 0
    created: int = 0
    updated: int = 0
    errors: int = 0
    last_error: str | None = None


async def sync_connector(
    user_id: uuid.UUID, connector: BaseConnector, name: str, items: AsyncIterator[Any], sync_type: str = "INCREMENTAL",
) -> dict[str, Any]:
    """Steps 3-5 for one connector: SyncJob, process every item, finish.

    Items are processed as they stream in (not collected first), so whatever
    finished before a crash is already saved. Up to `item_concurrency` run at
    once; the checkpoint only moves if every item succeeded.
    """
    connection_id = connector.config.connection_id
    async with db_manager.session() as session:
        job = await persistence.create_sync_job(session, user_id, connection_id, name, sync_type)

    tally = _Tally()
    run = _Job(job.id, user_id, connection_id, name)
    with _tracer.start_as_current_span(f"sync {name}") as span:
        span.set_attribute("wi.source", name)
        span.set_attribute("wi.sync.type", sync_type)
        span.set_attribute("wi.user_id", str(user_id))
        cancelled = await _process_all(items, tally, run)
        await _finish(connector, run, tally, cancelled)
        span.set_attribute("wi.sync.processed", tally.processed)
        span.set_attribute("wi.sync.errors", tally.errors)
    return {
        "processed": tally.processed,
        "created": tally.created,
        "updated": tally.updated,
        "errors": tally.errors,
        "cancelled": cancelled,
        "last_sync": datetime.now(UTC).isoformat(),
    }


async def _process_all(items: AsyncIterator[Any], tally: _Tally, run: _Job) -> bool:
    """Pulls items one by one, processing up to item_concurrency at once.
    Stops early if the job is cancelled (returns True) or fetching fails."""
    # Only this loop calls __anext__ (an async generator must not be iterated
    # from two places), and it takes a semaphore slot BEFORE pulling the next
    # item, so at most item_concurrency items are fetched-but-unfinished.
    # The tally's ints are safe to update from the tasks: asyncio is
    # single-threaded and no update awaits between read and write.
    job_id, name = run.job_id, run.name
    semaphore = asyncio.Semaphore(get_settings().sync.item_concurrency)
    in_flight: set[asyncio.Task[None]] = set()
    iterator = items.__aiter__()
    cancelled = False

    while True:
        async with db_manager.session() as session:
            cancelled = await persistence.is_cancel_requested(session, job_id)
        if cancelled:
            break

        await semaphore.acquire()
        try:
            raw_item = await iterator.__anext__()
        except StopAsyncIteration:
            semaphore.release()
            break
        except Exception as e:
            # Couldn't fetch the next item (rate limit, revoked token, ...):
            # count it and stop - the job then ends as FAILED, not stuck RUNNING.
            semaphore.release()
            tally.errors += 1
            tally.last_error = str(e)
            logger.exception("Error fetching next %s item", name)
            break

        tally.processed += 1  # every item examined, success or not

        async def _run(item: Any = raw_item) -> None:
            try:
                await _process_one(item, tally, run)
            finally:
                semaphore.release()

        task = asyncio.create_task(_run())
        in_flight.add(task)
        task.add_done_callback(in_flight.discard)

    if in_flight:
        await asyncio.gather(*in_flight)
    return cancelled


async def _process_one(raw_item: Any, tally: _Tally, run: _Job) -> None:
    """One item: skipped, ingested, or failed - and logged either way."""
    job_id, user_id, connection_id, name = run.job_id, run.user_id, run.connection_id, run.name
    started = time.monotonic()
    fallback_title = str(raw_item.get("id")) if isinstance(raw_item, dict) else None

    # The connector's noise filter (an LLM call) tags newsletters etc. A
    # wrong call must stay visible, so it is logged as SKIPPED, not dropped.
    skip_reason = raw_item.get("skip_reason") if isinstance(raw_item, dict) else None
    if skip_reason:
        await _log_item(job_id, user_id, name, fallback_title, "SKIPPED", started, f"skipped: {skip_reason}")
        return

    try:
        result = await ingest_item(user_id, connection_id, name, raw_item)
    except Exception as e:
        tally.errors += 1
        tally.last_error = str(e)
        logger.exception("Error processing %s item", name)
        await _log_item(job_id, user_id, name, fallback_title, "FAILED", started, tally.last_error)
        return

    if result.get("is_new"):
        tally.created += 1
    elif result.get("status") == "ingested":
        tally.updated += 1
    await _log_item(job_id, user_id, name, result.get("title"), "SUCCESS", started, None)


async def _finish(connector: BaseConnector, run: _Job, tally: _Tally, cancelled: bool) -> None:
    """Move the checkpoint only after a clean pass, then close the SyncJob."""
    connection_id, name, job_id = run.connection_id, run.name, run.job_id
    if cancelled:
        status = "CANCELLED"  # checkpoint stays put; not an error
    elif tally.errors == 0:
        await persistence.save_sync_state(connection_id, name, await connector.get_sync_state())
        status = "COMPLETED"
    else:
        await persistence.mark_sync_attempt_failed(connection_id, name, tally.last_error or "unknown error")
        status = "FAILED"

    _runs.add(1, {"source": name, "status": status})
    async with db_manager.session() as session:
        await persistence.finish_sync_job(
            session, job_id, status, tally.processed, tally.created, tally.updated,
            error_message=tally.last_error,
        )


async def _log_item(  # noqa: PLR0913 - one IngestionItemEvent row's fields; tests stub this exact signature
    job_id: uuid.UUID, user_id: uuid.UUID, name: str, title: str | None,
    status: str, started: float, error: str | None,
) -> None:
    """One IngestionItemEvent row per item, plus the wi.sync.item* metrics."""
    labels = {"source": name, "status": status}
    _items.add(1, labels)
    _item_duration.record(time.monotonic() - started, labels)
    try:
        async with db_manager.session() as session:
            session.add(IngestionItemEvent(
                sync_job_id=job_id,
                user_id=user_id,
                connector_type=name,
                item_title=title,
                status=status,
                duration_ms=int((time.monotonic() - started) * 1000),
                error_message=error[:2000] if error else None,
            ))
    except Exception:
        logger.exception("Failed to record ingestion item event")
