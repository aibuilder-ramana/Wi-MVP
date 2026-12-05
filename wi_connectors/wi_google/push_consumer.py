"""Reads the gmail-push-notifications Kafka topic and runs the sync.

The Pub/Sub webhook (api.py) only queues a notification and acks Google;
this consumer does the real work, decoupled from that HTTP request:

1. Run one incremental Gmail sync for the user (core/sync.py). It always
   resumes from the connection's *stored* historyId, not the one in the
   notification, so out-of-order or duplicate notifications (Pub/Sub
   guarantees neither ordering nor exactly-once) just find nothing new.
2. Renew the user's Gmail watch if it's close to expiring - there is no
   cron, so this is what keeps notifications coming (watch.py).
3. The same for the Calendar channel (calendar_watch.py): mail arrives far
   more often than calendar changes, so this keeps a quiet calendar's
   channel alive, and creates one for users who don't have one yet.
"""
import asyncio
import logging
import uuid
from typing import Any

from wi_connectors.core.kafka import consume
from wi_connectors.core.sync import sync_user

from . import GMAIL_PUSH_CONSUMER_GROUP, GMAIL_PUSH_TOPIC, calendar_watch, watch

logger = logging.getLogger("wi_connectors.wi_google.push_consumer")


async def run_gmail_push_sync(user_id: uuid.UUID) -> None:
    try:
        result = await sync_user(user_id, ["gmail"])
        logger.info("push-triggered gmail sync finished user=%s result=%s", user_id, result)
    except Exception:
        logger.exception("push-triggered gmail sync crashed user=%s", user_id)
        return

    gmail = result.get("gmail")
    if gmail is not None:
        try:
            await watch.renew_watch_if_expiring(user_id, gmail["connection_id"])
        except Exception:
            logger.exception("gmail watch renewal after push sync failed user=%s", user_id)

    try:
        await calendar_watch.renew_if_expiring(user_id)
    except Exception:
        logger.exception("calendar channel renewal after gmail sync failed user=%s", user_id)


async def _handle(payload: dict[str, Any]) -> None:
    await run_gmail_push_sync(uuid.UUID(payload["user_id"]))


async def run(stop: asyncio.Event | None = None) -> None:
    await consume(GMAIL_PUSH_TOPIC, GMAIL_PUSH_CONSUMER_GROUP, _handle, stop=stop)
