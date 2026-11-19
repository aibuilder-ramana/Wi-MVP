"""Consumes wi_connectors's ingestion event log (see
wi_common.events.log) - the plumbing (polling, cursor, retry/
dead-letter, reading content from the Kafka message) is entirely shared with
wi_personfinder's and wi_rag's own consumer modules; this file only owns
what's specific to wi_nudges: which source types it cares about, and what
it actually does with each one.

An event means "document ready": the cleaned text is in the message and the
IngestionDocument row exists. Graphiti may still be processing it (or have
failed); deadline detection does not wait for or depend on it.

Gated by FeatureFlags.nudges_ingestion_consumer_enabled - off by default.
Turning it on later resumes from wherever its consumer group last
committed; the deadline handler itself ignores anything older than a week.
What happens to each Gmail message is in wi_consumers/wi_nudges/deadlines/intake.py.
"""
import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from typing import Optional

from wi_common.config import get_settings
from wi_common.db.models import SourceType
from wi_common.events.log import INGESTION_EVENTS_TOPIC, ConsumedEvent, ContentHandler, run_kafka_consumer_loop, with_content

from .commitments import intake as commitment_intake
from .deadlines import intake, llm
from .deadlines.detect import LlmComplete

logger = logging.getLogger("wi_nudges.ingestion_consumer")

CONSUMER_NAME = "wi_nudges"
# Phase 2.a reads Gmail only; calendar events are a later phase.
SOURCE_TYPES = [SourceType.GMAIL_MESSAGE.value]


def build_handler(
    llm_complete: LlmComplete, model_name: str = "", clock: Callable[[], datetime] | None = None,
) -> ContentHandler:
    """One handler per message: mail the user received goes to the deadline reader (it ignores SENT mail);
    mail they sent goes to the commitment reader (it ignores everything else). Each is idempotent per
    message, so a retry that re-runs the first after the second failed costs nothing - a stored message is a
    duplicate_event and makes no model call."""
    deadline_handler = intake.make_handler(llm_complete, model_name, clock)
    commitment_handler = commitment_intake.make_handler(llm_complete, model_name, clock)

    async def handler(event: ConsumedEvent, content: str) -> None:
        await deadline_handler(event, content)
        await commitment_handler(event, content)

    return handler


async def run(stop: asyncio.Event | None = None, llm_complete: LlmComplete | None = None) -> None:
    flags = get_settings().feature_flags
    if not flags.nudges_ingestion_consumer_enabled:
        return
    if (flags.nudges_deadlines_enabled or flags.nudges_commitments_enabled) and llm_complete is None:
        problem = llm.config_problem()
        if problem:
            # Not started, so events stay unconsumed (and are picked up once it is fixed)
            # instead of being read and lost - and the reminder delivery in this same
            # process keeps running. worker.run_deadlines_forever repeats this alarm.
            logger.critical("deadline consumer NOT started: %s", problem)
            return
    handler = build_handler(llm_complete or llm.complete, llm.model_name())
    await run_kafka_consumer_loop(
        INGESTION_EVENTS_TOPIC, CONSUMER_NAME, with_content(handler), source_types=SOURCE_TYPES, stop=stop,
    )
