# Wi Nudges — Phase 1 Design (final)

Date: 2026-10-29. Product source of truth: **Nudges Product Spec v1.2** (section numbers below refer to it).
This merges the original Phase 1 plan, the repo/platform review, and the Codex revision. Where the three disagreed, the choice and the reason are in §1.

Phase 1 is typed reminders only: create, list, modify, snooze, complete, cancel, undo, one-time and recurring, delivered over WhatsApp. Excluded: Gmail/Calendar discovery, automatic bill detection, "when free" timing, briefings, priority scoring, evidence-based completion, payments, bookings, drafted replies, relationship discovery.

---

## 1. Decisions

| Topic | Decision | Why |
|---|---|---|
| Shape | Standalone `wi_nudges` package plus one thin `manage_reminders` adapter in `wi_super_root/agent/tools/`, the same pattern as `personfinder_tool.py` | Matches existing structure; keeps nudge logic testable without the agent |
| Agent output | `ainvoke_agent` returns a structured `AgentReply`, built from **tool artifacts**. `manage_reminders` also uses `return_direct` so the model cannot reword confirmed times | `ainvoke_agent` returns only `result["messages"][-1].content` today ([graph.py](../../wi_super_root/agent/graph.py)), and `_send_chunked` sends text only. `return_direct` alone doesn't carry buttons. Spike in M1 (§4.1) |
| Tool contract | **Hybrid envelope**: typed `action` / `scope`, plus the user's own words in `request`, `when_text`, `target_text`. The model never produces timestamps | Avoids a second model hop and an LLM-invented date; the system prompt carries no date or timezone today |
| Parsing | `reading.py`: one narrow model call turns `when_text` into typed fields (duration, day, clock, part of day, repeat, end, zone, sure) - never a timestamp. `time_rules.py` places them with an injected `now` and verified timezone, applying every rule; a reading the model wasn't sure of is confirmed first. (Replaced the hand-written grammar + fallback, 2026-12-06.) | Every wording understood; the rules stay in code, testable |
| Timezone | Resolution order: (1) stored preference, (2) Calendar timezone, disclosed in the reply, (3) explicit timezone or place in the request, (4) ask once with buttons. Store the timezone **and its source**. Never infer from the phone number | `users` has no timezone column; non-Google users reach the agent |
| Confirmations | Extend `pending_agent_actions` with a kind registry (no table rename). Buttons carry an immutable `pending_action_id` and resolve directly; typed "yes" / "cancel it" go through the existing arbitration | One pending-action system, not two. Rename later if a third domain appears |
| Expiry | No change needed. `_resolve_pending` already filters expired rows ([_pending_actions.py:64](../wi_super_root/agent/tools/approvals/pending.py#L64)) | Corrects my earlier review, which misread the docstring |
| Idempotency | Two layers: durable `inbound_messages` (webhook) and `nudge_operations` (effects). Key = `user_id + inbound_message_id + operation_kind + command_key` (a hash of the normalised command; not an index, because parallel tool calls run in nondeterministic order) | In-memory `_already_processed` is lost on restart; a retry would create a second reminder |
| Versioning | `version` on each occurrence (compare-and-set and list staleness) and `series_version` on the nudge | Buttons act on occurrences; edits can act on a series |
| Button payloads | Carry **no version**. A tap is valid if the action is legal from the occurrence's current state; already-in-target-state is a no-op success | A strict version check would reject "Done" on the original message after the user snoozed it, which is wrong UX |
| Worker | Always-on Railway service: 15–30 s poll, `FOR UPDATE SKIP LOCKED`, lease, reaper | Railway Cron has a 5-minute minimum with drift, so a 9:00 reminder could arrive at 9:08 |
| Sending | Window-aware: free-form interactive buttons inside the 24 h window, approved templates outside it | A tap or any inbound message opens a new window |
| Send results | Typed: `Sent(wamid)`, `Rejected(code, retryable)`, `Unknown(reason)` | `_post` returns `None` for missing credentials and HTTP errors, and a timeout raises |
| Switches | `nudges_enabled_for(phone)` gates **creation** (allowlist, default off). A separate delivery switch pauses **sending** without dropping reminders | Rolling back a rollout must not silently abandon promised reminders |

---

## 2. Architecture

```
 WhatsApp user
   │ text / interactive tap / template tap                       ▲ buttons or text
   ▼                                                             │
 Meta webhook  (wi_super_root/whatsapp/webhook.py)             │
   1. durable dedupe  (inbound_messages)                         │
   2. statuses ───────────────► wi_nudges.delivery.apply_status  │
   3. pending disclosures (failed deliveries) sent first         │
   4. taps  nudge:* ──────────► wi_nudges.service.handle_tap ────┤
   5. text, "Ask Wi" ─► pipeline ─► agent ─► manage_reminders ──────┤
                                                │ artifact       │
                                                ▼                │
                                          AgentReply ─► pipeline sender
                                                (buttons atomic, text chunked)
 Postgres: nudges · nudge_occurrences · nudge_operations · nudge_delivery_attempts
           nudge_audit_events · nudge_list_snapshots · nudge_preferences
           inbound_messages · nudge_status_events · pending_agent_actions (+ nudge kinds)
                  ▲
 Worker (new always-on service): reap → claim due → render → send → record
                  └──────────────► Meta Graph API (session buttons / template)
```

Demo users branch off before the agent in [pipeline.py](../../wi_super_root/whatsapp/turns.py), so Nudges is unreachable from the demo flow. Keep that, and add a test.

---

## 3. Package layout

`wi_consumers/wi_nudges/` (in-process dependency of `wi_super_root`, plus the worker entrypoint)

| Module | Responsibility |
|---|---|
| `schemas.py` | `NudgeCommand`, `NudgeReply` (status, text, buttons, ids), enums |
| `service.py` | Public API: `handle_command`, `handle_tap`, `pending_disclosures`, `apply_status` |
| `commands.py` | Maps the tool envelope to service operations; owns scope and target resolution |
| `reading.py` | One narrow model call: the time phrase as checked, typed fields |
| `time_rules.py` | The rules that place a reading: defaults, which day, month end, past, quiet hours |
| `recurrence.py` | Purpose-built expander (not `dateutil.rrule`, which has no month-end policy) plus `zoneinfo`; next-occurrence computation; DST and short-month rules |
| `state_machine.py` | Pure transition table; no I/O |
| `repository.py` | All SQL; compare-and-set updates; claim and reap queries |
| `presentation.py` | Reply text, buttons, Private/Detailed rendering, template variable sanitizing |
| `delivery.py` | Channel choice, attempt records, outcome handling, status application |
| `worker.py` | Loop entrypoint: `python -m wi_nudges.worker` |

Elsewhere, following repo convention:
- Models: `wi_common/db/models/nudge.py`. Migrations: `wi_common/db/migrations/versions/`. Run migrations **before** deploying the webhook or worker.
- Flags: `wi_common/config/__init__.py`, mirroring `personfinder_enabled(_for)` with the `FEATURE_` env prefix.
- Adapter: `wi_super_root/agent/tools/reminders/reminders_tool.py`, registered in `ALL_TOOLS`.
- Worker deploy shape (same image as `wi_super_root` with a different start command, or its own Dockerfile) is an M0 decision. Either way it is a separate Railway service with its own Meta and DB environment variables.

---

## 4. Platform changes outside `wi_nudges`

### 4.1 Structured replies (graph.py, pipeline.py)

- New `wi_super_root/whatsapp/reply.py`: `OutboundMessage(text, buttons=[], atomic=False)` and `AgentReply(messages: list[OutboundMessage])`, with `AgentReply.from_text(str)`.
- `manage_reminders` is `@tool(response_format="content_and_artifact", return_direct=True)`. Content is a one-line summary; the artifact is the `NudgeReply`.
- `ainvoke_agent` collects artifacts from `ToolMessage`s **after the last `HumanMessage` of this turn** (the checkpointer keeps earlier turns), in order. If present they are sent verbatim and the model's prose is ignored. Otherwise the final model text is used. A message with two reminders yields two artifacts and two messages.
- The sender chunks text as today; a message with buttons is sent atomically with `send_reply_buttons`. Meta limits (3 buttons, button-title length, body length) are enforced in `presentation.py` and confirmed in M0.
- Update `evals.py` and any other `ainvoke_agent` caller for the new return type.
- **M1 spike (day one):** confirm on the installed `langgraph` / `langchain-core` (only floor-pinned in `wi_super_root/pyproject.toml`) that `return_direct` plus an artifact ends the run with the tool message last. If not, drop `return_direct` and let the artifact override the model's text.

### 4.2 Webhook (meta_webhook.py)

1. **Durable dedupe.** `inbound_messages(wamid PK, user_id, status RECEIVED|DONE, received_at, done_at)`, for every message type. `DONE` is dropped. `RECEIVED` older than 2 minutes is reprocessed, which recovers a crash mid-processing; the operation key (§6) keeps the effects single. Replaces `_already_processed`.
2. **Statuses.** Parse `value["statuses"]` into `StatusEvent(wamid, status, timestamp, error_code)` and hand it to `wi_nudges.delivery.apply_status`. An unknown wamid is ignored, not an error. Updates are monotonic: `sent < delivered < read`; a stale or duplicate event never moves a status backward.
3. **Taps.** Normalize both `type: "button"` (template quick reply: `button.payload`, `button.text`) and `type: "interactive"` → `button_reply.id` into one `InboundTap(payload, title)`. Meta's documentation and third-party docs disagree on `payload`, so the M0 fixture decides the parser.
   - Payload prefixes route directly, before the model: `social_yes:` / `social_no:` (existing) and `nudge:` → `handle_tap`.
   - Only `nudge:ask:<id>` reaches the conversation: it replies "What would you like to do with “…”?" and stores a one-item context snapshot so a follow-up like "move it to 5pm" resolves.
   - Taps are valid with the creation flag off, so existing reminders keep working.
   - Ownership check: the occurrence's `user_id` must equal the sender's user.
4. **Disclosure.** Before handling any inbound text or tap, send any undisclosed failed-delivery notice as its own message, then mark it disclosed (after the send succeeds).
5. **`message_id` into the graph config** (`config["configurable"]["inbound_message_id"]`) so the tool can build its operation key. It isn't passed today.
6. **`last_inbound_at`** updated on every inbound message or tap from an allowlisted number (not on statuses).

Payload format (target ≤128 chars): `nudge:<action>:<occurrence_id>[:<arg>]` with action in `done|ack|skip|snz|snzto|ask|undo`; confirmations are `nudge:cf:<pending_action_id>:y|n`. Template button payloads are set per send in the template `button` components, so each reminder carries its own occurrence id.

### 4.3 Meta client (wi_meta/client.py)

Keep every existing method and its `Optional[str]` return unchanged. Add:
- `SendResult = Sent(wamid) | Rejected(http_status, code, message, retryable) | Unknown(reason)`.
- `send_reply_buttons(to, body, buttons)` and `send_template(to, name, language, body_params, button_payloads)`, built on a private `_post_checked`:
  - missing credentials → `Rejected("not_configured", retryable=False)`
  - connect error (request never sent) → `Rejected(retryable=True)`
  - HTTP 5xx / 429 → `Rejected(retryable=True)`; other 4xx → `Rejected(retryable=False)`, with a code table filled from real failures
  - read timeout or connection reset after the request was written → `Unknown`
- The existing client is synchronous `httpx.post`; the worker calls it through `asyncio.to_thread` or an async variant, so one slow send never stalls the loop.

### 4.4 Pending actions (_pending_actions.py)

- Add a kind registry: `kind → (label, describe(payload))`. Register `send_email` and `create_event` (behaviour unchanged; `test_pending_actions.py` must still pass) plus `nudge_cancel`, `nudge_modify_series`, and `nudge_confirm_time`.
- Replace the hardcoded `_describe` else-branch, the `("send_email", ["create_event"])` call in `describe_single_pending_action`, and the two-label messages in `resolve_pending` with registry lookups. Include nudge kinds in the confirmation classifier's context.
- TTL for nudge confirmations: 30 minutes (proposed).
- A typed "yes" with an email draft **and** a nudge confirmation pending asks which one (existing AMBIGUOUS path). A button resolves its own `pending_action_id` regardless. If the target's `version` changed since the confirmation was created, return `conflict` and re-ask.

### 4.5 Flags

Three independent switches; with the first off, the system behaves exactly as it did before Nudges for everyone.

- `nudges_plumbing_enabled` (default False) - the **master switch** for every shared path Nudges adds: durable
  inbound dedupe, status handling, 24h-window tracking and disclosure, nudge taps, and reminder questions in the
  email/calendar arbitration (and the confirmation classifier's wording). Off, none of it runs and the new tables
  are never touched.
- `nudges_enabled` + `nudges_phone_allowlist` + `nudges_enabled_for(phone)` (default off; needs the plumbing): who may
  **create** reminders. Only an allowlisted number is served by the agent graph that has `manage_reminders` and its
  prompt text (`graph.get_agent_graph(include_nudges)`); everyone else gets the original agent, tool list and prompt.
- `nudges_delivery_enabled` (default True): read by the worker every cycle. Env gives the baseline; a DB override
  row is checked each poll so a pause takes effect in seconds without a redeploy. While paused nothing is claimed
  or sent, and nothing is dropped. On resume, reminders more than 2 hours overdue are sent once, labelled
  "(was due 9:00 AM)" (proposed).
- Global per-user opt-out lives in `nudge_preferences` and blocks every proactive send.

The creation flag does not stop delivery of existing reminders or their taps; only the plumbing switch does.

---

## 5. Tool contract

```python
manage_reminders(
    action: Literal["create", "list", "modify", "snooze", "complete", "cancel", "skip", "pause",
                    "resume", "undo", "settings", "confirm", "decline", "unknown"],
    request: str,                       # the user's message, verbatim
    title: str | None = None,           # create/modify: what to remind about, without the time
    kind: Literal["todo", "event"] = "todo",   # Done vs Got it
    when_text: str | None = None,       # "tomorrow at 3", "every Friday", never a timestamp
    target_text: str | None = None,     # "the dentist one", "3", "all of them"
    scope: Literal["occurrence", "series", "all", "unspecified"] = "unspecified",
)
```

Statuses: `completed`, `needs_clarification`, `needs_confirmation`, `listed`, `not_found`, `conflict`, `temporarily_unavailable`. The artifact is `{status, text, buttons[≤3], nudge_id?, occurrence_ids[], pending_action_id?}`.

Rules: reads `user_id`, `from_number`, `inbound_message_id` from `config["configurable"]`; gated by `nudges_enabled_for`; catches exceptions → `temporarily_unavailable`, so a save failure never yields "reminder set"; `settings` covers opt-out/opt-in, privacy mode, timezone. The envelope splits the earlier single `close` into `complete`, `cancel` and `skip` (different states and confirmation rules) and adds `snooze`, `pause`/`resume`, `undo`, `settings`, and `confirm`/`decline` (the user's *typed* yes/no to a question this tool asked - needed so typed answers resolve through the pending-action arbitration). `title` and `kind` were missing from the earlier envelope: a create needs the reminder's wording, and the kind decides Done vs Got it. Opt-in (§5.5): no reminder is scheduled for delivery before `opted_in_at` is recorded.

---

## 6. Data model

| Table | Key columns and constraints |
|---|---|
| `nudges` (series) | `id, user_id, title, kind (todo\|event), recurrence_rule?, recurrence_end?, tz, state (ACTIVE\|PAUSED\|ENDED), privacy_mode?, series_version` |
| `nudge_occurrences` | `id, nudge_id, user_id, due_at (UTC), due_local, tz, next_fire_at?, state, not_delivered, disclosed_at?, fire_count, version, previous_state, undo_until, fired_at, closed_at, closed_by, claimed_by?, lease_until?`. `UNIQUE(nudge_id, due_at)`; partial index on `next_fire_at` |
| `nudge_operations` | `user_id, inbound_message_id, operation_kind, command_key, result (JSON)`. **UNIQUE on all four.** Written in the same transaction as the effect; a duplicate returns the stored reply |
| `nudge_delivery_attempts` | `occurrence_id, attempt_no, channel (session\|template), template_name?, state (SENDING\|SENT\|REJECTED\|UNKNOWN), wamid? UNIQUE, error_code, retryable, status (sent\|delivered\|read\|failed), timestamps` |
| `nudge_audit_events` | append-only: `actor, event, before_state, after_state, operation_id, at` |
| `nudge_list_snapshots` | `user_id, items [{n, occurrence_id, version}], expires_at`. Also holds single-item "focus" context from Ask Wi |
| `nudge_preferences` | `user_id PK, opted_in_at, opted_out_at, timezone, timezone_source (stored\|calendar\|explicit\|asked), privacy_mode (default detailed), last_inbound_at` |
| `nudge_status_events` | `wamid, status ('failed'), error_code, occurred_at, received_at, applied_at`; `UNIQUE(wamid, status)`. A failed delivery status is stored **before** it is applied and re-applied by the worker until its attempt exists |
| `inbound_messages` | `wamid PK, status RECEIVED\|DONE\|FAILED, received_at, done_at` (§4.2) |

`next_fire_at` is when to notify next. `due_at` is the due date and never changes on snooze, which is how "snooze preserves the due date" holds. The worker only looks at `next_fire_at`.

---

## 7. State machine (spec §2.2–2.4)

| From | To | Trigger |
|---|---|---|
| SCHEDULED | OPEN | worker fires (success or failed delivery) |
| SCHEDULED | DONE / CANCELLED / PAUSED / SCHEDULED | user completes early / cancels / pauses / reschedules |
| OPEN | DONE | Done (todo), typed completion |
| OPEN | ACKNOWLEDGED | Got it (event). **Never counts as completion** |
| OPEN | SNOOZED | Snooze; `next_fire_at` moves, `due_at` doesn't |
| OPEN | MISSED | recurring only: the next occurrence fires |
| SCHEDULED / OPEN | CANCELLED (reason `skipped`) | Skip, recurring only: that occurrence closes and the series continues; distinct from Missed and Done (confirm the mapping against §2.4) |
| SNOOZED | OPEN | `next_fire_at` reached; re-notification counts toward the cap of 5 (proposed reading of §2.2) |
| MISSED | DONE | late "Done" on an old message (allowed) |
| DONE / ACK / CANCELLED | previous state | Undo within 24 h; no replay of old notifications. After 24 h, "reopen" sets OPEN silently |
| PAUSED | SCHEDULED or OPEN | resume; a due time already passed becomes OPEN with no notification |

- A fired reminder stays OPEN until the user acts. One notification per occurrence in Phase 1; user-requested repeats cap at 5.
- Recurring: one live future occurrence at a time; the next is inserted when the current one fires or closes (`UNIQUE(nudge_id, due_at)` makes it idempotent). Actions affect one occurrence unless the user says "all future" (ask "this one or all future?" when unspecified).
- All updates are compare-and-set on `version`; a lost race retries once, then returns `conflict`.
- Old taps: legal-from-state, idempotent when already in the target state, otherwise a friendly "that reminder has changed" with the current state.

---

## 8. Time (spec §3.5)

`time_rules.resolve(reading, now_utc, tz, month_end) → Resolved(due_utc | None, local, assumptions[], needs: None|which_day|ask_tz|ambiguous)`.

- Defaults: date-only → 9 AM; this morning / afternoon / evening → 9 AM / 3 PM / 6 PM; tonight → 8 PM; next week → Monday 9 AM; midnight–4 AM asks which day.
- Quiet hours 10 PM–8 AM: an explicit time always wins, and **snoozes are exempt** (a snooze is the user's own instruction: tapping "In 1 hour" at 11:59 PM means 12:59 AM - changed after the first production test). A time Wi derives by itself that lands inside them moves to 8 AM and the reply says so (confirm against §3.5). In Phase 1 every derived default (9 AM, 3 PM, 6 PM) is already outside the window, so the rule is held in `time_rules.apply_quiet_hours` for later derived sources such as Phase 2's Gmail/Calendar nudges.
- Every reply states the exact interpreted time with weekday and timezone. A Calendar-derived zone is disclosed on first use ("Using Pacific time from your calendar").
- Timezone source for step 2: the primary Calendar's timezone if already stored, otherwise the most common timezone across recent events. M2 confirms what is persisted today.
- Recurrence anchors to wall-clock time in the stored timezone; UTC is computed per occurrence with `zoneinfo`. DST gap and overlap, a user changing timezone, and the 31st (ask last day vs skip) follow spec §3.5 and are covered by explicit tests. Don't assume `rrule` implements them.

---

## 9. Delivery

**Worker loop** (every 15–30 s, skipped entirely while the delivery switch is off):
1. **Reap:** requeue occurrences with `lease_until < now` whose attempt row is not in `SENDING`. Safe, because no send can have started.
2. **Claim:** `SELECT … WHERE next_fire_at <= now AND state IN (SCHEDULED, SNOOZED, OPEN-repeat) FOR UPDATE SKIP LOCKED LIMIT n`; set `claimed_by`, `lease_until`; insert an attempt row in the same transaction.
3. **Choose channel:** `now − last_inbound_at < 24 h − margin` → session buttons; otherwise template.
4. **Mark attempt `SENDING`** (committed), then send. A crash before this mark is reaper-safe. A crash after it and before the outcome leaves the attempt `UNKNOWN`.
5. **Record outcome:**
   - `Sent` → attempt SENT with wamid; occurrence → OPEN.
   - `Rejected(retryable)` → back off (about +1, +5, +15 min; confirm against §5.5's retry window). If the session send was rejected for a closed window, retry once as a template.
   - `Rejected(permanent)`, retries exhausted, or no approved template → occurrence stays OPEN, `not_delivered = true`.
   - `Unknown` → **no automatic resend**; `not_delivered = true` with reason unknown. Track the rate; revisit in M5 if real loss is rare.
6. Disclosure of `not_delivered` happens on the user's next inbound message (§4.2).

**Content**
- Two templates, category Utility (confirmed in M0): to-do (**Done · Snooze · Ask Wi**) and event (**Got it · Snooze · Ask Wi**). Free-form sends use the same wording.
- **Snooze** tap → free-form reply with up to three time choices plus "or type a time"; "Pick a time" stores a focus snapshot. For a recurring reminder the third choice is "Skip this one".
- **Private mode:** the body is generic ("You have a reminder from Wi") and the details appear after "Ask Wi". Default is Detailed for typed reminders.
- **Variable sanitizing** for user-written text going into template parameters: strip newlines, tabs, control characters, runs of 4+ spaces; truncate on a grapheme boundary; enforce length limits.
- Logs and metrics carry ids only, never reminder text.

---

## 10. Conversation and routing

- Add to `_SYSTEM_PROMPT` in graph.py: use `manage_reminders` for "remind me / nudge me / don't let me forget"; use calendar tools for "schedule / book / put on my calendar / invite"; pass the user's own words in `when_text`; never compute timestamps; the tool reply is final.
- Phase 1 does not create a calendar event from a reminder.
- Lists show at most 5 items, numbered; "cancel 3" resolves against the latest unexpired snapshot and only acts if that occurrence's `version` is unchanged, otherwise re-lists.
- "Stop messaging me" sets the global opt-out without deleting reminders. "Why?" answers that the user created it (no Gmail/Calendar source in Phase 1).
- First reminder: if the timezone is unknown, ask once; asking for a reminder is itself the opt-in, so it is recorded and the reminder is set at once, and the confirmation says Wi will message them here and how to stop ("stop messaging me"). Only someone who has turned reminders off is asked (Yes, remind me / No thanks) before a new one is set.
- Routing evals added to [evals.py](../../wi_super_root/evals.py): reminder vs calendar draft vs upcoming events; "what reminders do I have" vs "what's coming up"; bare "yes" and "cancel it" with each combination of pending items; "cancel 3" after a list; opt-out phrasing.

---

## 11. Observability

Structured log line per state transition (ids only). Counters: created, fired, delivered, read, failed, unknown, snoozed, done, acknowledged, stale-tap. Worker lag = `fired_at − next_fire_at`, alert above 60 s p95. Worker heartbeat with an alert after 2 minutes of silence. Extend the internal dashboard with daily counts in M5.

---

## 12. Milestones

**M0 — Launch gates (start immediately, in parallel with M1)**
- Submit both templates; approval timing is outside our control.
- Capture real webhook payloads from a test number: template quick-reply tap, interactive reply tap, and `sent` / `delivered` / `read` / `failed` statuses. Save as test fixtures. Confirm statuses reach the current webhook subscription.
- Confirm billing and category treatment of in-window utility templates (sources conflict).
- Confirm Meta button and body limits.
- Provision the worker service and its variables; decide its image shape.
- Exit: fixtures committed, templates submitted, worker service exists.

**M1 — Platform plumbing (no nudge logic)**
- `return_direct` + artifact spike; `AgentReply`; atomic button sending; `send_reply_buttons`, `send_template`, typed `SendResult`.
- Webhook: durable dedupe, status parsing, unified tap parsing and prefix router, `message_id` in config, `last_inbound_at`.
- Exit: a stub tool returns buttons end to end; a replayed webhook after restart does nothing twice.

**M2 — One-time vertical slice**
- Models and migration; flags; `manage_reminders` for create, list, complete; consent; timezone resolution order; one-time `time_rules`; defaults and quiet hours; sanitizing and Private mode.
- Worker with claim, lease, reaper; window-aware send; status application; Done / Got it / Snooze taps. The worker honors the delivery switch from its first deploy.
- Exit: an allowlisted number creates "remind me tomorrow at 3 to call Mom", receives it within 30 s of 3:00, and taps Done.

**M3 — Lifecycle**
- Snooze choices, reschedule, edit, cancel with confirmation, pause / resume, undo / reopen, numbered lists and snapshots, global opt-out, failed-delivery disclosure, pending-action kind registry (refactor first, existing tests stay green) and nudge arbitration, routing evals.

**M4 — Recurrence and time rules**
- Daily, weekly, monthly, weekdays, end dates; per-occurrence actions; "this one or all future"; skip and Missed; DST, timezone change, 31st; LLM fallback parser.

**M5 — Hardening and rollout**
- Retry and backoff table; Unknown policy review; delivery kill switch and resume behaviour; concurrency and chaos tests; metrics, alerts, runbook.
- Approved templates are a **launch gate** here. Allowlisted cohort, then gradual widening.

---

## 13. Acceptance tests (all must pass before launch)

**Carried over from the original plan**
1. "Remind me tomorrow" saves and echoes the exact interpreted time.
2. A save failure never produces "reminder set".
3. Two workers cannot send the same occurrence.
4. A fired reminder stays open without a response.
5. Done and Got it produce different states and metrics.
6. Snooze preserves the due date.
7. Recurring Done affects one occurrence only.
8. An earlier open recurring occurrence becomes Missed when the next fires.
9. Undo after the fire time reopens without replaying the old notification.
10. Old button taps are safe and idempotent.
11. Global opt-out prevents every proactive send.
12. Failed delivery stays open and is disclosed on the next inbound message.
13. DST, timezone changes, midnight ambiguity and the 31st behave as specified.

**Added by the review**
14. A duplicate inbound wamid after a process restart creates one reminder.
15. A crash after `RECEIVED` and before the reply is reprocessed once, with one reminder.
16. A template tap (`type: "button"`) is handled the same as an interactive tap, using the real captured fixtures.
17. Out-of-order and duplicate statuses never regress state; `failed` sets `not_delivered`; an unknown wamid is ignored.
18. Worker killed between claim and send: the reaper requeues and exactly one send occurs.
19. Worker killed after `SENDING` before the outcome: no automatic resend; flagged and disclosed.
20. Send outcomes: missing credentials → Rejected(not_configured); connect error → retryable; read timeout → Unknown; permanent 4xx → not retried.
21. Typed "yes" with an email draft and a nudge confirmation both pending asks which; with only the nudge pending it resolves; expired rows are ignored.
22. A confirmation button resolves its exact pending action even with others pending; a changed target version returns `conflict`.
23. Unknown timezone at the first reminder asks once; a Calendar timezone is disclosed in the reply; an explicit timezone in the request wins; the phone prefix is never used.
24. Private mode never puts reminder text in a template parameter or free-form body; Detailed does.
25. Template variables with newlines, tabs, 4+ spaces, emoji and very long titles are sanitized.
26. "Cancel 3" after the list changed or expired re-lists instead of acting.
27. In-window sends use session buttons; out-of-window sends use a template; a window rejection falls back to a template; no approved template → `not_delivered`.
28. Delivery paused: nothing sent, nothing lost; on resume, delivered with the late label. Creation flag off: new reminders blocked, existing reminders still deliver and taps still work.
29. Demo users never reach `manage_reminders`; non-allowlisted beta users get `temporarily_unavailable`; no send to a user without `opted_in_at` or with `opted_out_at`.
30. A message with two reminders creates two (distinct `command_key`) and sends two replies; buttons are never chunked.
31. The model cannot reword a confirmation: artifact text is sent verbatim.
32. A tap on another user's occurrence id is refused.
33. Load: 100 occurrences due in the same minute are all sent with p95 lag under 60 s.
34. Skip on a recurring reminder closes only that occurrence; the series continues and the next occurrence is scheduled; it is not counted as Missed or Done.
35. A button tap that hits a transient error is retried; if it still fails the user is told to tap again and the inbound message is recorded `FAILED`, so a redelivery is reprocessed.
36. A message whose handler raised is not marked done; a `FAILED` or stale-`RECEIVED` message is reclaimed by exactly one worker.
37. A `failed` delivery status is never lost: a database error while applying it, or it arriving before the worker recorded the message id, is picked up by the sweep and the reminder is flagged and disclosed.
38. Sends in a batch run concurrently and a full batch is followed immediately by the next: 100 reminders due together, each send taking 0.25 s, all go out in seconds with p95 fire lag far under 60 s.
39. A database error right after Meta accepted a send is retried, so a delivered reminder is not later flagged "unknown"; if it persists, the wamid is logged and the reaper flags it.

---

## 14. Open items to verify

| Item | Resolved in |
|---|---|
| `return_direct` + artifact behaviour on the installed LangGraph | M1 spike |
| Real template quick-reply payload shape | M0 fixture |
| Statuses reach the current webhook subscription | M0 |
| In-window utility template billing (sources conflict) | M0 |
| Meta button, body and payload limits | M0 |
| What Calendar timezone Wi persists today | M2 |
| Worker image shape | M0 |
| Snoozes count toward the cap of 5; quiet-hours handling of derived times; retry window | Confirm against spec §2.2, §3.5, §5.5 |
| Unknown-outcome policy (no resend) | Revisit in M5 with data |

---

## 15. Build status (2026-10-29)

**Built and tested** (`pytest wi_nudges wi_meta wi_super_root`; the database-backed tests need a disposable Postgres via `NUDGES_TEST_DATABASE_URL`):

- M1 plumbing: structured `AgentReply`; `manage_reminders` as a `return_direct` + artifact tool (spiked on LangGraph 1.2.18 / langchain-core 1.7.3); atomic button sending; typed `Sent/Rejected/Unknown` Meta results with `send_reply_buttons` and `send_template`; durable inbound dedupe; status webhooks; both tap shapes routed before the model; the pending-action registry extended to nudge questions.
- M2-M4: the full lifecycle (create, list, modify, snooze, done/got it, skip, cancel, pause/resume, undo/reopen, settings, why), consent, timezone resolution with provenance, time grammar with a guard against half-understood phrases, recurrence with the month-end policy and DST, quiet hours, an LLM fallback that is always confirmed.
- M5: the leased worker, retry/backoff, unknown-outcome quarantine, window-aware sending, templates (behind `NUDGES_TEMPLATES_APPROVED`), failed-delivery disclosure, both delivery switches, metrics CLI and lag warnings.
- All 33 acceptance tests in section 13 are covered by automated tests (plus test 34 for skip); the migration is verified to match the models and to downgrade cleanly.

**Hardening from the independent review (2026-10-29):** failed taps and statuses no longer fail silently (retry, a visible message, `FAILED` instead of `DONE`, durable `failed` statuses with a sweep); the worker sends concurrently and drains a backlog without sleeping; a delivered send is no longer lost to a database blip while recording it; timestamps are read when written; the `DATABASE_URL_SYNC` requirement is documented. Each fix has a test, and the throughput, retry and webhook tests were verified to fail when the bug is put back.

**Not done here - needs a person** (see [NUDGES_RUNBOOK.md](NUDGES_RUNBOOK.md)): submit and get both templates approved; verify real template-tap and status payloads from Meta; confirm in-window template billing; create the worker service; run the migration; set the flags. The routing evals need a real model key and were not run.

**Deliberate differences from sections 1-14:**

| Design said | Built | Why |
|---|---|---|
| `command_index` in the idempotency key | `command_key` (hash of the normalised command) | Parallel tool calls run in nondeterministic order, so an index could pair a retry with the wrong stored reply |
| `dateutil.rrule` | Own small expander | `rrule` has no "use the last day / skip" policy for the 31st |
| Envelope without `title`, `kind`, `confirm`, `decline`, `pause`, `resume` | Added | Without them a create has no wording, typed yes/no can't resolve a pending question, and the Paused state is unreachable |
| Pending kinds `nudge_cancel`, `nudge_modify_series`, `nudge_confirm_time` | `nudge_cancel`, `nudge_modify_series`, `nudge_pending_create` (with an `awaiting` step: timezone, opt-in, which day, month end, confirm time) | One parked-command mechanism covers every multi-step create |
| `last_inbound_at` written for allowlisted numbers only | Written for every real (non-demo) user | The window matters for reminders created before an allowlist change; it is one cheap upsert |
| Version in the occurrence row only | Same, plus a row lock (`FOR UPDATE`) on every mutation | The lock arbitrates races; `version` detects stale lists and confirmations |
| Flags: one creation flag | A master `nudges_plumbing_enabled` switch plus the creation flag/allowlist; only allowlisted numbers get the reminder tool and prompt | The first design gated only creation; the webhook, pipeline and agent changes touched every user. Now a dark build is byte-identical to the old one (prompts and tool list are fingerprinted in a test) |
| Statuses applied directly | `failed` statuses are stored in `nudge_status_events` first, then applied (and re-applied by a sweep) | A failed status can race ahead of the worker committing the message id, or hit a database error; either lost it before |
| Sequential sends, sleep every pass | Concurrent sends (default 8) and no sleep after a full batch | Sequential sends cannot meet the 100-due, p95 < 60 s target at realistic Meta latency |
| Dashboard in M5 | `python -m wi_nudges.metrics` and worker log lines | An internal-dashboard endpoint would need a second service to read the new tables; left for later |

**Known limits:** `inbound_messages`, `nudge_operations` and expired snapshots have no cleanup job yet (a daily sweep in the worker is the planned follow-up; `nudge_status_events` is already pruned after three days); the throughput target has been proven against a latency stub, not yet against real Meta latency; a Meta `failed` status that arrives *after* an accepted send marks the reminder not delivered but does not retry it as a template (only a synchronous window rejection falls back to a template); snoozes count toward the cap of five re-fires; a derived time inside quiet hours moves to 8 AM, but snoozes are exempt (both proposed readings of the spec, still to be confirmed against sections 2.2 and 3.5).

