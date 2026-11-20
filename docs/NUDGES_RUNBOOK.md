# Nudges Phase 1 — deploy and operations runbook

Design: [NUDGES_PHASE1_DESIGN.md](NUDGES_PHASE1_DESIGN.md). Code: `wi_consumers/wi_nudges/` (logic + worker),
`wi_super_root/agent/tools/nudges_tool.py` (agent tool), `wi_super_root/agent/meta_webhook.py` (taps,
statuses, durable dedupe).

Everything below that touches Railway, Meta or secrets is a step for a person with access — none of it
is automated by the repo.

## 1. Launch gates (Milestone 0)

Do these first; the first two take Meta time, so start them immediately.

**Submit two WhatsApp message templates** (WhatsApp Manager → Message templates). Category **Utility**,
language English. Quick-reply button payloads are set per send, so only the button *labels* are fixed here.

| Name | Body | Buttons (quick reply) |
|---|---|---|
| `wi_nudge_todo_v1` | `Reminder: {{1}}` (example value: `call Mom`) | Done · Snooze · Ask Wi |
| `wi_nudge_event_v1` | `Heads up: {{1}}` (example value: `dentist at 3pm`) | Got it · Snooze · Ask Wi |

Until both are **approved**, leave `NUDGES_TEMPLATES_APPROVED=false`: a reminder due *outside* the 24-hour
window is then flagged not-delivered (and disclosed to the user) instead of attempted. Reminders inside the
window use free-form buttons and don't need templates.

**Verify against real Meta traffic** (use a test number, `FEATURE_NUDGES_ALLOWLIST` set to it):
1. Tap a *template* button: confirm the webhook delivers `type: "button"` with `button.payload` equal to the
   `nudge:<action>:<occurrence-id>` string we sent. (Meta's docs and third-party docs disagree on this; if
   `payload` is missing and only `text` arrives, `inbound.normalize_tap` must change.)
2. Tap a *session* reply button: `interactive.button_reply.id` carries the same string.
3. Confirm `statuses` events (`sent`/`delivered`/`read`/`failed`) arrive at the same webhook URL — the app's
   `messages` webhook field covers them, but this was never exercised before Nudges.
4. Check billing/category treatment of an in-window utility template in your Meta billing view (public sources
   disagree about whether it is charged).
5. Capture one real payload of each kind as a test fixture (`wi_super_root/tests/test_inbound.py`).

## 2. Deploy order (dark first)

1. **Deploy `wi-super-root` dark** - with none of the `FEATURE_NUDGES_*` variables set. This is a behaviour-neutral
   build for every user (see section 3), so it is safe before the migration: nothing touches the new tables.
   Verify normal traffic is unchanged and `inbound_messages` does not exist yet / stays empty.
2. **Run the migration** (revision `c3e5a7b9d104`, ten new tables). Alembic reads the **synchronous** URL
   `DATABASE_URL_SYNC` (not `DATABASE_URL`), so set both when running it by hand - without it Alembic quietly
   falls back to the local default database:
   ```bash
   cd wi_connectors
   DATABASE_URL_SYNC="postgresql+psycopg2://USER:PASSWORD@HOST:5432/DBNAME" alembic upgrade head
   ```
   On Railway the internal database host is not reachable from your laptop; apply the reviewed SQL instead
   (`alembic upgrade 1f6be6daa45d:c3e5a7b9d104 --sql`, one transaction) as
   [NUDGES_PRODUCTION_ROLLOUT.md](NUDGES_PRODUCTION_ROLLOUT.md) does. Nothing reads the new tables until the
   plumbing is on.

   **If the tables already exist** (they were applied by hand for the first production test - see the rollout
   log), do NOT run the migration: it would fail on `CREATE TABLE`. Once the migrations before it are applied,
   record this one instead:
   `UPDATE alembic_version SET version_num='c3e5a7b9d104' WHERE version_num='1f6be6daa45d';`
3. **Create the worker service** (Railway -> New service from the same repo):
   - Dockerfile path `wi_consumers/wi_nudges/Dockerfile`, build context = repo root (same convention as the other services).
   - Start command `python -m wi_nudges.worker` (the image's default CMD).
   - Env: `DATABASE_URL` (same as the other services), `META_WHATSAPP_ACCESS_TOKEN`,
     `META_WHATSAPP_PHONE_NUMBER_ID`, `FEATURE_NUDGES_DELIVERY_ENABLED=true`,
     `NUDGES_TEMPLATES_APPROVED=false` (until templates are approved), optional `LOG_LEVEL`, optional
     `NUDGES_SEND_CONCURRENCY` (sends in flight at once; default 8) and `NUDGES_POLL_INTERVAL_SECONDS` (default 20).
   - It must be an always-on service, not a Cron job: Railway Cron's minimum interval is 5 minutes with drift.
4. **Turn the plumbing on** (`FEATURE_NUDGES_PLUMBING_ENABLED=true`) and watch normal traffic: messages now
   appear in `inbound_messages`, statuses are handled. Nobody can create a reminder yet.
5. **Enable creation for yourself**: set `FEATURE_NUDGES_ALLOWLIST=<your number>` and
   `FEATURE_NUDGES_ENABLED=true` in one command. Then try, on WhatsApp:
   - "remind me in 2 minutes to test this" -> first use asks for your time zone (unless Calendar supplies one) and
     for permission to message you, then confirms the exact time.
   - When it fires: tap **Snooze**, **Done**; try "what reminders do I have", "cancel 1", "undo".
6. Widen the allowlist (or empty it to allow every agent-enabled number) once happy.

## 3. Switches

Three independent switches. With the first off (the default) the webhook, pipeline and agent run exactly as
they did before Nudges existed - for every user. A test (`wi_super_root/tests/test_nudges_flags.py`) fingerprints
the original prompts and tool list to keep that true.

| Switch | Effect | Where |
|---|---|---|
| `FEATURE_NUDGES_PLUMBING_ENABLED` | **Master switch** for everything shared that Nudges adds: durable inbound-message dedupe, delivery-status handling, 24h-window tracking and failed-delivery disclosure, nudge button taps, and reminder questions in the email/calendar "yes" arbitration. Off = none of it runs and the new tables are never touched. | `wi-super-root` env |
| `FEATURE_NUDGES_ALLOWLIST` | The **one** list of numbers (comma-separated) that get Nudges: reminders, deadline suggestions, promise suggestions. **Empty means nobody.** Set it on `wi-super-root` and `wi-nudges-worker`. | both services' env |
| `FEATURE_NUDGES_ENABLED` | Lets listed numbers **create** reminders. Only a listed number is given the `manage_nudges` tool and its prompt; everyone else talks to the unchanged agent. Needs the plumbing on. Does not stop delivery of existing reminders or button taps. | `wi-super-root` env |
| `FEATURE_NUDGES_DELIVERY_ENABLED=false` | Worker claims and sends nothing; nothing is dropped. | worker env (needs a redeploy) |
| `nudge_runtime_flags` row `delivery_paused = true` | Same pause, takes effect on the next poll (seconds) with no redeploy. | SQL below |

Pause / resume in an incident:

```sql
INSERT INTO nudge_runtime_flags (key, bool_value) VALUES ('delivery_paused', true)
ON CONFLICT (key) DO UPDATE SET bool_value = true, updated_at = now();   -- pause
UPDATE nudge_runtime_flags SET bool_value = false, updated_at = now() WHERE key = 'delivery_paused';  -- resume
```

On resume, overdue reminders are sent once, labelled with their original due time — nothing is silently dropped.

## 4. Watching it

- Worker logs a heartbeat every minute: `claimed / sent / retried / not_delivered / reaped / max_lag_seconds`.
  It logs a **WARNING** "nudge delivery is running late" if a reminder fires more than 60 s after it was due.
  Alert on that warning and on a missing heartbeat for 2+ minutes.
- `python -m wi_nudges.metrics --hours 24` prints counts (created, fired, done, acknowledged, snoozed…), delivery
  attempts by channel/state, WhatsApp statuses, current state totals, overdue-unsent backlog, undisclosed
  failures and p50/p95 fire lag. Ids and counts only — never reminder text.
- Every state change is in `nudge_audit_events`.

## 5. How failures behave

| Situation | What happens |
|---|---|
| Worker crashes before a send starts | Lease expires → reaper requeues → sent once. |
| Worker crashes / times out *after* a send started | Never resent automatically. Flagged `not_delivered` (reason `unknown`) and disclosed on the user's next message. Watch the rate of `unknown`. |
| Meta rejects with a transient error | Retries after 1 min, 5 min, 15 min, then flagged not delivered. |
| Meta rejects permanently / no approved template outside the window / no phone | Flagged not delivered immediately; reminder stays open. |
| Meta later reports `failed` for an accepted message | Flagged not delivered and disclosed (unless it was already delivered). |
| User sent "stop messaging me" | Nothing is sent; reminders stay open and listed. "turn reminders back on" re-enables. |
| Webhook redelivered after a restart | `inbound_messages` + `nudge_operations` make it a no-op / replay the stored reply. |
| A button tap hits a transient error | Retried (0.5 s, then 2 s) - it is transactional and idempotent. If it still fails the user gets "I couldn't do that just now - please tap the button again" and the inbound message is marked `FAILED`, so a redelivery is reprocessed instead of suppressed. |
| A `failed` delivery status can't be applied, or arrives before the worker has recorded the message id | Stored first in `nudge_status_events`; the worker re-applies it each pass until its attempt exists, then the reminder is flagged and disclosed. Unmatched rows (e.g. a failed ordinary chat message) are pruned after 3 days. `delivered`/`read` are cosmetic and not stored. |
| The database blips just after Meta accepted a send | The outcome write is retried (0.2 s, 1 s) so a delivered reminder is not later flagged "unknown". If it still fails, the wamid is logged at ERROR ("nudge send outcome could not be recorded") for manual reconciliation and the reaper flags it `unknown` after the lease. |
| 100 reminders due in the same minute | Sent concurrently (up to `NUDGES_SEND_CONCURRENCY`), and the worker goes straight back for the next batch while batches come back full instead of sleeping the poll interval. |

## 6. Local development and tests

```bash
# DB-backed tests need a DISPOSABLE Postgres (tables are truncated). The suite refuses any database whose
# name lacks test/scratch/tmp/disposable or whose host looks hosted (Railway, RDS, ...).
NUDGES_TEST_DATABASE_URL=postgresql+asyncpg://user@host:5432/scratch_db \
  pytest wi_nudges wi_meta wi_super_root          # 365 tests today
```

Counts depend on the command (as of this writing): `wi_nudges wi_meta wi_super_root` is 365 tests; adding
`wi_personfinder` and `wi_common` makes it 393. Without `NUDGES_TEST_DATABASE_URL` the database tests skip
(137 of the 365) and the pure-logic tests still run. The routing evals (`python3 -m wi_super_root.agent.evals`, cases `nudge_*` and
`calendar_wording_still_drafts_an_event`) need a real model key and the eval account; run them after any prompt or
tool-docstring change.

`alembic check` currently reports unrelated, pre-existing drift (short links, expertise indexes, defaults); the
Nudges tables are not among the differences, but it can't yet be used as a clean CI gate.

## 7. Firing with Google Cloud Tasks

Each reminder occurrence gets a Cloud Task due at its exact fire time. At that time, Google calls
`POST https://<wi-super-root>/internal/nudges/fire` with the occurrence id, signed with an OIDC token.
The worker no longer polls every few seconds. It only sweeps every `NUDGES_SWEEP_INTERVAL_SECONDS`
(default 5 minutes) for reminders more than `NUDGES_SWEEP_GRACE_SECONDS` (default 2 minutes) overdue,
which covers any task that could not be created.

- **Scheduling:** `wi_nudges/scheduling.py` hooks every committed change that sets a reminder's
  `next_fire_at` and creates its task (`wi_nudges/cloud_tasks.py`), wherever in the code the time was set.
- **Startup backfill:** in Cloud Tasks mode, the worker creates tasks for every reminder still to
  fire each time it starts. That covers reminders scheduled before the switch and any task that went
  missing. Task names make repeats harmless.
- **Firing:** `delivery.fire_occurrence` uses the same claim-once path as the worker. A task that is
  duplicated, stale (the reminder was moved, snoozed or done) or racing the sweep sends nothing extra.
- **Google Cloud** (project `wi-connector-508319`):
  - queue `wi-nudges` in `europe-west1`: 5 attempts, backoff from 10 seconds to 5 minutes,
    at most 20 dispatches per second;
  - service account `wi-nudges-tasks`: can only create and delete tasks on that queue
    and sign its own OIDC tokens.
- **Variables** (wi-super-root and wi-nudges-worker): `NUDGES_CLOUD_TASKS_QUEUE`,
  `NUDGES_CLOUD_TASKS_FIRE_URL`, `NUDGES_CLOUD_TASKS_INVOKER`, `NUDGES_CLOUD_TASKS_CREDENTIALS`
  (the service account's JSON key, a secret). All four must be set, or nothing changes.
- **Watching it** (Grafana, Agent & Nudges dashboard):
  - `wi_nudges_schedules_total{outcome}`: tasks created. `failed` means the sweep sends those, up to 5 minutes late;
  - `wi_nudges_fires_total{outcome}`: what each task found;
  - lateness above 120 seconds raises the "Reminders running late" alert.
- **Rollback:** remove `NUDGES_CLOUD_TASKS_QUEUE` from both services and redeploy. The worker goes back
  to polling every 20 seconds, and tasks already queued find nothing due.
