# wi_connectors

Every data source Wi connects to. A connector's only job is to **fetch a
user's data, clean it, store it, and announce it on Kafka**. What happens
next (the knowledge graph, reminders, people matching) is the business of
`wi_consumers/`, which read those announcements. Nothing in here touches
Graphiti or RAG.

Deployed on Railway as the `wi-ingestion` service (`wi_connectors/Dockerfile`).

## Layout

```
wi_connectors/
  main.py            FastAPI app; starts the outbox relay + wi_google's push consumer
  api.py             /health, /sync/cancel, /sync/status   (connector-agnostic)
  config.py          service + sync tuning settings

  core/              shared by every connector
    kafka.py           THE way a connector publishes to / reads Kafka
    connector.py       BaseConnector interface + ConnectorRegistry
    pipeline.py        run one connector's sync for a user (under lock)
    runner.py          the sync loop: items -> steps, SyncJob bookkeeping, checkpoint
    steps.py           per item: clean -> already recorded? -> document (ids) + event (with text)
    google_connections.py  GoogleConnection -> authenticated connectors; REAUTH handling
    persistence.py     every Postgres read/write
    lock.py, retry.py, notifications.py, context.py

  wi_google/         Gmail, via Pub/Sub push
    watch.py           users.watch() register / renew-if-expiring / stop
    api.py             POST /webhooks/gmail-pubsub, /push/gmail/*
    push_consumer.py   Kafka gmail-push-notifications -> one incremental sync
    connector.py       GmailConnector (history.list, 3-day catch-up)
    processor.py       raw message -> clean text + metadata

  wi_linkedin/       LinkedIn profile lookup (in-process, used by wi_web_service
                     and wi_super_root; not yet publishing to Kafka)

  migrations/        Alembic, for the whole database
```

## How Gmail gets in

1. **Connect.** wi_web_service calls `POST /push/gmail/watch/{user_id}`.
   `watch.register_watch` asks Gmail to notify our Pub/Sub topic
   (`GMAIL_PUBSUB_TOPIC`), skipping Promotions/Social. On a first connect
   (no saved historyId) it also queues one sync, which fetches the last
   `INGESTION_GMAIL_CATCHUP_DAYS` (default 3) of mail.
2. **Notification.** Google calls `POST /webhooks/gmail-pubsub`. We look up
   the user, put the notification on Kafka (`gmail-push-notifications`) and
   ack. If the Kafka write fails we return 500 so Pub/Sub redelivers.
3. **Sync.** `push_consumer` reads the queue and runs one incremental sync:
   `history.list` since the stored historyId. If Gmail says that historyId
   is too old (404/410), it does the same 3-day catch-up instead.
   A per-mailbox lock stops two syncs running at once.
4. **Each email** (`core/steps.py`, several in parallel):
   noise filter (LLM SKIP/KEEP) -> clean text (LLM, never changes a fact) ->
   skip if already recorded -> write the `IngestionDocument` (ids only)
   **and** its ingestion event (carrying the text and sender/subject) in
   one transaction. No email content is stored: the outbox clears it once
   it is on Kafka, and the topic keeps it 1 hour (gone within 2 hours).
5. **Hand-off.** The outbox relay moves events to the `ingestion-events`
   Kafka topic, where wi_rag, wi_nudges and wi_personfinder pick them up.
6. **Bookkeeping.** One `SyncJob` per sync, one event row per email. The
   historyId only moves forward if every email succeeded.
7. **Watch renewal.** A watch lasts 7 days and there is no cron: after
   each sync the watch is renewed if it expires within 2 days.

## Adding a connector

1. Create a package next to `wi_google/` (e.g. `wi_outlook/`).
2. Implement `core.connector.BaseConnector` (`CONNECTOR_TYPE`,
   `REQUIRED_SCOPES`, `authenticate`, `fetch_new_items_since_checkpoint`,
   `get_sync_state`) and a processor that turns raw items into
   `{content, title, metadata}`.
3. Register it once at import time:
   `ConnectorRegistry.register("outlook", OutlookConnector, processor=..., persist_fn=...)`.
4. Publish only through `core/kafka.py`: ingestion events via
   `emit_ingestion_event` (the shared steps already do this), and any
   connector-internal queue via `publish` / `consume`.

The sync loop, per-item steps, checkpoints and Kafka plumbing then work for
it unchanged.

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Health check |
| `POST` | `/webhooks/gmail-pubsub` | Pub/Sub push target |
| `POST` | `/push/gmail/watch/{user_id}` | Register/renew a Gmail watch (queues the first catch-up) |
| `POST` | `/push/gmail/watch-by-phone/{phone}` | Same, by phone (ops/testing) |
| `POST` | `/push/gmail/stop/{connection_id}` | Stop a watch (on disconnect) |
| `POST` | `/sync/cancel/{user_id}` | Stop a running sync |
| `GET` | `/sync/status/{user_id}` | Latest sync job per connector |

No scheduled jobs.

## Configuration

Shared settings (Postgres, S3, Google OAuth, encryption, Kafka, LLM) come
from `wi_common.config`. Local to this service: `GMAIL_PUBSUB_TOPIC`,
`INGESTION_GMAIL_CATCHUP_DAYS`, and the `SYNC_*` tuning knobs in
`config.py`.

## Running and testing

```bash
uvicorn wi_connectors.main:app --reload --port 8004
pytest wi_connectors/tests wi_connectors/wi_linkedin/tests
```
