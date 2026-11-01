"""Consumes the gmail-push-notifications Kafka topic - the durable
replacement for the old BackgroundTasks-triggered fetch in main.py's
webhook (2026-11-01). The webhook durably publishes a notification here
(and only acks Pub/Sub once that publish is confirmed); this consumer is
what actually runs the incremental sync, decoupled from the HTTP request
that received the notification.
"""
import asyncio
import logging
import uuid
from typing import Optional

from wi_data_access.event_log import run_kafka_consumer_loop

logger = logging.getLogger("wi_producer.push_consumer")

CONSUMER_NAME = "wi_producer_gmail_push"
TOPIC = "gmail-push-notifications"


async def _handle(payload: dict) -> None:
    # Local import - avoids a module-level import cycle with main.py,
    # which itself imports this module to start the consumer task.
    from .main import _run_gmail_push_sync

    await _run_gmail_push_sync(uuid.UUID(payload["user_id"]))


async def run(stop: Optional[asyncio.Event] = None) -> None:
    await run_kafka_consumer_loop(TOPIC, CONSUMER_NAME, _handle, stop=stop)
