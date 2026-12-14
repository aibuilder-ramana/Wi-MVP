# Nudges Phase 2.b: commitments from sent email - rollout notes

Wi reads a just-ingested **sent** Gmail message, and if the user made one clear promise with a stated time
("I'll send the proposal by Friday") asks "want a reminder?". A yes creates a one-time reminder the day
before at 9 AM (or that evening if that slot has passed). Design: `docs/nudges/NUDGES_PHASE2.b_DESIGN.md`.
Code: `wi_consumers/wi_nudges/commitments/` (detection, date resolver, recipients, wording, queries); the
queue, sender, answers and expiry are shared with 2.a (`deadlines/`) through a `category` column.

## What changed in shared 2.a code (read this before deploying)

These apply to deadline questions too, as the design specifies:

- **One open question across everything.** A question (either type) is no longer sent while *any* other
  pending question exists for the user (an email draft, a reminder confirmation). Held as
  `another_question_open`; holding never uses the daily allowance.
- **Soonest due first** when several are eligible (was oldest first).
- **Gmail needs re-auth freezes suggestions** (held `source_needs_reauth`); **Gmail disconnected withdraws**
  unasked/open ones (`suppressed_reason = source_gone`).
- **"Don't suggest again"** is a third answer (typed, or a button once a template is approved) and works per
  category, for deadlines as well. `stop suggesting deadlines` / `suggest deadlines again` also work any time.
- **Bug fix in the planner:** after 8:30 PM, "now + 30 minutes" rolled past midnight and its clock time
  passed the "no later than 8:30 PM" test, so a late yes could schedule a reminder at 00:05. It now yields
  no reminder. Affects deadlines as well.

## Before turning anything on

1. **Migrate first** (revision `d4e8a1c6b2f9`, after `b7d3f1a9c2e4`): six additive columns on
   `deadline_suggestions` (`category` defaults to `deadline`, so existing rows are unchanged), one index and
   the new `suggestion_preferences` table. Run it BEFORE deploying the worker or the webhook: the model now
   selects these columns, so new code against the old table fails.
2. The worker already needs a real model for 2.a (`LLM_PROVIDER`, `LLM_MODEL`, API key) and
   `FEATURE_NUDGES_PLUMBING_ENABLED`. Nothing new to set for the model.
3. **Consent check.** Product/legal must confirm that a connected Google account plus the reminder opt-in is
   enough to suggest from *sent* mail (design section 8). If not, an explicit "suggest from my sent email"
   opt-in has to be added first. Do not widen beyond the allowlist until this is answered.
4. **Evaluation before the shadow week.** Run the labelled sample against the live model (design section 13).
   The synthetic sample used during build is in the PR description; a larger set from consenting internal
   accounts is still to be assembled (milestone C0).
5. **Meta templates (yours to submit; approval is outside our control).** Until approved, commitment
   questions go out as plain text inside the 24-hour window and otherwise wait.

   `wi_commitment_suggestion_v1` (UTILITY, English). Body:
   `Wi here. On {{1}} you emailed {{2}}: {{3}} Want a reminder {{4}}? Tap below, or reply YES or NO.`
   Examples: `Thu, Oct 29` / `Sarah Chen` / `“I'll send the proposal by Monday.”` / `on Sunday, November 1 at 9:00 AM`.
   Quick replies: `Yes, remind me`, `No thanks`, `Don't suggest again` (in this order).

   `wi_commitment_generic_v1` (UTILITY, English), used when the text looks like money or health. Body:
   `Wi here. An email you sent says you'd do something by {{1}}. Want a reminder {{2}}? Tap below, or reply YES or NO.`
   Examples: `Monday, November 2` / `on Sunday, November 1 at 9:00 AM`. Same three quick replies.

   After approval set `NUDGES_COMMITMENT_TEMPLATES_APPROVED=true` (one switch for both).

## Railway steps

Same procedure as 2.a (migrations are applied by hand in the dashboard Query box):
`docs/nudges/migrations/nudges-phase2b-migration-up.sql` (re-runnable, no BEGIN/COMMIT) and
`docs/nudges/migrations/nudges-phase2b-migration-down.sql`.

1. **Migrate.** Railway -> `Postgres` -> Data -> Query: paste and run the up file. Check
   `SELECT version_num FROM alembic_version;` -> `d4e8a1c6b2f9` and
   `SELECT count(*) FROM information_schema.columns WHERE table_name='deadline_suggestions' AND column_name IN ('category','counterparty_display','counterparty_address','due_expression','subject','date_assumption','sensitive');` -> `7`.
2. **Deploy** `wi-nudges-worker` (detection, sending, sweeps) and `wi-super-root` (the webhook that routes the
   typed answers). With the commitment flags off the new code does nothing visible; the shared changes above
   take effect for deadlines on deploy.
3. **Shadow week.** On `wi-nudges-worker` set `FEATURE_NUDGES_COMMITMENTS_ENABLED=true` and
   `FEATURE_NUDGES_ALLOWLIST` (comma-separated numbers, shared with reminders and deadlines; **empty = nobody**;
   never use `${{ }}` references in it). Leave `FEATURE_NUDGES_COMMITMENTS_SEND_ENABLED` unset.
4. **Go live** on the allowlist: `FEATURE_NUDGES_COMMITMENTS_SEND_ENABLED=true`.
5. **Roll back:** `FEATURE_NUDGES_COMMITMENTS_ENABLED=false` (instant stop; reminders already created keep firing).

## Flags and config

| Flag | Meaning |
| --- | --- |
| `nudges_commitments_enabled` | scan sent mail and store suggestions; with the allowlist below |
| `nudges_allowlist` | the one list of numbers that get any Nudges feature (shared). **Empty means nobody.** |
| `nudges_commitments_send_enabled` | off = shadow mode: detect and store, never message |

Config (`NUDGES_*`): `COMMITMENT_DAILY_CAP` (1, per type), `COMMITMENT_MAX_AGE_DAYS` (3),
`COMMITMENT_HORIZON_DAYS` (45), `COMMITMENT_TEMPLATES_APPROVED` (false),
`TEMPLATE_COMMITMENT_SUGGESTION` (`wi_commitment_suggestion_v1`), `TEMPLATE_COMMITMENT_GENERIC` (`wi_commitment_generic_v1`).
Send hours, conversation gap, time-zone caution, expiry and retries are the shared `NUDGES_DEADLINE_*` settings.

## Gates for widening (design section 14)

Hand-reviewed precision (a real first-person promise): **80%** to keep running shadow, **90%** to send to the
allowlist, **95% for two consecutive weeks** to widen; date correctness among true promises **95%** before
anyone beyond the allowlist. Any one of these pauses visible delivery until fixed: wrong actor, a conditional or
hedged statement surfaced, an unsupported or ambiguous date surfaced, a duplicate, a pre-feature (historical)
suggestion, a reminder created without a yes, a yes with no confirmation, a question during an active
conversation, cross-user access. Recall is measured, not a gate.

## Reviewing the shadow week (read-only)

```sql
-- what would have been asked, soonest due first (names and quotes appear here: it is the user's own sent mail)
SELECT created_at, counterparty_display, due_expression, date_assumption, due_date, remind_at, sensitive, evidence
FROM deadline_suggestions WHERE category = 'commitment' AND status = 'PENDING' ORDER BY due_date;

-- what was held back and why
SELECT status, suppressed_reason, last_error_code, count(*) FROM deadline_suggestions
WHERE category = 'commitment' GROUP BY 1, 2, 3;

-- the funnel: every sent message read and what became of it (outcomes are prefixed cm:)
SELECT outcome, sum(count) FROM deadline_intake_stats WHERE outcome LIKE 'cm:%' AND day >= current_date - 7 GROUP BY 1 ORDER BY 2 DESC;
```

Outcomes: `no_commitment_cue` (free prefilter), `no_commitment`, `rejected:<reason>` (`not_my_promise`, `request`,
`conditional`, `hedged`, `already_done`, `low_confidence`, `evidence_not_found`, `in_forwarded_text`, `quoted_line`,
`auto_reply`, `no_first_person`, `bad_due_expression`, `vague_date`, `ambiguous_date`, `unresolvable_date`,
`date_disagreement`, `out_of_range`, `multiple_commitments`), `same_commitment`, `possible_source_update`,
`declined_before`, `already_tracked`, `no_time_left`, `stored`, `extract_failed:*`, `self_only`, `before_discovery`,
`too_old`, `no_timezone`. `rejected:ambiguous_date`/`vague_date` rates show how often period phrases or weekdays
are being dropped; the period phrases (`this week`, `next week`, `in a few days`) are tracked by
`date_assumption` and can be switched off by editing the list in `commitments/when.py`.

What is stored: the recipient's display name and address, the user's own sentence (max 300 characters), the
subject, the thread id; never the email body. Declined and suppressed rows go 30 days after the decision, others
90 days after the due date; an accepted suggestion keeps its recipient and sent date for "why did you remind me?"
and scrubs the quote and subject. Logs carry ids and outcomes only.

## Not built (decided or deferred)

- Event prep (no Calendar source), inbox "waiting on a reply", auto-create, completion detection (Phase 3).
- Writing the question into the agent's conversation history, and the in-flight-turn lease. The 4-minute gap
  after the user's last message is live; the history write needs a super-root internal endpoint and is
  hardening, not a gate. Typed yes/no routing does not depend on it.
- A medium-confidence promise is counted (`rejected:low_confidence`) but not stored for review.
- A global one-per-day ledger across all types (you chose one per type per day).
