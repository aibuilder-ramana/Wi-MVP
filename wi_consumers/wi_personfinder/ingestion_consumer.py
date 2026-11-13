"""Consumes wi_connectors's ingestion event log (see
wi_common.events.log) - the plumbing (polling, cursor, retry/
dead-letter, reading content from the Kafka message) is entirely shared with
wi_nudges's and wi_rag's own consumer modules; this file only owns what's
specific to wi_personfinder: which source types it cares about, and what
it actually does with each one.

wi_personfinder has no standalone process of its own today (service.py's
retrieve_candidate_signals is called on-demand, synchronously, from
wi_super_root - see wi_consumers/wi_personfinder/signals.py) - so this consumer loop
is started as a background task inside wi_super_root's own process (see
wi_super_root/agent/server.py's lifespan), the same "piggyback on an
already-running process, no new service" approach wi_consumers/wi_nudges/worker.py
uses for its own ingestion consumer.

Gated by FeatureFlags.personfinder_ingestion_consumer_enabled - off by
default. Turning it on later resumes from wherever its cursor
(ingestion_event_cursors, consumer_name="wi_personfinder") last stopped;
nothing is replayed.
"""
import asyncio
import logging
from typing import Optional

from wi_common.config import get_settings
from wi_common.events.log import INGESTION_EVENTS_TOPIC, run_kafka_consumer_loop, with_content
from wi_common.db.models import IngestionEvent, SourceType

logger = logging.getLogger("wi_personfinder.ingestion_consumer")

CONSUMER_NAME = "wi_personfinder"
SOURCE_TYPES = [SourceType.GMAIL_MESSAGE.value, SourceType.CALENDAR_EVENT.value]


async def _handle(event: IngestionEvent, content: str) -> None:
    """TODO: signals.py currently does a full bounded re-scan of raw
    Gmail/Calendar rows on every call (see wi_consumers/wi_personfinder/signals.py) -
    an incremental, event-driven update to its candidate signals is a
    separate design decision for this package, not decided as part of
    building the event log itself. Logs for visibility until that's
    built, rather than silently doing nothing.
    """
    logger.info(
        "wi_personfinder ingestion_consumer received event_id=%s source_type=%s user_id=%s (len(content)=%d)",
        event.id, event.source_type, event.user_id, len(content),
    )


async def run(stop: Optional[asyncio.Event] = None) -> None:
    if not get_settings().feature_flags.personfinder_ingestion_consumer_enabled:
        return
    await run_kafka_consumer_loop(
        INGESTION_EVENTS_TOPIC, CONSUMER_NAME, with_content(_handle), source_types=SOURCE_TYPES, stop=stop,
    )
