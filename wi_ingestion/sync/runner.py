"""Turns raw connector items into durable Postgres rows + graph episodes.

The per-item work (normalize -> persist source row -> upload to cold
storage -> send to the graph -> record the episode) is steps.py's step
pipeline - see steps.py for the steps themselves and its own docstring
for how to change, add, or remove one. This file is SyncRunner: the loop
that drives that pipeline over a whole connector's worth of items under
one SyncJob record.

Deliberately not one long-held transaction across a whole item: the two
slow calls in the per-item pipeline (a cold-storage upload, and Graphiti's
LLM extraction/embedding - observed taking 5-35+ seconds per item, much
longer under a local/relayed model) never run while a Postgres transaction
sits open, since that holds a pool connection (and whatever row locks the
source-row write took) idle for the entire call. See steps.py's
PersistSourceRow, RecordIngestionDocument, and MarkGraphSynced steps for
exactly where each of the three short transactions starts and ends, and
how a crash between them is safely resumable without re-fetching or
re-uploading already-durable work.
"""
import asyncio
from datetime import datetime
import logging
import time
from typing import Any, Dict, Optional
import uuid

from wi_data_access.graphiti import GraphService
from wi_data_access.models import IngestionItemEvent
from wi_data_access.pipeline import run_pipeline
from wi_data_access.utils.database import db_manager

from .. import persistence
from ..config import get_settings
from ..connectors.base import BaseConnector
from .context import IngestionContext
from .steps import INGEST_PIPELINE

logger = logging.getLogger("wi_ingestion.sync.runner")


class SyncRunner:
    """Processes one connector's worth of items under a durable SyncJob record.

    Which processor and persist function apply to a given connector_type
    comes from ConnectorRegistry - populated by each connector module at
    import time (see connectors/gmail.py) - rather than being hardcoded here
    as named constructor args. Adding a new connector type needs no edit to
    this class; a type with no processor registered yet simply isn't
    runnable until one is.
    """

    def __init__(self, graph_service: GraphService):
        self.graph_service = graph_service

    async def process_and_ingest(
        self,
        user_id: uuid.UUID,
        connection_id: uuid.UUID,
        connector_type: str,
        raw_item: Any,
    ) -> Dict[str, Any]:
        ctx = IngestionContext(
            graph_service=self.graph_service,
            user_id=user_id,
            connection_id=connection_id,
            connector_type=connector_type,
            raw_item=raw_item,
        )
        await run_pipeline(INGEST_PIPELINE, ctx, is_done=lambda c: c.result is not None)
        return ctx.result

    @staticmethod
    def _best_effort_item_title(raw_item: Any) -> Optional[str]:
        """A failed item never reaches steps.py's BuildIngestedResult (the
        exception happens somewhere in the pipeline before ctx.result is
        set), so there's no processed["title"] to fall back on - both
        connectors we have use a plain "id" key on the raw item itself
        (see processors/gmail.py, processors/calendar.py), so this is a
        best-effort label for the dashboard, not a guaranteed one.
        """
        try:
            return str(raw_item.get("id")) if isinstance(raw_item, dict) else None
        except Exception:
            return None

    @staticmethod
    async def _record_item_event(
        sync_job_id: uuid.UUID, user_id: uuid.UUID, connector_type: str,
        item_title: Optional[str], status: str, item_start: float, error_message: Optional[str],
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
    ) -> Dict[str, Any]:
        """Stream-process one connector's items under a durable SyncJob record.

        Streaming (not collect-then-process) means whatever was processed
        before a crash is already committed - nothing is held only in memory
        waiting to be persisted. The checkpoint only advances if every item
        in this pass succeeded; a partial failure leaves it where it was, so
        the next run safely retries the same window.

        Up to `item_concurrency` (config.SyncTuningConfig) items are
        in-flight at once - each pays for a cold-storage upload plus
        Graphiti's ~5-10 sequential LLM calls, so processing one at a time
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
        job_id = job.id

        processed_count = 0
        created_count = 0
        updated_count = 0
        errors = 0
        last_error: Optional[str] = None

        # Safe to mutate these plain ints from multiple concurrently-running
        # coroutines below without a lock: asyncio is single-threaded and
        # cooperative, and none of these updates has an `await` between
        # reading and writing, so each one completes atomically with
        # respect to every other coroutine on this event loop.
        async def process_one(raw_item: Any) -> None:
            nonlocal created_count, updated_count, errors, last_error
            item_start = time.monotonic()
            # A connector-agnostic "skip" tag (see gmail.py's
            # _classify_with_llm use) - set by a fallible judgment call,
            # so a wrong one must stay visible/correctable rather than
            # silently vanishing: recorded as SKIPPED, not just discarded,
            # and never reaches the S3 upload or LLM extraction below.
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
                    created_count += 1
                elif result.get("status") == "ingested":
                    updated_count += 1
                await self._record_item_event(
                    job_id, user_id, connector_type, result.get("title"),
                    "SUCCESS", item_start, None,
                )
            except Exception as e:
                errors += 1
                last_error = str(e)
                logger.exception("Error processing %s item", connector_type)
                await self._record_item_event(
                    job_id, user_id, connector_type, self._best_effort_item_title(raw_item),
                    "FAILED", item_start, last_error,
                )

        item_concurrency = get_settings().sync.item_concurrency
        semaphore = asyncio.Semaphore(item_concurrency)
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
                errors += 1
                last_error = str(e)
                logger.exception("Error fetching next %s item", connector_type)
                break

            processed_count += 1  # counts every item examined, success or not

            async def _run(item=raw_item) -> None:
                try:
                    await process_one(item)
                finally:
                    semaphore.release()

            task = asyncio.create_task(_run())
            in_flight.add(task)
            task.add_done_callback(in_flight.discard)

        if in_flight:
            await asyncio.gather(*in_flight)

        if cancelled:
            # Same as a failure re: not advancing the cursor - the next run
            # safely re-covers this window - but not an actual error, so
            # skip mark_sync_attempt_failed's error-tracking entirely.
            status = "CANCELLED"
        elif errors == 0:
            new_sync_state = await connector.get_sync_state()
            await persistence.save_sync_state(connection_id, connector_type, new_sync_state)
            status = "COMPLETED"
        else:
            await persistence.mark_sync_attempt_failed(
                connection_id, connector_type, last_error or "unknown error"
            )
            status = "FAILED"

        async with db_manager.session() as session:
            await persistence.finish_sync_job(
                session, job_id, status, processed_count, created_count, updated_count,
                error_message=last_error,
            )

        return {
            "processed": processed_count,
            "created": created_count,
            "updated": updated_count,
            "errors": errors,
            "cancelled": cancelled,
            "last_sync": datetime.utcnow().isoformat(),
        }
