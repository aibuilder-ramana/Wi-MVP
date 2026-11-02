# Nudges Phase 2.a: deadline suggestions - rollout notes

Wi reads a just-ingested Gmail message, and if it states one explicit due date asks the user
"want a reminder?". A yes creates a private one-time reminder the day before (9 AM), or that
evening if the day-before slot has passed. Design and plan: the published "Wi Deadline Nudges"
page. Code: `wi_nudges/deadlines/`.

## Before turning anything on

1. Run the migration first (revision `b7d3f1a9c2e4`, after `c9a4e7f21d38`): `deadline_suggestions` and
   `deadline_intake_stats`. It is additive; `alembic downgrade c9a4e7f21d38` drops both. Run it BEFORE the
   worker or the WhatsApp webhook is deployed: delivery-status handling now looks a message id up in
   `deadline_suggestions` (in a savepoint, so a missing table only logs a warning).
2. Confirm in production: the deployed producer and nudges worker include the Kafka ingestion
   and PR #50; consumer lag for group `wi_nudges` is near zero; `ingestion-events-dlq` is empty
   or understood; the worker can read S3; the ingestion pipeline's own OpenAI key works (no document, no event).
3. **The worker needs a real model configured**: `LLM_PROVIDER` (`openai` or `anthropic`), `LLM_MODEL`, and
   that provider's API key. The default `offline` provider is refused. If deadlines are on and this is
   wrong, the deadline consumer does NOT start (its events stay unread rather than being lost), a
   CRITICAL line `deadline consumer NOT started: ...` is logged at start and
   `deadline extraction cannot run: ...` every 10 minutes, and reminder delivery in the same process is
   unaffected. Alert on those two log lines.
4. This change also fixes the shared Kafka consumer loop (`wi_data_access/event_log.py`): a failed message
   used to be skipped on retry because the partition was never rewound; it now seeks back to the failed
   offset, so no later offset is processed or committed until it succeeds or reaches the DLQ. wi_personfinder
   and wi_rag use the same loop and are affected the same way (for the better).
5. Submit the Meta template `wi_deadline_suggestion_v1` (see the design page). Until approved,
   questions go out as plain text inside the 24-hour window and otherwise wait.

## Flags (all default off; `nudges_*` live in `FeatureFlags`)

| Flag | Meaning |
| --- | --- |
| `nudges_plumbing_enabled` | master switch, already on in production |
| `nudges_ingestion_consumer_enabled` | the Kafka consumer loop in the nudges worker |
| `nudges_deadlines_enabled` | scan and store; with the allowlist below |
| `nudges_deadlines_phone_allowlist` | who is scanned. **Empty means nobody.** |
| `nudges_deadlines_send_enabled` | off = shadow mode: detect and store, never message |

Config (`NUDGES_*`): `DEADLINE_SUGGESTION_TTL_HOURS` (24), `DEADLINE_DAILY_CAP` (1),
`DEADLINE_SEND_START_HOUR`/`END_HOUR` (8/21), `DEADLINE_EXTRACTOR_TIMEOUT_SECONDS` (20),
`DEADLINE_TEMPLATES_APPROVED` (false) and `TEMPLATE_DEADLINE_SUGGESTION` (`wi_deadline_suggestion_v1`).

## Order

1. **Shadow** (1 week): `nudges_deadlines_enabled` + allowlist on, `..._send_enabled` off.
   Review what would have been asked (below). Keep tuning while precision is under 80%.
2. **Live on the allowlist**: turn `nudges_deadlines_send_enabled` on. Go live at 90% or better.
3. **Template**: when Meta approves, set `NUDGES_DEADLINE_TEMPLATES_APPROVED=true`.
4. **Widen** at 95% or better with no duplicate send and no privacy leak. Acceptance rate is
   tracked but is not a gate.

Kill switch: turn `nudges_deadlines_enabled` off (or `nudges_deadlines_send_enabled` to keep detecting).
No new email is scanned and no new question is sent. Housekeeping for questions already asked keeps
running: delivery-status reconciliation, replies, the 24-hour expiry, and cleanup. Reminders already
created keep firing.

## Reviewing the shadow week (read-only)

```sql
-- what would have been asked, newest first
SELECT created_at, sender_domain, kind, action, amount_text, due_date, remind_at, confidence, evidence
FROM deadline_suggestions WHERE status = 'PENDING' ORDER BY created_at DESC;

-- what was held back and why
SELECT status, suppressed_reason, last_error_code, count(*) FROM deadline_suggestions GROUP BY 1, 2, 3;
```

`python -m wi_nudges.metrics --hours 24` also reports `deadline_funnel` (what became of every email
read: `no_keywords`, `no_deadline`, `rejected:*`, `already_handled`, `same_deadline`, `low_confidence`,
`stored`, and `extract_failed:config|timeout|provider|malformed`), suggestion counts by status,
suppressions by reason, and questions asked in the window whose delivery outcome is unknown (never resent).
A non-zero `extract_failed:*` means emails are being retried and then dead-lettered: look at the DLQ.

What is stored: the supporting quote, amount and account for the Details reply (never the email body).
Rows are deleted 90 days after the due date, except an accepted suggestion whose reminder still exists:
its quote, amount and account are scrubbed but the sender and received date stay so "why did you remind
me?" keeps working.
