"""wi_google - the Google connectors: Gmail and Calendar.

How Gmail gets in, end to end:

    watch.py        users.watch() tells Gmail to notify our Pub/Sub topic
    api.py          POST /webhooks/gmail-pubsub - Google calls this; we queue
                    the notification on Kafka (core.kafka.publish) and ack
    push_consumer.py  reads that queue, runs one incremental sync for the user
                    (core/sync.py), then renews the watch if it's expiring
    connector.py    GmailConnector - history.list since the stored historyId,
                    or the INGESTION_GMAIL_CATCHUP_DAYS catch-up
    processor.py    raw Gmail message -> clean text + metadata

Calendar has no Pub/Sub, so it is a direct webhook instead:

    calendar_watch.py   events.watch() on the primary calendar, with a
                        secret token; renewed after every Gmail/Calendar sync
    api.py              POST /webhooks/google-calendar - checks the channel
                        and token, queues on Kafka, acks
    calendar_push_consumer.py  one incremental sync by syncToken
    calendar_connector.py / calendar_processor.py  event -> plain text

Each fetched email or event then goes through core/ingest.py (ids-only
IngestionDocument + an ingestion event carrying the text; nothing is
stored), shared with every other connector.
"""
# Kafka topic the Pub/Sub webhook queues notifications on, and the consumer
# group that reads it. The group id deliberately keeps the old package name:
# changing it would start a new group at the latest offset and skip any
# notifications still queued under the old one.
GMAIL_PUSH_TOPIC = "gmail-push-notifications"
GMAIL_PUSH_CONSUMER_GROUP = "wi_producer_gmail_push"

CALENDAR_PUSH_TOPIC = "calendar-push-notifications"
CALENDAR_PUSH_CONSUMER_GROUP = "wi_connectors_calendar_push"

# Importing these registers the "gmail" and "calendar" sources (core/sources.py).
from . import calendar_connector, connector  # noqa: F401 - imported to register the sources
