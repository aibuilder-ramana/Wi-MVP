"""Ingest ONE item (an email or a calendar event).

    1. clean      the source's processor turns the raw item into text + metadata
    2. identify   a stable document id (same email -> same id, every time)
    3. skip       already recorded with the same content -> nothing to do
    4. record     in ONE transaction: the IngestionDocument row (ids only) and
                  the ingestion event that carries the text to Kafka

No email text is stored: the row keeps only ids (STORED_METADATA_KEYS), and
the outbox relay (core/kafka.py) clears the event's text once it is on Kafka.
What happens next (graph, reminders, people) is wi_consumers' job.
"""
import hashlib
import uuid
from typing import Any

from wi_common.db.session import db_manager
from wi_connectors.core import persistence, sources
from wi_connectors.core.kafka import emit_ingestion_event

# The only metadata kept on the IngestionDocument row: opaque ids and the
# receive time. Everything else (sender, recipients, subject, labels, ...)
# is content and travels only inside the ingestion event.
STORED_METADATA_KEYS = ("connector_type", "connection_id", "message_id", "thread_id", "internal_date", "event_id")

# Kafka's default message limit is 1 MB; cleaned email text is almost always
# a few KB. Anything larger is cut so one huge email can't block the relay.
MAX_EVENT_CONTENT_BYTES = 512 * 1024


def stored_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in metadata.items() if key in STORED_METADATA_KEYS}


def event_content(content: str) -> str:
    encoded = content.encode("utf-8")
    if len(encoded) <= MAX_EVENT_CONTENT_BYTES:
        return content
    return encoded[:MAX_EVENT_CONTENT_BYTES].decode("utf-8", errors="ignore")


def hash_content(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


async def ingest_item(
    user_id: uuid.UUID, connection_id: uuid.UUID, source_name: str, raw_item: Any,
) -> dict[str, Any]:
    """Returns {"status": "ingested" | "unchanged", "is_new", "title", "document_id"}."""
    source = sources.get(source_name)

    # 1. clean
    processed = await source.processor.process(raw_item, user_id=user_id)
    content = processed.get("content", "")
    content_hash = hash_content(content)
    title = processed.get("title")

    # 2. identify
    source_id, reference_time = source.identify(connection_id, raw_item)

    # 3. skip if this exact content is already recorded - its event went out
    #    in the same transaction, so every consumer already has it
    async with db_manager.session() as session:
        existing = await persistence.get_ingestion_document(session, source_name, source_id)
    if existing is not None and existing.content_hash == content_hash:
        return {"status": "unchanged", "is_new": False, "title": title, "document_id": str(existing.id)}

    # 4. record the row (ids only) and the event (with the text) together
    metadata = {**(processed.get("metadata") or {}), "title": title, "connection_id": str(connection_id)}
    async with db_manager.session() as session:
        document = await persistence.upsert_ingestion_document(
            session, user_id, source_name, source_id,
            existing.id if existing is not None else uuid.uuid4(),
            content_hash, stored_metadata(metadata),
        )
        await emit_ingestion_event(
            session,
            user_id=user_id,
            source_type=document.source_type,
            source_id=document.source_id,
            content_hash=document.content_hash,
            content=event_content(content),
            metadata=metadata,
        )
        await persistence.update_earliest_reference_time(session, connection_id, source_name, reference_time)
    return {"status": "ingested", "is_new": existing is None, "title": title, "document_id": str(document.id)}
