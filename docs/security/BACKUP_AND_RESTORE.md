# Backup and restore

What holds Wi's data in production, how each store is backed up, and how to
get it back. Read this before you need it.

## Status (2027-01-01)

| Store | Where | Backed up? |
|---|---|---|
| **Postgres** (accounts, chats, tokens, nudges, experts, memory) | Railway service `Postgres`, project `wi-platform` | **No. Not switched on yet.** See "Switch it on" below. |
| **Neo4j** (knowledge graph) | Neo4j Aura (`NEO4J_URI`) | Depends on the Aura tier: check the Aura console. |
| Redpanda (Kafka) | Railway service `redpanda` | No, on purpose. It holds emails for 1 hour, then deletes them (docs/architecture/ARCHITECTURE.md). |
| Prometheus, Loki, Tempo | Railway volumes | No. Telemetry only, kept 7-15 days. |
| Grafana | Railway volume | No. Dashboards, data sources and alerts are rebuilt from `observability/grafana/` on every deploy; only Grafana's logins live on the volume. |

## Switch it on (Postgres)

Railway takes volume backups on a schedule.

1. Railway → `wi-platform` → `Postgres` → Backups → Edit schedule.
2. Turn on **Daily**, **Weekly** and **Monthly**. Railway keeps daily
   backups for 6 days, weekly ones for 27 days and monthly ones for 89 days
   (docs.railway.com/enterprise/security#backups-and-recovery).
3. Update the Status table above, with the date.

Railway's backups live in Railway. **Wiping the volume deletes all of its
backups**, and if the Railway project itself is lost they go with it. A copy held somewhere else (a scheduled `pg_dump` to
storage we own) is the next step, once there are users whose data we
could not rebuild.

## Restore Postgres

1. **Stop writers.** Remove the public domain, or scale `wi-web-service`,
   `wi-web-ui`, `wi-super-root`, `wi-ingestion`, `wi-nudges-worker` and
   `wi-expert` to 0, so nothing writes while the volume is swapped.
2. Railway → `Postgres` → Backups → pick the backup → Restore. Railway
   stages the change; review it, then deploy it. The restore creates a new
   volume and leaves the old one in the project, unmounted: keep it until
   the restore is checked.
3. **Check the schema matches the code.** Every service refuses to start if
   the database's Alembic revision is newer than its code
   (wi_common/db/schema_guard.py). A backup taken before a migration has an
   *older* revision: the code will start, then fail on missing columns. So
   compare `SELECT version_num FROM alembic_version` with the head in
   wi_common/db/migrations/versions. If it is behind, apply the missing
   migrations the usual way (the migration section of
   docs/security/ACCESS_LOG.md and the deploy procedure).
4. Bring the services back, then run the smoke tests:
   `SMOKE_EXPECTED_COMMIT=<live sha> python -m pytest smoke -q`.
5. Add a line to docs/security/ACCESS_LOG.md: when, which backup, why.

Anything written after the backup was taken is lost. Gmail and Calendar
come back on their own with the next sync, which catches up the last 3
days (`INGESTION_GMAIL_CATCHUP_DAYS`).

## Test it

An untested backup is a guess. Once a quarter, restore the newest backup
into a new throwaway Railway service, check `alembic_version` and a row
count or two, then delete the service. Record the date here.

| Date | Backup restored | Result |
|---|---|---|
| - | - | never tested |
