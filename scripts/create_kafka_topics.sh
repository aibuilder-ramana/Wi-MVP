#!/bin/sh
# Explicit topic creation for wi_data_access/event_log.py's Kafka system -
# not relying on auto-create (default on for this broker) since partition
# counts can't safely change later and per-topic retention needs differ.
# Usage: ./create_kafka_topics.sh <bootstrap-servers>
# e.g. ./create_kafka_topics.sh redpanda.railway.internal:9092
#      ./create_kafka_topics.sh localhost:9092   (local docker-compose)
set -e
BROKERS="${1:?usage: create_kafka_topics.sh <bootstrap-servers>}"

rpk topic create ingestion-events -p 3 -r 1 \
  --config retention.ms=7776000000 \
  -X brokers="$BROKERS"

rpk topic create gmail-push-notifications -p 1 -r 1 \
  -X brokers="$BROKERS"

rpk topic create ingestion-events-dlq -p 1 -r 1 \
  --config retention.ms=-1 \
  -X brokers="$BROKERS"

rpk topic list -X brokers="$BROKERS"
