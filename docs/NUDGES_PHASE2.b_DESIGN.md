# Nudges Phase 2.b: commitments from sent email

Status: **implemented on the working tree (uncommitted, not deployed); see `NUDGES_PHASE2B_ROLLOUT.md` for what shipped and the deviations below.** Decisions O9, O10 and O11 were answered by you (section 16): period phrases on, a guessed time zone allowed, the 2.a table shared. This version is reconciled with the Codex draft (`NUDGES_PHASE2.b(1)_DESIGN.md`); section 17 lists what was adopted, what was not, and why.
Builds on: Phase 2.a (deadline suggestions, merged), [NUDGES_PHASE2_DESIGN.md](NUDGES_PHASE2_DESIGN.md) (U8), spec v1.2 (sections 2.1, 5.3, 6.1-6.7, 7.2, 13).

## 0. Scope, and one thing that changed

You asked for the spec's two remaining Phase 2 types, **commitment** and **event prep**. While grounding the design I found that **Calendar events are no longer ingested**: the restructure (PR #52) removed the Calendar connector ("no Calendar ingestion"). Nothing in production writes `CALENDAR_EVENT` documents any more, so event prep has no source to read.

You decided: **2.b is commitments only.** Event prep is deferred (section 14 records the options so the decision is not lost).

| | In 2.b | Deferred |
|---|---|---|
| Type | Commitments you made in **sent Gmail** ("I'll send the proposal by Friday") | Event prep (needs a Calendar source), inbox "waiting on a reply" |
| Mode | **Suggest only.** Nothing becomes a reminder without a yes (spec 6.2) | Auto-create, even by opt-in (the earlier design kept commitments suggest-only too) |
| Channel | WhatsApp, same sender, window and template rules as 2.a | New templates beyond one more (section 9) |

## 1. What the user gets

You emailed Sarah on Mon Nov 2: "Thanks for the call. I'll send the proposal by Friday."

| When | Wi says (WhatsApp) |
|---|---|
| A quiet moment, 8 AM-9 PM, shortly after | "On Mon, Nov 2 you emailed Sarah: “I'll send the proposal by Friday.” That looks due Friday, November 6. Want a reminder on Thursday, November 5 at 9:00 AM? Reply YES, NO or DETAILS." (the name is from the email header; the sentence is your own words, copied exactly) |
| You reply DETAILS | "Email to Sarah Chen, subject “Proposal”, sent Mon, Nov 2 at 4:12 PM. You wrote: “Thanks for the call. I'll send the proposal by Friday.” I read "Friday" as Friday, November 6. Want a reminder on Thursday, November 5 at 9:00 AM? Reply YES or NO." |
| You reply YES | "Done. I'll remind you on Thursday, November 5 at 9:00 AM." |
| Thu 9:00 AM | "⏰ Reminder: Follow up with Sarah, due Fri Nov 6" with Done, Snooze, Ask Wi. Ask Wi shows the quote and the email it came from. (If you have set reminders to private, or the email looks financial or medical, the lock screen says "You have a reminder from Wi. Tap Ask Wi to see it." instead.) |
| You reply NO | "Okay, no reminder." That promise is never offered again. |
| You reply "Don't suggest again" | "Got it. No more suggestions about things you promised in email. Say "suggest promises again" to turn them back on." |

The spec's own example (section 5.3) is "Follow up with Sarah. On Nov 2 you emailed Sarah that you'd send the proposal by Friday." with Done, Snooze, Ask Wi. That is the reminder this produces. The suggestion itself names the person and quotes your own sentence, so you can tell what it is about without opening anything; text that looks financial or medical is kept generic (section 8).

### Use cases

| ID | Case | Result |
|---|---|---|
| C1 | "I'll send the draft by Friday." | Suggestion, due the coming Friday |
| C2 | "I'll get back to you tomorrow." | Suggestion; if it is already tomorrow evening, "this evening" fallback; today = nothing |
| C3 | "Let me check and revert by the 15th." | Suggestion, due the next 15th |
| C4 | "I'll call you next Tuesday." | Suggestion; the resolved date is shown in the question so a misread is visible |
| C5 | "I'll try to send it soon." / "when I get a chance" / "I'll try Friday" | Nothing (vague or hedged; never guessed) |
| C6 | "Can you send me the file by Friday?" | Nothing (the other person's task, not a promise) |
| C7 | "Sorry, I'll send it Monday instead." (same thread, later date, before you have said yes) | A new suggestion for Monday; the older question is withdrawn, even if it was already asked |
| C8 | A later message in the same thread after the promise (you followed up) | An unasked suggestion for that promise is withdrawn (section 6.4) |
| C9 | A note to yourself, or mail only to your own addresses | Nothing |
| C10 | A forwarded message containing someone else's promise | Nothing |
| C11 | "I will review the material and share my thoughts this week." | A suggestion due the Friday of that week, with the assumption stated in the question (decided: on, O9) |
| C12 | Two different promises in one email | Nothing (suppressed, never picks one) |

## 2. Principles (how it stays predictable)

1. **The model reads; code decides.** The model finds the sentence and the date *words*. Code checks the sentence is in the email, checks it is a first-person promise, turns the words into a date, and builds every word the user sees. A model date is never used.
2. **Fail closed, never guess.** Anything vague, ambiguous or unresolvable is dropped and counted. A model error, timeout or malformed reply is a retried failure, never "no commitment" (reuses 2.a's `ExtractionError`).
3. **Reuse 2.a's machinery.** Same table, sender, pending-action answers, expiry, Meta status handling, window rule, time-zone caution and conversation cooldown. Only detection, date resolution, wording and one limit differ.
4. **Specific enough to recognise, careful with sensitive topics.** The suggestion names the person and quotes your own sentence, so it is never abstract. Anything that looks financial or medical is shown generically on the lock screen (spec 5.4), and your "make my reminders private" setting always applies.
5. **Precision over recall.** A missed promise costs less trust than a wrong or unwanted question (spec section 14 states the same for suggestions).

## 3. What exists today (checked in the code)

| Fact | Consequence |
|---|---|
| Gmail is push-only (Pub/Sub, then Kafka, then incremental `history.list(messageAdded)`). `messageAdded` includes **sent** mail, and only spam, trash and excluded category tabs are filtered | Sent mail already reaches the `ingestion-events` topic and the nudges consumer. No producer change is needed for live sent mail |
| There is no sent-mail backfill (catch-up is a few days of inbox only) | Only promises made **after** the feature started are seen. This is correct: old promises are not "new" (the 2.a staleness rule) |
| Stored content is the cleaned text: `Subject / From / To / Cc` headers, then the body with **quoted replies already stripped** | The text we read is what the user wrote in that message. Recipient names come from the headers |
| Document metadata has `labels` (incl. `SENT`), `thread_id`, `sender`, `recipients` (To), `internal_date` (UTC), `connection_id` | Everything needed is local; Gmail is never re-fetched |
| The LLM noise classifier runs on subject + snippet of every fetched message, sent ones too, and tags matches `SKIPPED` (no document, so invisible to us) | A rare risk that a short sent email is skipped. Measured in the shadow week; see D1 |
| 2.a drops `SENT` mail (`from_self`) and requires `opted_in_at` | 2.b is the mirror image: **only** `SENT` mail |

## 4. Architecture

```
Gmail push -> producer -> S3 + IngestionDocument + outbox -> Kafka ingestion-events
                                                                  |  group wi_nudges (existing consumer)
                                                                  v
                  handler: label SENT? --yes--> commitments intake   (new)
                           otherwise    ------> deadlines intake      (2.a, unchanged)

commitments intake: gates -> follow-up marking -> prefilter -> ONE model call
   -> validate in code -> resolve date in code -> resolve recipient -> dedupe
   -> deadline_suggestions row (category = commitment, status PENDING)

sender loop (shared with 2.a): claim -> pending action -> commit -> send -> record
answers (shared): YES -> reminder (source commitment_email; private if sensitive or you chose private) | NO | DETAILS | DON'T SUGGEST AGAIN
```

New code lives in `wi_consumers/wi_nudges/commitments/`: `intake.py`, `detect.py` (prefilter, prompt, schema, validation), `when.py` (the date resolver), `people.py` (recipient and self-address parsing). Shared code (`sender`, `answers`, `store`, `texts`, `plan`) gains a `category` parameter; it does not fork.

## 5. Detection

### 5.1 Gates (cheap first; each outcome is counted in `deadline_intake_stats`)

| # | Gate | Outcome when it stops |
|---|---|---|
| 1 | Source is Gmail; commitments flag on and phone on the commitments allowlist (**empty = nobody**) | `flag_off` (not counted) |
| 2 | User opted in to reminders, not opted out, and has not suppressed this category | `not_opted_in`, `suppressed_category` |
| 3 | Stored document belongs to the event's user, its content hash matches, and its `connection_id` is one of the user's active Google connections | `document_mismatch`, `source_mismatch` |
| 4 | Message carries the `SENT` label (fallback when labels are missing: `From` is one of the user's connected addresses) | `not_sent_mail` |
| 5 | Sent after the discovery boundary and within the last 3 days (same boundary as 2.a) | `before_discovery`, `too_old` |
| 6 | At least one recipient in To or Cc who is not one of the user's own addresses | `self_only` |
| 7 | **Follow-up marking** runs here for every sent message (section 6.4), even ones that stop below | n/a |
| 8 | Free prefilter on the user-authored text (before any forwarded block): a first-person promise cue **and** a time cue | `no_commitment_cue` |
| 9 | Not a duplicate message (unique on user + source) | `duplicate_event` |
| 10 | Time zone known (stored, or Calendar guess, as in 2.a) | `no_timezone` |

First-person cues (regex, whole word, case-insensitive): `I'll`, `I will`, `I am going to`, `I'm going to`, `let me`, `I can (send|get|have|do)`, `I'll make sure`, `I promise`. **"We'll" is not a cue** (open decision O2).
Time cues must sit in the **same sentence, within about 120 characters, of the promise cue** (a distant date elsewhere in the email does not count). Time cues: weekday names, `tomorrow`, `today`, `tonight`, `eod`, `end of (day|week|month)`, `next`, `by`, `in N days|weeks`, a month name with a day, `N/N`, `the 15th`.

### 5.2 The one model call

Input: the cleaned message (header plus authored text, capped with the same windowing as 2.a), the sent date and the user's time zone. Output (strict schema; JSON mode; 20 s timeout):

```
{"commitments": [ {
   "promiser": "me" | "other" | "unclear",
   "is_request": true | false,          // the user is ASKING someone to do it
   "is_conditional": true | false,      // "if X, I'll ..."
   "is_hedged": true | false,           // "I'll try", "I hope to", "I might"
   "already_done": true | false,        // "I sent it Friday"
   "evidence": "<one sentence copied exactly from the email>",
   "due_expression": "<the words that give the deadline, copied exactly from the evidence>",
   "due_date_guess": "YYYY-MM-DD" | null,   // cross-check only, never used as the date
   "recipient_hint": "<the name the user uses for the person, as written>" | null,
   "confidence": "high" | "medium" | "low"
} ] }                                    // [] when there is no promise
```

The model returns **words, not a date that is used, not a title, not the task**. `due_date_guess` exists only so code can require agreement with its own resolution (5.3). Earlier lesson (2.a): any model-written text that reaches the user must be grounded or deterministic.

### 5.3 Validation in code (all must pass; first failure is the recorded reason)

| Check | Reason on failure |
|---|---|
| Reply fits the schema (else `ExtractionError(malformed)`: retried, then dead-lettered) | `extract_failed:*` |
| Exactly one commitment returned. Two or more different promises in one email: **suppress, do not choose** | `multiple_commitments` |
| `promiser == "me"`, `is_request`, `is_conditional`, `is_hedged`, `already_done` all false, `confidence == "high"` (medium is stored for review, never sent). A code phrase check backs up the model's flags: `try to`, `hope to`, `might`, `maybe`, `probably`, `if`, `unless`, `once` near the promise | `not_my_promise`, `request`, `conditional`, `hedged`, `already_done`, `low_confidence` |
| `evidence` is an exact substring of the user-authored text, at most 300 characters, and appears **before** any forwarded block (`---------- Forwarded message`, `Begin forwarded message`, `Original Message`), is not a quoted line (starts with `>`), and the message is not an automatic reply (out-of-office, vacation, delivery notice) | `evidence_not_found`, `in_forwarded_text`, `quoted_line`, `auto_reply` |
| `evidence` contains a first-person cue from the list above (code check, not the model's word) | `no_first_person` |
| `due_expression` is an exact substring of `evidence` | `bad_due_expression` |
| The date resolver (section 5.4) returns a date | `vague_date`, `ambiguous_date`, `unresolvable_date` |
| If the model gave `due_date_guess`, it equals the resolved date (a second, independent reading must agree). **Exempt for period phrases** (`this week`, `next week`, `in a few days`): the live model reads "this week" as the weekend while the resolver uses Friday, and the question states that assumption in words | `date_disagreement` |
| Resolved date is after the sent date and at most 45 days later | `out_of_range` |
| A reminder time exists (`plan_reminder`: day before at 9 AM, or tonight if due tomorrow, nothing if due today) | `no_time_left` (stored `EXPIRED`) |

### 5.4 The date resolver (`when.py`): a closed set, pure code, fully unit-tested

Inputs: `due_expression`, sent date `S` in the user's zone. Matching is on the lower-cased expression; the **first** rule that matches wins. Everything else is dropped.

| Words | Resolves to | Notes |
|---|---|---|
| `today`, `tonight`, `eod`, `end of day`, `cob`, `close of business` | `S` | Due today, so no reminder is possible: `no_time_left` |
| `tomorrow`, `by tomorrow`, `tomorrow morning/afternoon/eod` | `S + 1` | 9 AM slot gone, so "this evening" rule from 2.a |
| `<weekday>`, `by/on/this <weekday>` | next such weekday **after** `S` | If it is the same weekday as `S`: `ambiguous_date` (could mean today or next week) |
| `next <weekday>` | that weekday in the **following Mon-Sun week** | Shown in the question, so a different reading is visible |
| `end of (the) week`, `eow` | Friday of `S`'s week | Sent Fri: due today (`no_time_left`). Sent Sat/Sun: `ambiguous_date` |
| `end of (the) month`, `eom` | last day of `S`'s month | Sent on that day: `no_time_left` |
| `in N days`, `in N weeks`, `in a/one/two ... ten days/weeks`, `in a week` | `S + N` | `in a couple/few ...`: `vague_date` |
| `the 15th`, `by the 15th` | next date with that day-of-month after `S` | Day past this month: next month. A day that does not exist that month: `unresolvable_date` |
| An absolute date (`Nov 13`, `November 13, 2026`, `11/13`, `2026-11-13`) | that date; year inferred from `S` | Reuses the 2.a date reader; an ambiguous `03/04` is `ambiguous_date` |
| **Period phrases (decided: on, O9):** `this week` → Friday of `S`'s week (sent Sat/Sun: `ambiguous_date`; sent Fri: `no_time_left`); `next week` → Friday of the following week; `in the next few days`, `in a couple of days` → `S + 3`. The question states the assumption: "I'll treat “this week” as by Friday, November 6" | resolved, with the assumption shown |
| `soon`, `shortly`, `later`, `asap`, `as soon as possible`, `sometime`, `when I can`, `when I get a chance`, `in a bit` () | nothing | `vague_date` |
| anything else | nothing | `unresolvable_date` |

Time of day is ignored (the reminder is date-based). The resolved date is **always printed in the question**, which turns any residual misreading into a visible, one-tap "No".

### 5.5 Who it was to (`people.py`)

- Parse `To` and `Cc` from the stored header; own addresses = the user's connected Google emails plus the `From` address. Everyone else is a recipient.
- The name shown comes from the **header**, never from the model: if `recipient_hint` matches exactly one recipient (case-insensitive: display name, a name part, or the address local part), use that person. If there is exactly one recipient, use them. Otherwise the title falls back to `Follow up on "<subject>"` (the real subject line, trimmed). Never a guessed name.
- Title (stored, shown only on Ask Wi): `Follow up with <name>, due Fri Nov 6`. Kind `todo` (Done), source `commitment_email`.

## 6. Duplicates, changes and follow-ups

### 6.1 Fingerprint
`(recipient set, due date)` plus the Gmail thread. Rules, in order:
1. Same message: unique on `(user, source)`.
2. Same thread **and** same due date: the same promise restated, so `SUPPRESSED(same_commitment)`.
3. Same thread, **different** due date, before the user has accepted: a changed promise. The new suggestion is created and the older one is withdrawn (`SUPPRESSED(replaced)`) **whether or not it was already asked**; if it was open its pending action is cancelled, so a late "yes" to the old question says that question is no longer valid. After acceptance the reminder is **left alone** and a `possible_source_update` is counted for the shadow report, because interpreting a later email against something the user explicitly accepted overlaps Phase 3.
4. Different thread, same recipient and due date: separate promises; asked separately (subject to the daily limit).

### 6.2 One commitment per email
If an email contains two or more different promises the whole email is **suppressed** (`multiple_commitments`): Wi never silently picks one. Rare, and a wrong pick is worse than none.

### 6.3 Existing reminders
If the user already has an open reminder whose title contains the recipient's name and whose due date is the same day, the suggestion is dropped (`already_tracked`). Heuristic and conservative, matching spec 6.2 "if the user already has a nudge for the same thing".

### 6.4 Follow-up marking (cheap evidence the promise is being kept)
When any later sent message arrives in the same Gmail thread to the same recipient, an **unasked** commitment suggestion for that thread becomes `SUPPRESSED(followed_up)`. This uses only our own indexed table. It deliberately does **not** withdraw a suggestion already asked or a reminder already accepted (spec 9.2: completion evidence stays a suggestion, and a message is not proof the work was done). Open decision O1.

## 7. Delivery and limits

- **Same sender loop, queue and states** as 2.a. A suggestion is `PENDING` until sent, `OPEN` while waiting for an answer, then `ACCEPTED`, `DECLINED` or `EXPIRED` (24 hours).
- **Limits (your decision): one a day per type.** Commitments get their own cap of 1 per local day (`asked_since` filtered by category). Deadlines keep theirs. So a person can get up to two questions a day now, three once event prep exists.
- **One open question per user at a time, across types, and none while any other pending question of any kind exists** (an email draft, a reminder confirmation). A bare "yes" must mean one thing. Caps are per type; the open slot is shared (open decision O8). Holding never consumes the daily cap.
- **Conversation protection** (hardening, adopted from the Codex draft): in addition to the 4-minute gap after the user's last message, record the assistant's last outbound message and an in-flight turn lease, and hold while either is active, so a question can never land during a slow agent turn.
- **Conversation history:** after Meta accepts a question, write it into the agent's thread (via a super-root internal endpoint; the worker cannot reach the graph), and the confirmation after a deterministic answer. Routing stays authoritative; this only lets a later "make that 10 AM" refer to what the user actually saw.
- Same rules as 2.a: 8 AM-9 PM local (10 AM-6 PM when the time zone is only a Calendar guess), 4-minute conversation gap, 24-hour WhatsApp window, plain text now, template once approved, a crash never re-sends an unknown outcome.
- **Order** when several are eligible for one user: soonest due date first.
- **Staleness**: a commitment suggestion is dropped if its due date has passed, and not sent after 3 days from the email being sent (shorter than 2.a's 7 because a promise ages faster than a bill).

## 8. Consent, suppression, privacy

| Topic | Design |
|---|---|
| Consent | Same proactive-message opt-in as everything else. Reading **sent** mail is more personal than reading bills, so it has its own flag and allowlist, and the **first** commitment question carries one line: "I noticed this in an email you sent. Say "stop suggesting promises" any time." Shown once per user (`disclosed_at`) |
| Don't suggest again (spec 6.2, 6.6) | New third answer. Button in-window ("Don't suggest again"), and typed ("don't suggest again", "stop suggesting promises"). Stores a per-category suppression. Confirms its scope in words and how to undo. Works for deadlines too (a small, spec-required extension of 2.a) |
| Undo | "suggest promises again" / "suggest deadlines again" clears it |
| Opt-out | "stop messaging me" (Phase 1) already halts everything, including these |
| Source lifecycle | Gmail disconnected: pending (unasked or open) suggestions are withdrawn. Gmail needs re-auth: they freeze and the existing one-time reconnect notice applies. Feature switched off: intake stops, accepted reminders still fire |
| Before general availability | Product and legal confirm that a connected Google account plus the reminder opt-in is enough consent to suggest from **sent** mail; if not, add one explicit "suggest from my sent email" opt-in first |
| Lock screen | The question and the reminder are **specific** by default: the person's name (from the header) and your own sentence, copied exactly, trimmed to about 160 characters in the question; the full sentence, the subject and the sent time are in DETAILS. **Exception: sensitive text is generic.** A code check on the quote and subject (money words and amounts such as invoice, payment, bank, tax, salary, `$`/`€`; medical words such as doctor, appointment with a clinic, prescription, diagnosis, therapy, lab, insurance claim) switches that item to the 2.a wording ("an email you sent says you'd do something by Friday") and makes its reminder private. Your own "make my reminders private" setting also applies to every commitment. Spec 5.4 requires private for financial and health; this is how that is detected without guessing (O4) |
| What is stored | Recipient display name and address, the quote (max 300 chars), the thread id. Never the email body. Retention: declined and suppressed rows 30 days after the decision, others 90 days after the due date; an accepted suggestion keeps its sender-side facts (recipient, sent date) and scrubs the quote, as in 2.a |
| Logs | Ids, outcomes and reasons only; never names, subjects or quotes (they appear in WhatsApp messages the user asked to see, not in logs) |

## 9. Wording and Meta template

In-window plain text (this works today):
- Question: `On <Mon, Nov 2> you emailed <Sarah>: “<your sentence, up to ~160 chars>” That looks due <Friday, November 6>. Want a reminder on <Thursday, November 5 at 9:00 AM>[ Pacific time (say "change my time zone" if that is wrong)]? Reply YES, NO or DETAILS.`
- Name fallback: when the recipient cannot be resolved (section 5.5), `On <Mon, Nov 2> you emailed about “<subject>”: ...`.
- Sensitive items (section 8): `An email you sent says you'd do something by <Friday, November 6>. Want a reminder on <...>? Reply YES, NO or DETAILS.`
- With the one-time disclosure appended on the first ever.
- The sentence is a verbatim substring of your email (already validated), so it is never model-written text. The date shown is the code-resolved one.

Out of window needs a Meta template. 2.a's `wi_deadline_suggestion_v1` says "An email says you have {{1}}", which does not fit a promise. **Templates are required** (a commitment does not fit 2.a's wording): `wi_commitment_suggestion_v1`, UTILITY, body `Wi here. On {{1}} you emailed {{2}}: {{3}} Want a reminder {{4}}? Tap below, or reply YES or NO.` with variables sent date, name, the sentence (sanitised: no line breaks, about 150 characters) and the reminder time; sensitive items use a generic variant of the same template (`An email you sent says you'd do something by {{1}}. Want a reminder {{2}}?`), so **two templates** are submitted. Quick replies `Yes, remind me` / `No thanks` / `Don't suggest again`. Until approved, commitment questions are in-window only, like 2.a. You submit it; approval is outside our control.

## 10. Data model (additive migration)

Reuse `deadline_suggestions` (it already holds identity, provenance, evidence, lifecycle, delivery and Meta status). The table is *named* for 2.a; renaming would churn code for no gain, so the docs call it "suggestions".

| Change | Why |
|---|---|
| `deadline_suggestions.category` `varchar(12)` not null default `'deadline'` (`deadline`, `commitment`) | One queue, per-category caps and wording |
| `counterparty_display`, `counterparty_address` (nullable) | The recipient. Kept separate from `sender_*`, which means "who sent the email I received" |
| `due_expression` (nullable text) | The words the date came from, for review and DETAILS |
| Index `(user_id, category, gmail_thread_id)` | Duplicate, replace and follow-up lookups |
| New `suggestion_preferences(user_id, category, disclosed_at, suppressed_at, PK(user_id, category))` | Per-category suppression and the one-time disclosure |
| `nudges.source = 'commitment_email'` (existing 16-char column) | Provenance for "why" |

No change to `ingestion_documents`. Nothing is added to the producer.

## 11. Flags and config

| Setting | Default | Meaning |
|---|---|---|
| `FEATURE_NUDGES_COMMITMENTS_ENABLED` | off | Scan sent mail |
| `FEATURE_NUDGES_COMMITMENTS_PHONE_ALLOWLIST` | empty = **nobody** | Who |
| `FEATURE_NUDGES_COMMITMENTS_SEND_ENABLED` | off | Shadow mode: detect and store, never message |
| `NUDGES_COMMITMENT_DAILY_CAP` | 1 | Per type |
| `NUDGES_COMMITMENT_MAX_AGE_DAYS` | 3 | Sent mail older than this is ignored |
| `NUDGES_COMMITMENT_HORIZON_DAYS` | 45 | Furthest due date |
| `NUDGES_COMMITMENT_TEMPLATES_APPROVED` | false | Own switch, like the deadline template |

Needs `FEATURE_NUDGES_PLUMBING_ENABLED`, `FEATURE_NUDGES_INGESTION_CONSUMER_ENABLED` and the worker's model settings (already in place for 2.a).

## 12. Milestones

| | Work | Done when |
|---|---|---|
| **C0** | Prerequisites: a labelled evaluation set (about 60 synthetic emails plus real ones from consenting internal accounts; an offline, read-only job may read their historical sent mail for evaluation only, and those rows never enter the delivery path); an audit that every production Gmail connection has a discovery boundary or a `connected_at` fallback; the two Meta templates drafted | Set and audit exist; the open decisions below are answered |
| **C1** | Migration; `suggestion_preferences`; flags and config; `when.py`, `people.py`, first-person and time cue lists; a labelled fixture set of about 60 sent emails | Pure tests green: every row of the resolver table, recipient cases, cue cases; migration up/down matches the models |
| **C2** | Commitments intake and `detect.py`; follow-up marking; funnel counters. **Shadow only: no pending actions, no sends** | A week of shadow rows on the allowlist reviewed by hand: at least 80% real promises, and at least 95% of those with the right date |
| **C3** | Category-aware sender, caps and ordering; commitment wording; third answer "Don't suggest again", disclosure, suppression and undo; commitment template config | Crash, race and cap tests green for both categories; one open question across types |
| **C4** | Accept path: reminder from a commitment (source `commitment_email`; private when sensitive or the user chose private); DETAILS; "why did you remind me" for commitments; list display | End-to-end test from a sent-email event to a firing reminder |
| **C5** | Allowlisted rollout and template activation. If consumer lag p95 exceeds its gate under real volume, split extraction from intake into a queue | Gates in section 14 hold |

## 13. Tests (all must pass before suggestions go to anyone beyond the allowlist)

- **Resolver (pure):** every row of 5.4 including the boundaries: same-weekday ambiguity, sent Friday/Saturday for "end of week", month ends, the 31st, leap day, DST day, sent at 11:30 PM in a zone where UTC is already tomorrow.
- **Detection gates:** inbox mail never reaches commitments; sent mail never reaches deadlines; `SENT`-less mail with a connected-address `From`; self-only recipients; a note to self; Cc-only recipients; mail before the boundary or older than 3 days.
- **Promise vs not:** "I'll" vs "can you"; "if you send X, I'll Y" (conditional); "we'll"; a quoted reply carrying someone else's promise (already stripped); a forwarded block; a `>` quoted line; an out-of-office reply; "I'll try" and "I hope to" (hedged: rejected); "I sent it Friday" (already done); two different promises in one email (suppressed); a promise in the subject only; a promise far from the date.
- **Grounding:** fabricated quote; the model's date guess disagrees with the resolved date; `due_expression` not inside the quote; model date ignored; first-person cue missing from the quote; hallucinated recipient name (header wins); ambiguous recipients fall back to the subject.
- **Failure:** model timeout, config error and malformed reply raise and are counted; none is "no commitment".
- **Duplicates:** same promise restated; changed date in thread (replaces an unasked one, leaves an asked one); same recipient different thread; follow-up message withdraws an unasked one but not an asked or accepted one.
- **Delivery (shared):** per-category cap (a deadline question today does not block a commitment question today, but only one is open at a time); cooldown; quiet hours; guessed-zone window; window closed; crash before and after commit; unknown outcome never resent; answer during send.
- **Answers:** YES creates one private `commitment_email` reminder with title `Follow up with Sarah, due Fri Nov 6`, an audit event, and the confirmation; NO; DETAILS shows name, sent date, quote; "Don't suggest again" suppresses the category, confirms its scope, and "suggest promises again" restores it; the one-time disclosure appears exactly once.
- **Wording and privacy:** the question names the person from the header and quotes the user's own sentence, with the resolved date; a hallucinated name never appears; a financial or medical sentence switches to generic wording and a private reminder; "make my reminders private" forces generic wording; the template variables hold no line breaks; logs contain no names, subjects or quotes.
- **Regression:** all 2.a tests still pass unchanged (`category` defaults to `deadline`).
- **Real model sample:** at least 40 synthetic sent emails (promises, requests, conditionals, vague, forwards, multi-recipient) run against the live model before shadow starts; mutation checks on the new rules.

## 14. Metrics, gates, risks

**Precision** (a real first-person promise, hand reviewed): 80% to keep running shadow; **90% to send to the allowlist**; **95% for two consecutive weeks to widen**. Date correctness among true promises: 95% before anyone beyond the allowlist.

**Zero-tolerance** (any single occurrence pauses visible delivery and is fixed before resuming): wrong actor (someone else's promise attributed to the user); a conditional or hedged statement surfaced; an unsupported or ambiguous date surfaced; a duplicate suggestion or nudge; a historical (pre-boundary) suggestion; a reminder created without a YES; a YES with no confirmation; a question sent during an active conversation; cross-user data access.

**Operational:** ingestion-to-decision p95 under 2 minutes; consumer lag under 10 minutes; extraction error rate under 5%; no unexplained DLQ growth; NO, "Don't suggest again" and opt-out rates reported before widening; model cost per active user measured. Recall is measured (sampled misses, user reports) but is not a launch gate.

The funnel (`deadline_funnel`) already counts every outcome; the new outcomes above (`not_sent_mail`, `self_only`, `multiple_commitments`, `hedged`, `date_disagreement`, `possible_source_update`, `followed_up`, ...) feed it.

| Risk | Mitigation |
|---|---|
| Misreading a relative date ("next Friday") | Closed set; resolved date printed in the question; ambiguous cases dropped |
| Asking about a promise already kept | Follow-up marking for unasked ones; shown with DETAILS; one tap to say No |
| Promise by someone else inside the user's message | Forward-block check, first-person cue in the quote, `promiser == "me"` |
| Noise filter drops a short sent email | Measure in shadow (count of `SKIPPED` sent mail); D1 if material |
| Sensitive content in a sent email | Money and medical text detected in code and shown generically; your private setting always wins; per-category suppression |
| Two types competing | Per-type caps (your decision), one open question, soonest-due first |

## 15. Deferred

- **Event prep (2.c).** Blocked on a Calendar source. Options (decide before work starts): **(a)** the nudges worker polls Google Calendar itself with a sync token and keeps a small snapshot table, touching no other consumer (smallest, my recommendation); **(b)** bring Calendar ingestion back into `wi_connectors` so every consumer sees events (consistent, but RAG and PersonFinder start receiving them and it reverses a deliberate removal, so Gourav should agree). Event prep also needs "worth preparing for" rules (skip all-day, declined, routine series), the event wording ("Got it" not "Done"), and reschedule/cancel handling.
- Inbox "waiting on a reply".
- Auto-create for commitments (never, in the earlier design).
- Completion evidence (Phase 3), including noticing the promised email was sent.
- Commitments made in chats or SMS.
- Updating or cancelling an accepted reminder when the user later changes the promise in email (a distinct case from 6.1 rule 3).

## 16. Open decisions (recommended default in bold; none blocks C1)

| # | Question | Default |
|---|---|---|
| O1 | Withdraw an **unasked** suggestion when the user sends a later message in the same thread? | **Yes** (precision over recall). Never withdraw an asked or accepted one |
| O2 | Treat "we'll ..." as the user's promise? | **No** (cannot tell whether the user personally owes it) |
| O3 | A note-to-self or mail only to your own addresses | **Skip** (not a promise to someone) |
| O4 | Suggestion shows the name and your sentence (your direction), generic only for money or medical text or when you chose private | **Yes**. Say if you want the keyword lists widened or want every commitment generic |
| O5 | "Don't suggest again" scope | **Whole category, with a clear undo.** (Spec 6.6 also allows "just this person"; add later if wanted) |
| O6 | Submit two Meta templates for commitments (specific, and generic for sensitive items) | **Yes**; until approved, in-window only |
| O7 | Rank when several are eligible | **Soonest due first** |
| O8 | One open question at a time **across** types, even with per-type daily caps | **Yes**, so a bare "yes" is never ambiguous |
| D1 | Ask the producer to skip the LLM noise filter for `SENT` mail | Only if the shadow week shows real loss |
| **O9** | Support the period phrases `this week`, `next week`, `in a few days` (resolved to a fixed day, assumption shown in the question)? | **Decided: on.** Tracked separately in the shadow week so a bad phrase can be switched off by editing the list |
| O10 | Require a confirmed time zone, or allow a Calendar-guessed one? | **Decided: allow the guess**, with the narrower 10 AM-6 PM send hours and the zone named in the question |
| O11 | Reuse the 2.a table (`category` column) or a separate table? | **Decided: share.** One sender, one open slot, one set of answer, expiry and Meta-status code; the migration is additive and 2.a's tests must pass unchanged |

## 17. Reconciliation with the Codex draft (`NUDGES_PHASE2.b(1)_DESIGN.md`)

The Codex draft is stricter and more operational in places. What was taken, kept, or declined:

| Topic | Codex draft | In this plan |
|---|---|---|
| Hedged / already-done / multiple promises | Explicit fields; suppress multiple | **Adopted** (5.2, 5.3, 6.2) |
| Prefilter proximity (date near the promise) | Required | **Adopted** (5.1) |
| Quoted `>` lines, auto-replies, forwarded headers | Rejected before the model | **Adopted** (5.3) |
| Model date must equal the parsed date | Required | **Adopted as a cross-check** (`date_disagreement`); the code date is still the only one used |
| Source ownership via active `connection_id` | Required | **Adopted** (gate 3) |
| Withdraw an open question when the date is revised | Yes | **Adopted** (6.1 rule 3) |
| Later email after acceptance | Do nothing, count `possible_source_update` | **Adopted** |
| Hold while *any* live pending action exists | Yes | **Adopted** (7) |
| Turn lease and last-outbound tracking | Yes | **Adopted as hardening** (7); the 4-minute gap after the user's message is already live |
| Record the proactive question in the agent's history | Yes | **Adopted** (7), routing remains authoritative |
| Zero-tolerance ship gates, operational gates, two weeks at 95% | Yes | **Adopted** (14) |
| Evaluation set from consenting accounts; boundary audit as M0 | Yes | **Adopted** (C0) |
| Legal/product consent check before GA; withdraw on disconnect, freeze on re-auth | Yes | **Adopted** (8) |
| Retention windows (30 days declined/suppressed) | Yes | **Adopted** (8) |
| Phase 3 boundary checklist | Appendix A | **Adopted below** |
| One proactive contact per user per day across all types, no exception | Global ledger table | **Not adopted.** You chose one per type per day; the cap is counted per category from the suggestions table, with the open slot shared. A ledger table is not needed |
| Date forms | Absolute dates and weekdays only | **Wider here** (tomorrow, next weekday, end of week/month, in N days, day of month; plus O9), because the spec's own example is "by Friday" and your sample email says "this week". Every resolved date is shown in the question |
| Same weekday as the sent day | Resolves to today | **Dropped as ambiguous** here (more conservative) |
| Privacy | Private suggestion text | **Not adopted, per your direction:** the question names the person and quotes your sentence; money and medical text, or your private setting, switch to generic wording |
| Confirmed time zone required | Yes | **Not adopted** (O10, decided): a guessed zone is allowed with the label |
| Separate table | Yes | **Not adopted** (O11, decided): the 2.a table is shared |

### Phase 3 boundary (scope guard, from the Codex draft)

Reject any 2.b change that adds: priority labels or scoring; follow-ups because a commitment is still open; calendar-aware timing; completion detection or automatic closing; briefings or digests; learned preferences; drafted emails or work product; or automatic creation. Deterministic ordering, daily limits, source grounding and lead-time calculation are reliability mechanisms, not Phase 3 prioritisation.

## Appendix: spec coverage

| Spec item | Covered |
|---|---|
| 2.1 Commitment type | Yes |
| 2.1 Event prep | **Deferred** (section 15) |
| 5.3 "Follow up with Sarah" layout | Yes (title and Ask Wi detail) |
| 6.1 commitments the user made in sent email | Yes |
| 6.2 Suggest first; Remind me / No thanks / Don't suggest again | Yes (typed now; buttons in-window; template once approved) |
| 6.3 Auto-create per category | Not for commitments |
| 6.4 One obligation, one nudge | Yes for commitments (section 6) |
| 6.5 No floods | Yes (per-type cap, one open, cooldown) |
| 6.6 Suppression with scope | Yes (category) |
| 6.7 Source lifecycle | Intake stops with the connection. **Gap in 2.a too:** unasked suggestions are not yet withdrawn when Gmail is disconnected. 2.b adds that for both categories (a sweep that suppresses `PENDING` rows whose connection is no longer active) |
| 7.2 Lead time (work deliverable: one day before) | Yes |
| 13 Never fabricate context | Yes (grounded quote, deterministic wording and dates) |


## Build notes (deviations from this plan, found while implementing)

- **Period phrases skip the date cross-check** (section 5.3): found against the live model, which would otherwise have rejected the "share my thoughts this week" example.
- **Prefilter joins hard-wrapped lines.** Plain-text mail wraps at about 78 characters, so a single line break is not a sentence end (a promise wrapped across lines was being missed).
- **Medium-confidence promises are counted, not stored** for review (section 5.3 said stored).
- **Not built:** writing the question into the agent's conversation history, and the in-flight-turn lease (section 7 hardening); event prep; the global ledger (declined in section 17).
- **Fixed in 2.a on the way:** the evening-reminder slot could roll past midnight (a late yes could schedule 00:05); an address-only recipient's domain could match a name hint.
- **Order of the follow-up marking** (6.4) runs before the same-thread rules (6.1), so an unasked restatement leaves one live suggestion (the newer) and the older shows `followed_up`.
