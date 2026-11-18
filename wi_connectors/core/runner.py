"""Turns raw connector items into IngestionDocument rows (ids only) +
ingestion events (wi_rag turns those into graph episodes).

The per-item work (clean -> extract topics -> dedup check -> upload to
record the document and emit its event (carrying the content)) is steps.py's
step pipeline - see steps.py for the steps themselves. This file is
SyncRunner: the loop that drives that pipeline over a whole connector's
worth of items under one SyncJob record.

The slow calls (the cleaning/topic LLM calls and the cold-storage upload)
never run while a Postgres transaction sits open - see steps.py's
PersistSourceRow and RecordIngestionDocument for where the short
transactions start and end.
"""
import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Optional

from wi_common.db.models import IngestionItemEvent
from wi_common.db.session import db_manager
from wi_common.pipeline import run_pipeline
from wi_connectors.config import get_settings
from wi_connectors.core import persistence
from wi_connectors.core.connector import BaseConnector

from .context import IngestionContext
from .steps import INGEST_PIPELINE

logger = logging.getLogger("wi_connectors.core.runner")


@dataclass
class _SyncTally:
    """Counts for one sync pass (see SyncRunner.sync_connector)."""
    processed: int = 0
    created: int = 0
    updated: int = 0
    errors: int = 0
    last_error: str | None = None


class SyncRunner:
    """Processes one connector's worth of items under a durable SyncJob record.

    Which processor and persist function apply to a given connector_type
    comes from ConnectorRegistry - populated by each connector module at
    import time (see connectors/gmail.py) - rather than being hardcoded here
    as named constructor args. Adding a new connector type needs no edit to
    this class; a type with no processor registered yet simply isn't
    runnable until one is.
    """

    def __init__(self):
        pass

    async def process_and_ingest(
        self,
        user_id: uuid.UUID,
        connection_id: uuid.UUID,
        connector_type: str,
        raw_item: Any,
    ) -> dict[str, Any]:
        ctx = IngestionContext(
            user_id=user_id,
            connection_id=connection_id,
            connector_type=connector_type,
            raw_item=raw_item,
        )
        await run_pipeline(INGEST_PIPELINE, ctx, is_done=lambda c: c.result is not None)
        if ctx.result is None:
            raise RuntimeError("ingest pipeline ended without a result")
        return ctx.result

    @staticmethod
    def _best_effort_item_title(raw_item: Any) -> str | None:
        """A failed item never reaches steps.py's BuildIngestedResult (the
        exception happens somewhere in the pipeline before ctx.result is
        set), so there's no processed["title"] to fall back on - both
        connectors we have use a plain "id" key on the raw item itself
        (see processors/gmail.py, processors/calendar.py), so this is a
        best-effort label for the dashboard, not a guaranteed one.
        """
        return str(raw_item.get("id")) if isinstance(raw_item, dict) else None

    @staticmethod
    async def _record_item_event(
        sync_job_id: uuid.UUID, user_id: uuid.UUID, connector_type: str,
        item_title: str | None, status: str, item_start: float, error_message: str | None,
    ) -> None:
        duration_ms = int((time.monotonic() - item_start) * 1000)
        try:
            async with db_manager.session() as session:
                session.add(IngestionItemEvent(
                    sync_job_id=sync_job_id,
                    user_id=user_id,
                    connector_type=connector_type,
                    item_title=item_title,
                    status=status,
                    duration_ms=duration_ms,
                    error_message=error_message[:2000] if error_message else None,
                ))
        except Exception:
            logger.exception("Failed to record ingestion item event")

    async def sync_connector(
        self,
        user_id: uuid.UUID,
        connector: BaseConnector,
        connector_type: str,
        sync_type: str,
        items,
    ) -> dict[str, Any]:
        """Stream-process one connector's items under a durable SyncJob record.

        Streaming (not collect-then-process) means whatever was processed
        before a crash is already committed - nothing is held only in memory
        waiting to be persisted. The checkpoint only advances if every item
        in this pass succeeded; a partial failure leaves it where it was, so
        the next run safely retries the same window.

        Up to `item_concurrency` (config.SyncTuningConfig) items are
        in-flight at once - each pays for a cold-storage upload plus
        the cleaning/topic LLM calls, so processing one at a time
        made a large backfill for a single account far slower than it
        needed to be. Only this one coroutine ever calls
        `item_iterator.__anext__()` (concurrent iteration of the same async
        generator from multiple places is unsafe) - it acquires a semaphore
        slot *before* pulling the next item, so at most `item_concurrency`
        items are ever fetched-and-not-yet-processed at once, same
        streaming property as before, just with overlap instead of strict
        sequencing.
        """
        connection_id = connector.config.connection_id
        async with db_manager.session() as session:
            job = await persistence.create_sync_job(
                session, user_id, connection_id, connector_type, sync_type
            )
        tally = _SyncTally()
        cancelled = await self._pull_and_process(items, tally, job.id, user_id, connection_id, connector_type)
        await self._finish(connector, connection_id, connector_type, job.id, tally, cancelled)
        return {
            "processed": tally.processed,
            "created": tally.created,
            "updated": tally.updated,
            "errors": tally.errors,
            "cancelled": cancelled,
            "last_sync": datetime.utcnow().isoformat(),
        }

    async def _process_one(
        self, raw_item: Any, tally: "_SyncTally", job_id: uuid.UUID, user_id: uuid.UUID,
        connection_id: uuid.UUID, connector_type: str,
    ) -> None:
        """One item: skipped, ingested, or counted as an error - and recorded."""
        item_start = time.monotonic()
        # A connector-agnostic "skip" tag (see gmail.py's
        # _classify_with_llm use) - set by a fallible judgment call,
        # so a wrong one must stay visible/correctable rather than
        # silently vanishing: recorded as SKIPPED, not just discarded,
        # and never reaches the LLM extraction below.
        skip_reason = raw_item.get("skip_reason") if isinstance(raw_item, dict) else None
        if skip_reason:
            await self._record_item_event(
                job_id, user_id, connector_type, self._best_effort_item_title(raw_item),
                "SKIPPED", item_start, f"skipped: {skip_reason}",
            )
            return
        try:
            result = await self.process_and_ingest(
                user_id, connection_id, connector_type, raw_item
            )
            if result.get("is_new"):
                tally.created += 1
            elif result.get("status") == "ingested":
                tally.updated += 1
            await self._record_item_event(
                job_id, user_id, connector_type, result.get("title"),
                "SUCCESS", item_start, None,
            )
        except Exception as e:
            tally.errors += 1
            tally.last_error = str(e)
            logger.exception("Error processing %s item", connector_type)
            await self._record_item_event(
                job_id, user_id, connector_type, self._best_effort_item_title(raw_item),
                "FAILED", item_start, tally.last_error,
            )

    async def _pull_and_process(
        self, items, tally: "_SyncTally", job_id: uuid.UUID, user_id: uuid.UUID,
        connection_id: uuid.UUID, connector_type: str,
    ) -> bool:
        """Pulls items one at a time and processes up to item_concurrency at
        once (see sync_connector's docstring). Returns True if cancelled."""
        # Safe to mutate the tally's plain ints from concurrently-running
        # coroutines without a lock: asyncio is single-threaded and
        # cooperative, and no update has an `await` between reading and
        # writing, so each completes atomically on this event loop.
        semaphore = asyncio.Semaphore(get_settings().sync.item_concurrency)
        in_flight: set[asyncio.Task] = set()
        item_iterator = items.__aiter__()
        cancelled = False

        while True:
            async with db_manager.session() as session:
                cancelled = await persistence.is_cancel_requested(session, job_id)
            if cancelled:
                break

            await semaphore.acquire()
            try:
                raw_item = await item_iterator.__anext__()
            except StopAsyncIteration:
                semaphore.release()
                break
            except Exception as e:
                # Failed to even fetch the next item (rate limit exhausted,
                # revoked token, ...) - not a per-item processing failure,
                # but it still needs to end the sync cleanly: count it and
                # stop pulling more items (a generator that raised mid-
                # iteration isn't guaranteed usable afterwards), then fall
                # through to the same failed-job accounting below instead
                # of leaving this SyncJob stuck in RUNNING forever.
                semaphore.release()
                tally.errors += 1
                tally.last_error = str(e)
                logger.exception("Error fetching next %s item", connector_type)
                break

            tally.processed += 1  # counts every item examined, success or not

            async def _run(item=raw_item) -> None:
                try:
                    await self._process_one(item, tally, job_id, user_id, connection_id, connector_type)
                finally:
                    semaphore.release()

            task = asyncio.create_task(_run())
            in_flight.add(task)
            task.add_done_callback(in_flight.discard)

        if in_flight:
            await asyncio.gather(*in_flight)
        return cancelled

    async def _finish(
        self, connector: BaseConnector, connection_id: uuid.UUID, connector_type: str,
        job_id: uuid.UUID, tally: "_SyncTally", cancelled: bool,
    ) -> None:
        """Advances the checkpoint only on a clean pass, then closes the job."""
        if cancelled:
            # Same as a failure re: not advancing the cursor - the next run
            # safely re-covers this window - but not an actual error, so
            # skip mark_sync_attempt_failed's error-tracking entirely.
            status = "CANCELLED"
        elif tally.errors == 0:
            new_sync_state = await connector.get_sync_state()
            await persistence.save_sync_state(connection_id, connector_type, new_sync_state)
            status = "COMPLETED"
        else:
            await persistence.mark_sync_attempt_failed(
                connection_id, connector_type, tally.last_error or "unknown error"
            )
            status = "FAILED"

        async with db_manager.session() as session:
            await persistence.finish_sync_job(
                session, job_id, status, tally.processed, tally.created, tally.updated,
                error_message=tally.last_error,
            )
