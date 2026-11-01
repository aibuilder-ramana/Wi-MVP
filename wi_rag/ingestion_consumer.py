"""Consumes wi_producer's ingestion event log (see
wi_data_access.event_log) - the plumbing (polling, cursor, retry/
dead-letter, reading content from cold storage) is entirely shared with
wi_nudges's and wi_personfinder's own consumer modules; this file only
owns what's specific to wi_rag: which source types it cares about, and
what it actually does with each one.

This is a new, greenfield package (there is no existing RAG indexing
pipeline to migrate off - wi_answer_query is the existing, unrelated
live query-answering path and isn't touched here) - so unlike
wi_nudges/wi_personfinder, there's no existing process to piggyback on
either. Started as a background task inside wi_super_root's process (see
wi_super_root/agent/server.py's lifespan) for now, same as
wi_personfinder's consumer, rather than standing up a new service for a
consumer whose actual indexing logic doesn't exist yet.

Gated by FeatureFlags.rag_ingestion_consumer_enabled - off by default.
Turning it on later resumes from wherever its cursor
(ingestion_event_cursors, consumer_name="wi_rag") last stopped; nothing
is replayed.
"""
import asyncio
import logging
from typing import Optional

from wi_data_access.config import get_settings
from wi_data_access.event_log import INGESTION_EVENTS_TOPIC, run_kafka_consumer_loop, with_content
from wi_data_access.models import IngestionEvent, SourceType

logger = logging.getLogger("wi_rag.ingestion_consumer")

CONSUMER_NAME = "wi_rag"
SOURCE_TYPES = [SourceType.GMAIL_MESSAGE.value, SourceType.CALENDAR_EVENT.value]


async def _handle(event: IngestionEvent, content: str) -> None:
    """TODO: the actual indexing (embedding/chunking/whatever retrieval
    strategy this package ends up using) doesn't exist yet - a separate
    design decision for this package, not decided as part of building
    the event log itself. Logs for visibility until that's built, rather
    than silently doing nothing.
    """
    logger.info(
        "wi_rag ingestion_consumer received event_id=%s source_type=%s user_id=%s (len(content)=%d)",
        event.id, event.source_type, event.user_id, len(content),
    )


async def run(stop: Optional[asyncio.Event] = None) -> None:
    if not get_settings().feature_flags.rag_ingestion_consumer_enabled:
        return
    await run_kafka_consumer_loop(
        INGESTION_EVENTS_TOPIC, CONSUMER_NAME, with_content(_handle), source_types=SOURCE_TYPES, stop=stop,
    )
