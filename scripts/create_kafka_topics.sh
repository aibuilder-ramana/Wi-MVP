#!/bin/sh
# Explicit topic creation for wi_common/events/log.py's Kafka system -
# not relying on auto-create (default on for this broker) since partition
# counts can't safely change later and per-topic retention needs differ.
# Usage: ./create_kafka_topics.sh <bootstrap-servers>
# e.g. ./create_kafka_topics.sh redpanda.railway.internal:9092
#      ./create_kafka_topics.sh localhost:9092   (local docker-compose)
set -e
BROKERS="${1:?usage: create_kafka_topics.sh <bootstrap-servers>}"

# ingestion-events carries the email text itself, so it is kept 24 hours
# only (segment.ms makes old segments roll, so deletion happens on time).
# Existing broker: rpk topic alter-config ingestion-events \
#   --set retention.ms=86400000 --set segment.ms=3600000
rpk topic create ingestion-events -p 3 -r 1 \
  --config retention.ms=86400000 --config segment.ms=3600000 \
  -X brokers="$BROKERS"

rpk topic create gmail-push-notifications -p 1 -r 1 \
  -X brokers="$BROKERS"

rpk topic create ingestion-events-dlq -p 1 -r 1 \
  --config retention.ms=-1 \
  -X brokers="$BROKERS"

rpk topic list -X brokers="$BROKERS"
