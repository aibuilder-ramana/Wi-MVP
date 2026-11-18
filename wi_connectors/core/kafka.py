"""The Kafka side of every connector - Google, LinkedIn, or anything added
later. A connector never talks to Kafka (or the Postgres outbox) any other
way than through this module.

Two ways data leaves a connector:

1. **Ingestion events** (the normal path - what wi_consumers read).
   Call `emit_ingestion_event(session, ...)` in the SAME database
   transaction that records the item's IngestionDocument. It writes a row
   to the Postgres outbox (IngestionEvent); `run_outbox_relay` (started
   once in main.py) forwards outbox rows to the `ingestion-events` topic.
   Going through the outbox is what guarantees "document recorded" and
   "event published" can never disagree, even across a crash.

2. **Connector-internal topics** - work a connector queues for itself,
   e.g. wi_google's `gmail-push-notifications` (the Pub/Sub webhook
   queues a notification; its push consumer runs the sync). Use
   `publish(topic, key=..., payload=...)` to send and
   `consume(topic, group, handler)` to read.

The implementation lives in wi_common.events.log, shared with the
consumers' side; this module is the connectors' single entry point to it.
"""
from wi_common.events.log import (
    INGESTION_EVENTS_TOPIC,
    log_task_exception,
)
from wi_common.events.log import (
    emit_event as emit_ingestion_event,
)
from wi_common.events.log import (
    publish_json as publish,
)
from wi_common.events.log import (
    run_kafka_consumer_loop as consume,
)
from wi_common.events.log import (
    run_outbox_relay_loop as run_outbox_relay,
)

__all__ = [
    "INGESTION_EVENTS_TOPIC",
    "consume",
    "emit_ingestion_event",
    "log_task_exception",
    "publish",
    "run_outbox_relay",
]
