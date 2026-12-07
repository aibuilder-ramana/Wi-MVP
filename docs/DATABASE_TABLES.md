# Wi's Postgres tables

Every table in the production database (41 after the schema cleanup batch), grouped by the feature that
uses them together. For each table: what it is for, who writes and reads
it, and an example of it in use. The last section lists the tables that
look unnecessary today and how to confirm before removing one.

Facts here come from the code on `main` (2026-11-26): the models in
`wi_common/db/models/`, LangGraph's own tables, and a search for every place
each table is written or read. Feature flags are production's.

**Contents**
1. [Accounts and sign-in](#1-accounts-and-sign-in) (5)
2. [Connected accounts](#2-connected-accounts) (2)
3. [Email and calendar ingestion](#3-email-and-calendar-ingestion) (3)
4. [WhatsApp conversations](#4-whatsapp-conversations) (7)
5. [Reminders (Nudges)](#5-reminders-nudges) (9)
6. [Suggestions found in email](#6-suggestions-found-in-email) (3)
7. [Topic counts for answers](#7-topic-counts-for-answers) (2)
8. [Circle (who knows about what)](#8-circle-who-knows-about-what) (6)
9. [Wi Expert](#9-wi-expert) (1)
10. [LLM cost](#10-llm-cost) (2)
11. [Schema version](#11-schema-version) (1)
12. [Which tables look unnecessary](#12-which-tables-look-unnecessary)

---

## 1. Accounts and sign-in

| Table | What it is for | Written by | Read by |
|---|---|---|---|
| `users` | One row per Wi account: phone number, name, time zone, location (area, city, country only - never a street or house number), LinkedIn profile, preferences, when sessions were revoked | wi-web-service (sign-up, settings), wi-super-root (WhatsApp onboarding, LinkedIn, location) | Every service. Almost every other table points at it, and deleting a user cascades to their rows |
| `auth_login_codes` | The live 6-digit WhatsApp login code per phone, stored as an HMAC. 5-minute life, 5 tries | wi-web-service (`auth/otp.py`) | wi-web-service |
| `auth_used_tokens` | One-time link tokens already used (stored as HMACs), so a link works only once | wi-web-service (`auth/store.py`) | wi-web-service |
| `auth_rate_limits` | Login attempt counters per phone and per IP (HMAC keys), shared by every replica | wi-web-service (`auth/rate_limit.py`) | wi-web-service |
| `waitlist_entries` | People who asked to join while sign-ups were closed | wi-web-service (`api/waitlist.py`) | wi-web-service |

**Example: signing in on the website**
1. You enter your phone. `auth_rate_limits` is checked and incremented.
2. A random code is sent on WhatsApp, and its HMAC goes into `auth_login_codes`.
3. You type the code. It's checked against `auth_login_codes`, and that row is deleted.
4. Your `users` row is loaded, and a session cookie is issued.

---

## 2. Connected accounts

| Table | What it is for | Written by | Read by |
|---|---|---|---|
| `google_connections` | Each connected Google account: the encrypted refresh token, granted scopes and status (`ACTIVE` / `REAUTH_REQUIRED`) | wi-web-service (OAuth callback) | wi-ingestion (sync), wi-super-root (Gmail and Calendar tools), wi-nudges-worker, account deletion |
| `swiggy_connections` | The connected Swiggy account's encrypted tokens | wi-web-service (Swiggy OAuth) | wi-super-root (`swiggy_tool`) |

**Example:** you ask Wi on WhatsApp "what's on my calendar tomorrow". The Calendar tool loads your `google_connections` row, decrypts the refresh token, gets an access token, and calls Google.

---

## 3. Email and calendar ingestion

These tables keep each new email or event processed **once, in order, and never lost**, without storing email text in Postgres.

| Table | What it is for | Written by | Read by |
|---|---|---|---|
| `connector_sync_state` | **Where to resume.** One row per mailbox or calendar: Gmail `historyId` or Calendar `syncToken`, plus the push-watch channel and its expiry | wi-ingestion | wi-ingestion, wi-nudges (whether the mailbox is synced) |
| `ingestion_documents` | **Stops duplicates.** Identity record per email or event: ids, receive time, content hash and the knowledge-graph episode id. **No email content** | wi-ingestion | wi-ingestion, wi-nudges, wi_rag |
| `ingestion_events` | **Stops lost items: the outbox.** A new or changed email or event is written here with its document, in one transaction. The relay sends it to Kafka and deletes the row once Kafka confirms, so only unsent items are ever here | wi-ingestion | wi-ingestion (outbox relay) |

What each sync run did is a metric (`wi.sync.runs`, which drives the *Syncs failing* alert), per-item counts (`wi.sync.items`) and a "sync finished" log line, not a table. Cancelling a running sync (on disconnect or account deletion) is handled in memory by wi-ingestion.

**Example: a new email arrives**
1. Gmail pushes a notification. wi-ingestion reads `connector_sync_state` to find where it left off and fetches only the new mail.
2. For each email it writes `ingestion_documents` (ids and hash) and `ingestion_events` (the content), in one transaction. An email it has already seen, unchanged, is skipped here.
3. The relay sends each `ingestion_events` row to Kafka and deletes it once Kafka confirms. If wi-ingestion crashes in between, the row is still there and is sent again: nothing is lost.
4. Consumers read the event from Kafka: wi-nudges looks for due dates, personfinder for people, and the knowledge graph builds an episode.
5. `connector_sync_state` gets the new `historyId`.

---

## 4. WhatsApp conversations

| Table | What it is for | Written by | Read by |
|---|---|---|---|
| `checkpoints`, `checkpoint_blobs`, `checkpoint_writes` | LangGraph's memory of each conversation: the messages, tool calls and results per thread. Older than 30 days becomes a short summary (chat retention) | wi-super-root (the agent) | wi-super-root |
| `checkpoint_migrations` | LangGraph's own schema version for the three tables above | LangGraph | LangGraph |
| `inbound_messages` | Every WhatsApp message received (by Meta message id) and whether it's done, so Meta's re-sends are never answered twice | wi-super-root (`meta_webhook.py`) | wi-super-root |
| `user_preferences` | How you want Wi to treat you (preferences.md): "Reply in Hindi", "Keep it short", "Vegetarian". One row per preference, sent with every message. Only from what you tell Wi. Kept until you delete it or your account | wi-super-root (`remember` / `forget` tools) | wi-super-root (every turn's prompt, `about_me`) |
| `user_memories` | Long-term facts Wi remembers about your life (memory.md): "Daughter Anya is 7". Sent only when they match the message. Only from what you tell Wi, never from email or calendar. A change keeps the old version as history (`valid_to`, `superseded_by`); each row names the message or import it came from (`source_ref`); "forget" deletes it and its history. Kept until you delete it or your account | wi-super-root (`remember` / `forget` tools) | wi-super-root (matching messages' prompts, `about_me`) |
| `pending_agent_actions` | A drafted action waiting for your YES: an email to send, an event to create, a reminder suggestion, memories to forget. Deleted a day after it expires | wi-super-root, wi-nudges | wi-super-root, wi-nudges |
| `query_events` | One row per WhatsApp answer: status and how long it took. The message preview is blanked after 30 days | wi-super-root (`pipeline.py`) | Debugging and metrics |

**Example: "send Priya an email saying I'm running late"**
1. The webhook records the message in `inbound_messages`.
2. The agent loads the conversation from `checkpoints`, drafts the email, and stores it in `pending_agent_actions`. Wi asks "Send it? YES / NO".
3. You reply YES. A new `inbound_messages` row; the agent reads the pending action, sends the email, and marks it done.
4. `checkpoints` saves the new state, and `query_events` records each turn's status and time.

---

## 5. Reminders (Nudges)

| Table | What it is for | Written by | Read by |
|---|---|---|---|
| `nudge_preferences` | Per user: opted in or out, privacy mode, the last time they messaged Wi (WhatsApp's 24-hour window) | wi-super-root, wi-nudges | wi-nudges |
| `nudges` | A reminder: title, one-off or repeating, time zone | wi-super-root (agent tools), wi-nudges | wi-nudges, wi-super-root |
| `nudge_occurrences` | Each time a reminder is due: when, state (scheduled, sent, done, snoozed…), with a lease so only one worker sends it | wi-nudges | wi-nudges |
| `nudge_operations` | Idempotency: the same message or tap applying the same command twice returns the first result | wi-nudges, wi-super-root | same |
| `nudge_delivery_attempts` | Each WhatsApp send of a reminder: template, message id, error, retryable | wi-nudges | wi-nudges, metrics |
| `nudge_status_events` | Failed-delivery reports from Meta, stored before they're applied so none is lost | wi-super-root (webhook) | wi-nudges |
| `nudge_audit_events` | Every state change (ids and states only, never the reminder text) | wi-nudges | Debugging, metrics |
| `nudge_list_snapshots` | What "cancel 3" refers to: the numbered list Wi last showed you | wi-nudges | wi-nudges |
| `nudge_runtime_flags` | Operational switches such as `delivery_paused`, read every poll | Operators | wi-nudges |

**Example: "remind me to call Mom at 6pm"**
1. The agent creates a `nudges` row and its first `nudge_occurrences` row, due at 6pm in your time zone.
2. At 6pm wi-nudges-worker claims the occurrence (lease), checks `nudge_runtime_flags` and `nudge_preferences`, and sends it. It logs `nudge_delivery_attempts` and `nudge_audit_events`.
3. If Meta reports a failure, `nudge_status_events` stores it, and the occurrence is marked "not delivered" and mentioned to you next time.
4. You tap **Done**. `nudge_operations` makes a double tap harmless, and the occurrence closes.

---

## 6. Suggestions found in email

| Table | What it is for | Written by | Read by |
|---|---|---|---|
| `deadline_suggestions` | A due date or promise Wi found in an email, and the one question it asks ("want a reminder?"). Holds a short quote and the sender, never the email body | wi-nudges (from Kafka events) | wi-nudges, wi-super-root (your YES / NO / Details) |
| `suggestion_preferences` | Per user and category: "don't suggest these again", and the one-time note that Wi reads sent mail | wi-nudges | wi-nudges |
| `deadline_intake_stats` | Per-day counts of what happened to each email checked (no deadline, stored, rejected…). Counts only | wi-nudges | Metrics |

**Example:** an email says "your bill of ₹1,240 is due on 30 Nov".
1. wi-nudges reads the event from Kafka, finds the date, and writes a `deadline_suggestions` row plus a `pending_agent_actions` row. It counts "stored" in `deadline_intake_stats`.
2. Wi asks you on WhatsApp.
3. You say YES, and a `nudges` reminder is created from the suggestion.

---

## 7. Topic counts for answers

| Table | What it is for | Written by | Read by |
|---|---|---|---|
| `topic_links` | Which topics each email or event is about, for answers like "how many emails about the school trip" | wi_rag ingestion consumer, **switched off in production** (`FEATURE_RAG_INGESTION_CONSUMER_ENABLED=false`), so nothing new is written | wi_rag |
| `topic_aliases` | Per-user synonyms ("PTA" = "parent teacher meeting") used when matching topics | **No code writes it** (only old scripts did) | wi_rag answers, Circle prompts |

**Example (when it was on):** an email about "Day Camp registration" was tagged with the topic *Day Camp*. "How many emails about camp this month?" then counted `topic_links` rows, with `topic_aliases` mapping "camp" to "Day Camp".

---

## 8. Circle (who knows about what)

The data behind the website's Circle page and the "people you might ask" WhatsApp carousel. Today it is filled by **demo seed scripts** (`wi_rag_testing/expertise_demo_data/scripts/`) for a template demo user, not from real users' mail.

| Table | What it is for | Written by | Read by |
|---|---|---|---|
| `expertise_persons` | People in the user's network (not Wi users), with relationship strength and circle (family, work…) | Seed scripts; the Circle page when you move someone; the synthetic-match step | Circle page, carousel |
| `expertise_topics` | The topic catalog ("Kafka", "Day Camp") a question is matched against | Seed scripts | Circle page, carousel |
| `expertise_source_objects` | Interaction records (an email or a message) used as evidence | Seed scripts | Circle (evidence quotes) |
| `expertise_claims` | "Person X recently did Y", with confidence | Seed scripts, synthetic match | Circle |
| `expertise_claim_evidence` | Links a claim to the exact message and quote backing it | Seed scripts | Circle (finalists only) |
| `expertise_person_topic_scores` | The precomputed score per person and topic that search ranks by | Seed scripts | Circle search, carousel |

**Example:** on WhatsApp a demo user asks "who do I know who's done a day camp?". The question is matched to `expertise_topics` *Day Camp*. People are ranked by `expertise_person_topic_scores` and `expertise_persons` (closeness), and the top picks get quotes from `expertise_claim_evidence` and `expertise_source_objects`. A carousel is sent.

---

## 9. Wi Expert

| Table | What it is for | Written by | Read by |
|---|---|---|---|
| `expert_recommendations` | One expert card sent on WhatsApp (demo): the 24-hour link token, the question, why this expert, mock payment | wi-super-root | wi-web-service (`/expert/...` page) |

**Example:** Wi sends a card "Ask Dr. Rao about visas". The link `/expert/<token>` loads this row and shows the expert and their digital twin's answer. "Pay" records the mock payment.

---

## 10. LLM cost

| Table | What it is for | Written by | Read by |
|---|---|---|---|
| `llm_daily_spend` | Total estimated LLM spend per UTC day. Calls are refused once it reaches the $5 daily budget | llm_gateway (`budget.py`), from every service | llm_gateway, Grafana |
| `llm_usage` | The same spend per day, user, feature and model | llm_gateway | Grafana (LLM usage dashboard) |

**Example:** each OpenAI call adds its cost to `llm_daily_spend` and `llm_usage` in one statement. The dashboard shows which feature costs the most, and the 80% alert fires from these numbers.

---

## 11. Schema version

| Table | What it is for |
|---|---|
| `alembic_version` | The migration the database is at. Every service checks it at start-up ("schema guard") and refuses to run against the wrong schema |

---

## 12. Which tables look unnecessary

**Removals ship together.** Every table or column removal goes into one
batch: one migration, one deploy, one access-log entry. The batch lives on
branch `schema/drop-earliest-columns` (draft PR).

In the batch (draft PR #171, migration `a7d3e9f1c2b4`):
- `google_connections.earliest_gmail_at` and `earliest_calendar_at`: how far back mail had been
  imported. Unused since Wi answers from a live Gmail search and only ingests from the moment an
  account is connected. Removed with the wi_rag completeness check that read them.
- **Ingestion keeps 3 tables** (`connector_sync_state`, `ingestion_documents`, `ingestion_events`). Removed:
  - `ingestion_item_events`: never read; per-item counts are the `wi.sync.items` metric.
  - `sync_jobs`: the run outcome is the `wi.sync.runs` metric (the *Syncs failing* alert keeps
    working) and a log line; cancelling a running sync is in memory (`wi_connectors/core/running.py`).
  - `ingestion_event_failures`: dead since Kafka.
  - `ingestion_event_cursors`: the relay deletes each outbox row once Kafka confirms it. Tested
    against Postgres, including a crash mid-send: nothing is lost, at worst an event is sent twice.

Still to decide (below):

| Table | Why it looks unnecessary | Before removing |
|---|---|---|
| `topic_links` | Its only writer is switched off in production | Decide whether "how many emails about X" answers are coming back. If not, drop it with the wi_rag consumer code |
| `topic_aliases` | No code writes it; only read | If it's empty in production, the reads return nothing and it can go |
| `expertise_*` (6 tables) | Demo data only (seed scripts), not built from real users' mail | Keep while the Circle demo is shown. Remove together with the Circle page and carousel |
| `expert_recommendations` | Wi Expert is a demo (mock experts and payment) | Keep while the demo runs. Expired rows could be deleted |
| `swiggy_connections` | Swiggy is switched on but not working right now | Keep unless Swiggy is dropped |
| `waitlist_entries` | Only useful while sign-ups are invite-only | Keep while invite-only |

**Tables that grow and are never trimmed** (not unnecessary, but candidates for a retention sweep): `nudge_audit_events`, `inbound_messages`, `query_events` (previews are already blanked after 30 days).

**How to confirm a table is unused:** check its row count and when it was last written. Read-only, run by an engineer with approval, recorded in `docs/security/ACCESS_LOG.md`:

```sql
SELECT relname AS table, n_live_tup AS rows, n_tup_ins AS inserts_since_stats_reset,
       greatest(last_autovacuum, last_autoanalyze) AS last_maintenance
FROM pg_stat_user_tables ORDER BY relname;
```

A table with 0 rows, or with no inserts since the statistics were last reset, is a safe candidate. Remove it in a migration, together with its model and any code that still imports it.
