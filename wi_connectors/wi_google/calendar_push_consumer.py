"""Reads the calendar-push-notifications Kafka topic and runs the sync.

The webhook (api.py) only checks and queues a notification; this does the
work: one incremental Calendar sync from the stored syncToken (so duplicate
or out-of-order notifications just find nothing new), then renews the
channel if it is close to expiring.
"""
import asyncio
import logging
import uuid
from typing import Optional

from wi_connectors.core.kafka import consume
from wi_connectors.core.pipeline import IngestionPipeline

from . import CALENDAR_PUSH_CONSUMER_GROUP, CALENDAR_PUSH_TOPIC
from . import calendar_watch

logger = logging.getLogger("wi_connectors.wi_google.calendar_push_consumer")


async def run_calendar_push_sync(user_id: uuid.UUID) -> None:
    try:
        pipeline = IngestionPipeline()
        connections = await pipeline.load_active_connections(user_id)
        await pipeline.initialize_connectors(user_id, connections)
        result = await pipeline.run_incremental_sync(user_id, connector_types=["calendar"])
        logger.info("push-triggered calendar sync finished user=%s result=%s", user_id, result)
    except Exception:
        logger.exception("push-triggered calendar sync crashed user=%s", user_id)
        return
    try:
        await calendar_watch.renew_if_expiring(user_id)
    except Exception:
        logger.exception("calendar channel renewal after push sync failed user=%s", user_id)


async def _handle(payload: dict) -> None:
    await run_calendar_push_sync(uuid.UUID(payload["user_id"]))


async def run(stop: Optional[asyncio.Event] = None) -> None:
    await consume(CALENDAR_PUSH_TOPIC, CALENDAR_PUSH_CONSUMER_GROUP, _handle, stop=stop)
