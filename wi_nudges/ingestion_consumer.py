"""Consumes wi_producer's ingestion event log (see
wi_data_access.event_log) - the plumbing (polling, cursor, retry/
dead-letter, reading content from cold storage) is entirely shared with
wi_personfinder's and wi_rag's own consumer modules; this file only owns
what's specific to wi_nudges: which source types it cares about, and what
it actually does with each one.

Gated by FeatureFlags.nudges_ingestion_consumer_enabled - off by default.
Turning it on later resumes from wherever its cursor
(ingestion_event_cursors, consumer_name="wi_nudges") last stopped; nothing
is replayed.
"""
import asyncio
import logging
from typing import Optional

from wi_data_access.config import get_settings
from wi_data_access.event_log import INGESTION_EVENTS_TOPIC, run_kafka_consumer_loop, with_content
from wi_data_access.models import IngestionEvent, SourceType

logger = logging.getLogger("wi_nudges.ingestion_consumer")

CONSUMER_NAME = "wi_nudges"
SOURCE_TYPES = [SourceType.CALENDAR_EVENT.value, SourceType.GMAIL_MESSAGE.value]


async def _handle(event: IngestionEvent, content: str) -> None:
    """TODO: the actual "should a nudge fire off this" logic - e.g.
    detecting a commitment in an email or a newly-scheduled meeting -
    doesn't exist yet and is a separate design decision for this package,
    not decided as part of building the event log itself. Logs for visibility
    until that's built, rather than silently doing nothing.
    """
    logger.info(
        "wi_nudges ingestion_consumer received event_id=%s source_type=%s user_id=%s (len(content)=%d)",
        event.id, event.source_type, event.user_id, len(content),
    )


async def run(stop: Optional[asyncio.Event] = None) -> None:
    if not get_settings().feature_flags.nudges_ingestion_consumer_enabled:
        return
    await run_kafka_consumer_loop(
        INGESTION_EVENTS_TOPIC, CONSUMER_NAME, with_content(_handle), source_types=SOURCE_TYPES, stop=stop,
    )
