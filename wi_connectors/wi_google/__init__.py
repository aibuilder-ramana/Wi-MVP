"""wi_google - the Google connector (Gmail today).

How Gmail gets in, end to end:

    watch.py        users.watch() tells Gmail to notify our Pub/Sub topic
    api.py          POST /webhooks/gmail-pubsub - Google calls this; we queue
                    the notification on Kafka (core.kafka.publish) and ack
    push_consumer.py  reads that queue, runs one incremental sync for the user
                    (core.pipeline), then renews the watch if it's expiring
    connector.py    GmailConnector - history.list since the stored historyId,
                    or the INGESTION_GMAIL_CATCHUP_DAYS catch-up
    processor.py    raw Gmail message -> clean text + metadata

Each fetched email then goes through core/steps.py (ids-only
IngestionDocument + an ingestion event carrying the text; nothing is
stored), shared with every other connector.
"""
# Kafka topic the Pub/Sub webhook queues notifications on, and the consumer
# group that reads it. The group id deliberately keeps the old package name:
# changing it would start a new group at the latest offset and skip any
# notifications still queued under the old one.
GMAIL_PUSH_TOPIC = "gmail-push-notifications"
GMAIL_PUSH_CONSUMER_GROUP = "wi_producer_gmail_push"

# Imported for its ConnectorRegistry.register(...) side effect.
from . import connector  # noqa: E402,F401
