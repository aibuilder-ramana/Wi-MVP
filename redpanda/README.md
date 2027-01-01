# redpanda (Railway service)

The Kafka broker (single node, internal only: `redpanda.railway.internal:9092`).
Nothing here is built. Railway runs the official image directly, and this file
records its settings, which live in Railway and not in code.

- **Source image:** `docker.redpanda.com/redpandadata/redpanda:v26.2.6`
- **Variable:** `RAILWAY_RUN_UID=0`. Railway's volumes are owned by root and
  the image's own user (uid 101) can't read them; without this the broker
  crashes at startup with "Permission denied" on its kvstore. This replaces
  the old wrapper Dockerfile (`USER root`), removed on 2027-01-02.
- **Volume:** `/var/lib/redpanda/data`
- **Start command:**

  ```
  sh -c "mkdir -p /var/lib/redpanda/data/crash_reports && chown -R redpanda:redpanda /var/lib/redpanda/data; exec rpk redpanda start --smp 1 --memory 384M --reserve-memory 0M --overprovisioned --kafka-addr PLAINTEXT://0.0.0.0:9092 --advertise-kafka-addr PLAINTEXT://${RAILWAY_PRIVATE_DOMAIN}:9092 --rpc-addr 0.0.0.0:33145 --advertise-rpc-addr ${RAILWAY_PRIVATE_DOMAIN}:33145"
  ```

**Memory.** Without `--memory`, Redpanda took ~790 MB while idle (~$8/month,
the largest line on the bill). Capped at 384M it runs at ~125 MB. Tested
locally before the change: 2,000 messages of 80 KB through `ingestion-events`
kept the broker healthy at ~150 MB. Redpanda aborts if it needs more than its
cap (`abort_on_allocation_failure`), so raise the cap rather than remove it if
the "Kafka backlog growing" alert or a crash says so.

**Redeploying.** Use a fresh deploy from the image (Railway: connect the same
image again, or change a variable). Do not run `railway up` for this service:
there is nothing to build, and a plain "redeploy" reuses the last snapshot.

Topics are created by `scripts/create_kafka_topics.sh`.
