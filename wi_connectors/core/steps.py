"""Every step of the per-item ingest pipeline. It ends at "an
IngestionDocument (ids only) is recorded and an ingestion event carrying
the content is emitted" - no content is stored anywhere along the way -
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

from wi_common.db.session import db_manager
from wi_common.pipeline import Step
from wi_connectors.core import persistence
from wi_connectors.core.connector import ConnectorRegistry
from wi_connectors.core.kafka import emit_ingestion_event

from .context import IngestionContext

logger = logging.getLogger("wi_connectors.core.steps")

# The only metadata kept on the IngestionDocument row: opaque ids (Gmail
# message/thread, Calendar event) and the receive time. Everything else (sender, recipients, subject, labels, ...)
# is content and travels only inside the ingestion event.
STORED_METADATA_KEYS = ("connector_type", "connection_id", "message_id", "thread_id", "internal_date", "event_id")

# Kafka's default message limit is 1 MB; cleaned email text is almost
# always a few KB. Anything larger is cut so one huge email can never
# block the outbox relay.
MAX_EVENT_CONTENT_BYTES = 512 * 1024


def stored_metadata(metadata: dict) -> dict:
    return {key: value for key, value in metadata.items() if key in STORED_METADATA_KEYS}


def event_content(content: str) -> str:
    encoded = content.encode("utf-8")
    if len(encoded) <= MAX_EVENT_CONTENT_BYTES:
        return content
    return encoded[:MAX_EVENT_CONTENT_BYTES].decode("utf-8", errors="ignore")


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
            if existing is not None and existing.content_hash == ctx.content_hash:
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


class RecordIngestionDocument(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        # The full metadata (title included) goes to consumers inside the
        # event; the row keeps only ids - see STORED_METADATA_KEYS.
        processed = ctx.processed or {}
        if ctx.source_row_id is None or ctx.doc_id is None:
            raise RuntimeError("PersistSourceRow must run before RecordIngestionDocument")
        metadata = {
            **(processed.get("metadata") or {}),
            "title": processed.get("title"),
            "connection_id": str(ctx.connection_id),
        }
        async with db_manager.session() as session:
            document = await persistence.upsert_ingestion_document(
                session, ctx.user_id, ctx.connector_type, ctx.source_row_id, ctx.doc_id,
                ctx.content_hash, stored_metadata(metadata),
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
                content_hash=document.content_hash,
                content=event_content(ctx.content),
                metadata=metadata,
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
    RecordIngestionDocument(),
    BuildIngestedResult(),  # always last - guarantees ctx.result is never None
]

__all__ = [
    "INGEST_PIPELINE",
    "BuildIngestedResult",
    "PersistSourceRow",
    "ProcessRawItem",
    "RecordIngestionDocument",
]
