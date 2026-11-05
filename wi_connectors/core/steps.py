"""Every step of the per-item ingest pipeline. It ends at "content is in
S3, an IngestionDocument is recorded, an ingestion event is emitted" -
writing to Graphiti is wi_rag's job (wi_consumers/wi_rag/ingestion_consumer.py), done
off that event like wi_nudges and wi_personfinder.

 (see wi_common.pipeline
for the Step interface each implements), combined into one file - there's
no benefit to one file per step when each step is this small; splitting
them only added files to navigate. INGEST_PIPELINE at the bottom is the
order they run in - reorder, add, or remove a step by editing that list;
nothing else needs to change.
"""
import hashlib
import logging
import uuid

from wi_common.pipeline import Step
from wi_common.storage import get_cold_storage
from wi_common.db.session import db_manager

from wi_connectors.core import persistence
from wi_connectors.core.connector import ConnectorRegistry
from wi_connectors.core.kafka import emit_ingestion_event
from .context import IngestionContext

logger = logging.getLogger("wi_connectors.core.steps")


def hash_content(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


class ProcessRawItem(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        processor = ConnectorRegistry.get_processor(ctx.connector_type)
        if processor is None:
            raise NotImplementedError(f"{ctx.connector_type} processing is not implemented yet")
        ctx.processed = await processor.process(ctx.raw_item)
        ctx.content = ctx.processed.get("content", "")
        ctx.content_hash = hash_content(ctx.content)


class PersistSourceRow(Step[IngestionContext]):
    """Decides whether this exact content was already recorded. If it
    was, its ingestion event was emitted in the same transaction, so
    every consumer (including wi_rag's graph write) already has it -
    nothing more to do here. No source-row write any more
    (gmail_messages/gmail_threads were dropped 2026-10-31 - see persistence.py's module
    docstring) - persist_fn now just derives this item's identity
    (source_id, reference_time) with no DB round trip, and this step's
    only real job is deciding whether this exact content has already
    been fully graphed. Setting ctx.result here is what lets
    already-graphed content skip every step after this one.
    """

    async def run(self, ctx: IngestionContext) -> None:
        persist_fn = ConnectorRegistry.get_persist_fn(ctx.connector_type)
        if persist_fn is None:
            raise NotImplementedError(f"{ctx.connector_type} processing is not implemented yet")

        source_id, reference_time = await persist_fn(ctx.connection_id, ctx.raw_item)
        ctx.source_row_id = source_id
        ctx.reference_time = reference_time

        async with db_manager.session() as session:
            existing = await persistence.get_ingestion_document(
                session, ctx.connector_type, ctx.source_row_id
            )
            ctx.is_new = existing is None
            already_recorded = (
                existing is not None and existing.content_hash == ctx.content_hash
            )
            if already_recorded:
                ctx.result = {
                    "status": "unchanged",
                    "is_new": ctx.is_new,
                    "document_id": str(existing.id),
                    # Same title/source_id fields BuildIngestedResult sets
                    # for the normal path - see its comment for why.
                    # Without these here too, every already-graphed item
                    # (the common case on a repeat sync) showed up in the
                    # dashboard's item-level view with no title at all.
                    "title": (ctx.processed or {}).get("title"),
                    "source_id": (ctx.processed or {}).get("source_id"),
                }
                return
            ctx.doc_id = existing.id if existing is not None else uuid.uuid4()


class UploadToColdStorage(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        ctx.content_location = await get_cold_storage().put_ingestion_document_content(
            ctx.doc_id, ctx.content
        )
        # Best-effort, additive durability layer - a connector's raw
        # payload (e.g. Gmail's full API message response) wasn't kept
        # anywhere before this, so no assertion could point back to an
        # exact original message, only the derived/cleaned text. Never
        # lets a raw-storage failure (or a connector that provides no raw
        # payload at all) affect ingestion itself - content_location above
        # is what actually feeds the graph and is already durable by the
        # time this runs.
        raw_payload = ctx.raw_item.get("raw_payload") if isinstance(ctx.raw_item, dict) else None
        if raw_payload is not None:
            try:
                raw_location = await get_cold_storage().put_raw_message(ctx.doc_id, raw_payload)
                if ctx.processed is not None:
                    ctx.processed.setdefault("metadata", {})["raw_content_location"] = raw_location
            except Exception:
                logger.exception("failed to upload raw message to cold storage, continuing without it")


class RecordIngestionDocument(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        # title and connection_id go into doc_metadata so consumers (wi_rag:
        # episode name, topic_links rows) can work from the document alone.
        metadata = {
            **(ctx.processed.get("metadata") or {}),
            "title": ctx.processed.get("title"),
            "connection_id": str(ctx.connection_id),
        }
        async with db_manager.session() as session:
            document = await persistence.upsert_ingestion_document(
                session, ctx.user_id, ctx.connector_type, ctx.source_row_id, ctx.doc_id,
                ctx.content_hash, ctx.content_location, metadata,
            )
            ctx.document_id = document.id
            # This step only runs for genuinely new-or-changed content -
            # PersistSourceRow above already short-circuits the
            # already-graphed/unchanged case before reaching here - so
            # every document written here is exactly one real event for
            # every consumer (wi_nudges, wi_personfinder, wi_rag, ...) to
            # pick up independently. Same transaction as the document
            # write: either both commit or neither does.
            await emit_ingestion_event(
                session,
                user_id=ctx.user_id,
                source_type=document.source_type,
                source_id=document.source_id,
                content_location=document.content_location,
                content_hash=document.content_hash,
            )
            await persistence.update_earliest_reference_time(
                session, ctx.connection_id, ctx.connector_type, ctx.reference_time,
            )


class BuildIngestedResult(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        ctx.result = {
            "status": "ingested",
            "is_new": ctx.is_new,
            "document_id": str(ctx.document_id),
            # title/source_id: set by the processor (processors/gmail.py) -
            # carried into the result so sync/runner.py's per-item
            # IngestionItemEvent logging has something readable to show.
            "title": (ctx.processed or {}).get("title"),
            "source_id": (ctx.processed or {}).get("source_id"),
        }


INGEST_PIPELINE: list[Step[IngestionContext]] = [
    ProcessRawItem(),
    PersistSourceRow(),
    UploadToColdStorage(),
    RecordIngestionDocument(),
    BuildIngestedResult(),  # always last - guarantees ctx.result is never None
]

__all__ = [
    "INGEST_PIPELINE",
    "BuildIngestedResult",
    "PersistSourceRow",
    "ProcessRawItem",
    "RecordIngestionDocument",
    "UploadToColdStorage",
]
