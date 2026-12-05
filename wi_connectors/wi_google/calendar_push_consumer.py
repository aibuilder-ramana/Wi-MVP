"""Reads the calendar-push-notifications Kafka topic and runs the sync.

The webhook (api.py) only checks and queues a notification; this does the
work: one incremental Calendar sync from the stored syncToken (so duplicate
or out-of-order notifications just find nothing new), then renews the
channel if it is close to expiring.
"""
import asyncio
import logging
import uuid
from typing import Any

from wi_connectors.core.kafka import consume
from wi_connectors.core.sync import sync_user

from . import CALENDAR_PUSH_CONSUMER_GROUP, CALENDAR_PUSH_TOPIC, calendar_watch

logger = logging.getLogger("wi_connectors.wi_google.calendar_push_consumer")


async def run_calendar_push_sync(user_id: uuid.UUID) -> None:
    try:
        result = await sync_user(user_id, ["calendar"])
        logger.info("push-triggered calendar sync finished user=%s result=%s", user_id, result)
    except Exception:
        logger.exception("push-triggered calendar sync crashed user=%s", user_id)
        return
    try:
        await calendar_watch.renew_if_expiring(user_id)
    except Exception:
        logger.exception("calendar channel renewal after push sync failed user=%s", user_id)


async def _handle(payload: dict[str, Any]) -> None:
    await run_calendar_push_sync(uuid.UUID(payload["user_id"]))


async def run(stop: asyncio.Event | None = None) -> None:
    await consume(CALENDAR_PUSH_TOPIC, CALENDAR_PUSH_CONSUMER_GROUP, _handle, stop=stop)
