"""wi_rag's ingestion consumer - the one place an email becomes part of a
user's Graphiti knowledge graph, and gets its topics recorded (topics.py,
the topic_links table the structured "how many emails about X" answers
read).

wi_connectors stops at "an IngestionDocument row (ids only) is
recorded, an ingestion event is emitted". This consumer picks that event
up (the text comes inside the Kafka event, via event_log.with_content), sends the text
to Graphiti (GraphService.add_episode - LLM entity/edge extraction plus
embeddings), and records the resulting episode on the IngestionDocument
(graphiti_episode_uuid).

Runs as a background task inside wi_super_root's process (see
wi_super_root/agent/server.py's lifespan), which already initializes the
GraphService. On by default; FEATURE_RAG_INGESTION_CONSUMER_ENABLED=false
pauses it (nothing else writes email to the graph).

Idempotent: Kafka delivers at least once, so before calling Graphiti this
checks the IngestionDocument. If it already has an episode for this exact
content_hash, or a newer version of the content has replaced it (a later
event will carry that one), the event is skipped. Events for one user are
processed in order (the topic is keyed by user_id), so the same document
is never graphed twice concurrently.

Gated by FEATURE_RAG_INGESTION_CONSUMER_ENABLED (default on).
"""
import asyncio
import logging
import uuid
from datetime import UTC, datetime, timezone
from typing import Optional

from sqlalchemy import select

from wi_common.config import get_settings
from wi_common.db.models import IngestionDocument, SourceType
from wi_common.db.session import db_manager
from wi_common.events.log import (
    INGESTION_EVENTS_TOPIC,
    ConsumedEvent,
    run_kafka_consumer_loop,
    with_content,
)
from wi_rag.graph import get_graph_service

from .topics import extract_topics, record_topic_links

logger = logging.getLogger("wi_rag.ingestion_consumer")

CONSUMER_NAME = "wi_rag"
SOURCE_TYPES = [SourceType.GMAIL_MESSAGE.value]

# source_type -> the connector_type GraphService.add_episode takes. The
# episode's source_description is derived from it ("gmail via Wi
# ingestion") - the email TTL purge filters on that exact string, so it
# must not change.
_CONNECTOR_TYPE_BY_SOURCE_TYPE = {SourceType.GMAIL_MESSAGE.value: "gmail"}


def _reference_time(document: IngestionDocument) -> datetime:
    """When the email was actually received (Gmail internal_date, written
    into doc_metadata by wi_connectors's GmailProcessor), falling back to
    when the document was recorded."""
    raw = (document.doc_metadata or {}).get("internal_date")
    if raw:
        try:
            parsed = datetime.fromisoformat(raw)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError:
            pass
    created = document.created_at or datetime.now(UTC)
    return created if created.tzinfo else created.replace(tzinfo=UTC)


async def _load_document(event: ConsumedEvent) -> IngestionDocument | None:
    async with db_manager.session() as session:
        result = await session.execute(
            select(IngestionDocument).where(
                IngestionDocument.source_type == event.source_type,
                IngestionDocument.source_id == event.source_id,
            )
        )
        return result.scalars().first()


async def _mark_graphed(document_id: uuid.UUID, content_hash: str, episode_uuid: str) -> None:
    """Record the episode only if the document still holds the content we
    just graphed - if a newer version landed meanwhile, its own event will
    graph (and mark) that one."""
    async with db_manager.session() as session:
        document = await session.get(IngestionDocument, document_id)
        if document is not None and document.content_hash == content_hash:
            document.graphiti_episode_uuid = episode_uuid


async def _handle(event: ConsumedEvent, content: str) -> None:
    connector_type = _CONNECTOR_TYPE_BY_SOURCE_TYPE.get(event.source_type)
    if connector_type is None:
        return

    document = await _load_document(event)
    if document is None:
        logger.warning("wi_rag: no IngestionDocument for event_id=%s - skipping", event.id)
        return
    if document.content_hash != event.content_hash:
        # Superseded by newer content; that version has its own event.
        return
    if document.graphiti_episode_uuid:
        # Already graphed (redelivery, or graphed before this consumer existed).
        return
    if not content.strip():
        logger.warning("wi_rag: empty content for event_id=%s - skipping", event.id)
        return

    result = await get_graph_service().add_episode(
        user_id=event.user_id,
        name=getattr(event, "metadata", {}).get("title") or (document.doc_metadata or {}).get("title") or "Untitled",
        episode_body=content,
        source_description=f"{connector_type} via Wi ingestion",
        reference_time=_reference_time(document),
        connector_type=connector_type,
    )
    episode_uuid = str(result.episode.uuid)
    await _mark_graphed(document.id, event.content_hash, episode_uuid)
    logger.info(
        "wi_rag: graphed event_id=%s user_id=%s episode=%s", event.id, event.user_id, episode_uuid,
    )
    await _record_topics(event, document, connector_type, content)


async def _record_topics(event: ConsumedEvent, document: IngestionDocument, connector_type: str, content: str) -> None:
    """Best-effort: a topic miss or DB hiccup never fails the event (the
    graph write above is what matters). Needs the connection id and Gmail
    message id that wi_connectors writes into doc_metadata; documents
    recorded before that are skipped."""
    metadata = document.doc_metadata or {}
    connection_id = metadata.get("connection_id")
    raw_item_id = metadata.get("message_id")
    if not connection_id or not raw_item_id:
        return
    try:
        topics = await extract_topics(event.user_id, content)
        if topics:
            await record_topic_links(
                event.user_id, uuid.UUID(connection_id), connector_type, str(raw_item_id),
                _reference_time(document), [(t.topic, t.category) for t in topics],
            )
    except Exception:
        logger.exception("wi_rag: topic extraction failed for event_id=%s", event.id)


async def run(stop: asyncio.Event | None = None) -> None:
    if not get_settings().feature_flags.rag_ingestion_consumer_enabled:
        logger.info("wi_rag: ingestion consumer disabled (FEATURE_RAG_INGESTION_CONSUMER_ENABLED=false)")
        return
    await run_kafka_consumer_loop(
        INGESTION_EVENTS_TOPIC, CONSUMER_NAME, with_content(_handle), source_types=SOURCE_TYPES, stop=stop,
    )
