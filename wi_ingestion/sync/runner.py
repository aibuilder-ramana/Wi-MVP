"""Turns raw connector items into durable Postgres rows + graph episodes.

The per-item work (normalize -> persist source row -> upload to cold
storage -> send to the graph -> record the episode) is ingest/'s step
pipeline - see ingest/__init__.py and ingest/steps/ for the steps
themselves, and ingest/steps/__init__.py's docstring for how to change,
add, or remove one. This file is SyncRunner: the loop that drives that
pipeline over a whole connector's worth of items under one SyncJob record.

Deliberately not one long-held transaction across a whole item: the two
slow calls in the per-item pipeline (a cold-storage upload, and Graphiti's
LLM extraction/embedding - observed taking 5-35+ seconds per item, much
longer under a local/relayed model) never run while a Postgres transaction
sits open, since that holds a pool connection (and whatever row locks the
source-row write took) idle for the entire call. See ingest/steps/
persist_source_row.py, record_ingestion_document.py, and
mark_graph_synced.py for exactly where each of the three short
transactions starts and ends, and how a crash between them is safely
resumable without re-fetching or re-uploading already-durable work.
"""
from datetime import datetime
from typing import Any, Dict, Optional
import uuid

from wi_data_access.graphiti import GraphService
from wi_data_access.utils.database import db_manager

from .. import persistence
from ..connectors.base import BaseConnector
from . import state as sync_state
from .ingest import IngestionContext, run_ingest_pipeline


class SyncRunner:
    """Processes one connector's worth of items under a durable SyncJob record.

    Which processor and persist function apply to a given connector_type
    comes from ConnectorRegistry - populated by each connector module at
    import time (see connectors/gmail.py) - rather than being hardcoded here
    as named constructor args. Adding a new connector type needs no edit to
    this class; a type with no processor registered yet (e.g. drive, today)
    simply isn't runnable until one is.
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
        await run_ingest_pipeline(ctx)
        return ctx.result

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

        item_iterator = items.__aiter__()
        while True:
            try:
                raw_item = await item_iterator.__anext__()
            except StopAsyncIteration:
                break
            except Exception as e:
                # Failed to even fetch the next item (rate limit exhausted,
                # revoked token, ...) - not a per-item processing failure,
                # but it still needs to end the sync cleanly: count it and
                # stop pulling more items (a generator that raised mid-
                # iteration isn't guaranteed usable afterwards), then fall
                # through to the same failed-job accounting below instead
                # of leaving this SyncJob stuck in RUNNING forever.
                errors += 1
                last_error = str(e)
                print(f"Error fetching next {connector_type} item: {e}")
                break

            processed_count += 1  # counts every item examined, success or not
            try:
                result = await self.process_and_ingest(
                    user_id, connection_id, connector_type, raw_item
                )
                if result.get("is_new"):
                    created_count += 1
                elif result.get("status") == "ingested":
                    updated_count += 1
            except Exception as e:
                errors += 1
                last_error = str(e)
                print(f"Error processing {connector_type} item: {e}")

        if errors == 0:
            new_sync_state = await connector.get_sync_state()
            await sync_state.save_sync_state(connection_id, connector_type, new_sync_state)
            status = "COMPLETED"
        else:
            await sync_state.mark_sync_attempt_failed(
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
            "last_sync": datetime.utcnow().isoformat(),
        }
