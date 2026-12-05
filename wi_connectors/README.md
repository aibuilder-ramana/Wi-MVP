# wi_connectors

Brings each user's Gmail and Google Calendar into Wi. Its only job: **fetch new
items, clean them, record them (ids only) and announce them on Kafka.** What
happens next (knowledge graph, reminders, people matching) is done by
`wi_consumers/`, which read those announcements.

Deployed on Railway as the `wi-ingestion` service. No scheduled jobs: everything
starts from a push notification sent by Google.

## How one email gets in

```
Google ──push──> POST /webhooks/gmail-pubsub          wi_google/api.py
                   check Google's signature, queue on Kafka, ack
                        │
                        ▼
                 push_consumer.py                     wi_google/
                   sync_user(user_id, ["gmail"])
                        │
                        ▼
  core/sync.py   1. connect   fresh access token -> GmailConnector     (core/connections.py)
                 2. lock      one sync per (user, source) at a time   (core/lock.py)
                 3. SyncJob   a record of this run                     (core/persistence.py)
                 4. for each new email (several at once):
                       noise? -> logged as SKIPPED
                       else   -> ingest_item()                         (core/ingest.py)
                 5. finish    all OK -> save the new checkpoint (historyId)
                              any error -> keep the old one, retry next time
                        │
                        ▼
  core/ingest.py  clean -> identify -> already recorded? stop
                  -> ONE transaction: IngestionDocument (ids only) + ingestion event (with text)
                        │
                        ▼
  core/kafka.py   outbox relay: event -> Kafka `ingestion-events`, then clears the text
                        │
                        ▼
                 wi_rag, wi_nudges, wi_personfinder
```

Calendar works the same way, except Google calls `POST /webhooks/google-calendar`
directly (no Pub/Sub) and the checkpoint is a syncToken.

After each sync the Gmail watch and Calendar channel are renewed if they expire
within 2 days (`wi_google/watch.py`, `calendar_watch.py`).

## Files

```
main.py                 FastAPI app; starts the outbox relay and both push consumers
api.py                  /health, /sync/cancel/{user_id}
config.py               SYNC_* tuning settings

core/                   shared by every source
  sync.py               the sync, top to bottom - start reading here
  ingest.py             one item -> document + event
  connections.py        Google connection -> authenticated connector
  sources.py            the list of sources (gmail, calendar) and what each provides
  connector.py          BaseConnector, the interface a connector implements
  persistence.py        every Postgres read/write
  kafka.py              publish / consume, and the outbox relay
  lock.py, retry.py, notifications.py

wi_google/              Gmail and Calendar
  api.py                webhooks + /push/gmail/watch, /push/gmail/stop
  push_consumer.py      Gmail notification -> sync_user
  calendar_push_consumer.py
  connector.py          GmailConnector (history.list, 3-day catch-up, noise filter)
  processor.py          Gmail message -> clean text + metadata
  calendar_connector.py, calendar_processor.py
  watch.py, calendar_watch.py   register / renew / stop push notifications

wi_linkedin/            LinkedIn profile lookup, called in-process by the website and agent
```

## What is stored

| Table | Holds | Why |
|---|---|---|
| `ingestion_documents` | one row per email/event, **ids only** | skip duplicates; consumers look items up |
| `ingestion_events` | the outbox; text cleared once it's on Kafka | no email lost if Kafka is down |
| `sync_jobs`, `ingestion_item_events` | one row per sync, one per item | cancel on account deletion; admin dashboard |
| `connector_sync_state` | historyId / syncToken, watch expiry | the next sync fetches only what's new |

No email content is stored. Kafka keeps it for 1 hour.

## Adding a source

1. Write a `BaseConnector` subclass (`core/connector.py`) that yields raw items,
   and a processor with `async process(raw_item) -> {content, title, metadata}`.
2. Write `identify(connection_id, raw_item) -> (document_id, item_time)`.
3. Register it: `sources.register(Source("outlook", OutlookConnector, OutlookProcessor(), outlook_identity))`.

`core/sync.py` and `core/ingest.py` then work for it unchanged.

## API

| Method | Path | Called by |
|---|---|---|
| `GET` | `/health` | Railway |
| `POST` | `/webhooks/gmail-pubsub` | Google Pub/Sub (signed OIDC token checked) |
| `POST` | `/webhooks/google-calendar` | Google Calendar (channel token checked) |
| `POST` | `/push/gmail/watch/{user_id}` | wi_web_service, on Google connect |
| `POST` | `/push/gmail/stop/{connection_id}` | wi_web_service, on disconnect / deletion |
| `POST` | `/sync/cancel/{user_id}` | wi_web_service, on disconnect / deletion |

Everything except `/health` and the two webhooks needs the internal service token.

## Running and testing

```bash
uvicorn wi_connectors.main:app --reload --port 8004
python -m pytest wi_connectors/tests
```
