#!/bin/sh
# Explicit topic creation for wi_common/events/log.py's Kafka system -
# not relying on auto-create (default on for this broker) since partition
# counts can't safely change later and per-topic retention needs differ.
# Usage: ./create_kafka_topics.sh <bootstrap-servers>
# e.g. ./create_kafka_topics.sh redpanda.railway.internal:9092
#      ./create_kafka_topics.sh localhost:9092   (local docker-compose)
set -e
BROKERS="${1:?usage: create_kafka_topics.sh <bootstrap-servers>}"

# ingestion-events carries the email text itself, so it is kept 1 hour
# only. Kafka deletes whole segments, so segment.ms (10 minutes) bounds how
# long past that a message can linger: every email is gone within 2 hours.
# Existing broker: rpk topic alter-config ingestion-events \
#   --set retention.ms=3600000 --set segment.ms=600000
rpk topic create ingestion-events -p 3 -r 1 \
  --config retention.ms=3600000 --config segment.ms=600000 \
  -X brokers="$BROKERS"

rpk topic create gmail-push-notifications -p 1 -r 1 \
  -X brokers="$BROKERS"

# Calendar change notifications: ids only, no content.
rpk topic create calendar-push-notifications -p 1 -r 1 \
  -X brokers="$BROKERS"

rpk topic create ingestion-events-dlq -p 1 -r 1 \
  --config retention.ms=-1 \
  -X brokers="$BROKERS"

rpk topic list -X brokers="$BROKERS"
