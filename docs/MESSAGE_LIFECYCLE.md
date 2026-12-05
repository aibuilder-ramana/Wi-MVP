# One conversation, row by row

This walks through three WhatsApp messages from one person and shows the
exact rows Wi writes in Postgres for each step: the real table names,
columns and statuses from the code (`wi_common/db/models/`,
`wi_super_root/`) and LangGraph's checkpoint tables. The values (ids, times,
costs, text) are a realistic example. Ids are shortened with `..` where the
full value adds nothing.

The person is on a demo number (criticality "gate" mode) with Google
connected and reminders on.

```
10:00:00  "What's the best way to prepare for system design interviews?"   -> Exa research
10:01:10  "Email that to ravi@example.com"                                 -> a draft, nothing sent
10:01:40  "yes"                                                            -> the email is sent
```

Times are UTC on 2026-11-29.

---

## Before the first message

What is already there and gets read.

**`users`** (only the columns this conversation reads)

| id | phone_number | name | timezone | timezone_source | location_area | location_city | location_country | linkedin_url |
|---|---|---|---|---|---|---|---|---|
| `7e1c2a90-..-0001` | `919800000000` | Asha | `Asia/Kolkata` | `user` | HSR Layout | Bangalore | India | NULL |

**`google_connections`**

| id | user_id | provider | google_email | encrypted_refresh_token | granted_scopes | status | last_token_refresh_at |
|---|---|---|---|---|---|---|---|
| `c0a1..` | `7e1c2a90..` | `google` | asha@gmail.com | `gAAAAAB..` (encrypted) | `[gmail.readonly, gmail.send, calendar.events]` | `ACTIVE` | 2026-11-29 09:10:02 |

**`nudge_preferences`**

| user_id | privacy_mode | last_inbound_at | opted_in_at | created_at | updated_at |
|---|---|---|---|---|---|
| `7e1c2a90..` | `detailed` | 2026-11-28 18:42:11 | 2026-11-20 08:00:00 | 2026-11-20 08:00:00 | 2026-11-28 18:42:11 |

**`llm_usage` and `llm_daily_spend`**: today's rows already exist from the person's
earlier turns. The figures are shown below as the amount each call adds.

**LangGraph thread** (`thread_id = 7e1c2a90-..-0001`): to keep the numbering
readable, this example starts from an empty thread. A real thread continues
from its last checkpoint.

---

## Message 1, 10:00:00: "What's the best way to prepare for system design interviews?"

### 1. The webhook arrives: `whatsapp/webhook.py` → `inbound.claim_inbound`

```sql
INSERT INTO inbound_messages (wamid, from_number, status, received_at)
VALUES ('wamid.HBgM..A1', '919800000000', 'RECEIVED', '2026-11-29 10:00:00.120')
ON CONFLICT DO NOTHING RETURNING wamid;
```

**`inbound_messages`**

| wamid | from_number | status | received_at | done_at |
|---|---|---|---|---|
| `wamid.HBgM..A1` | 919800000000 | **RECEIVED** | 10:00:00.120 | NULL |

Meta gets `200 {"status":"ok"}` now. The turn runs as a background task.

### 2. Who is it, and the reply window: `turns._answer_signed_in`

```sql
SELECT * FROM users WHERE <national number> = '9800000000';             -- find_user_by_phone
INSERT INTO nudge_preferences (user_id, privacy_mode, last_inbound_at) VALUES ('7e1c2a90..', 'detailed', '10:00:00.180')
ON CONFLICT (user_id) DO UPDATE SET last_inbound_at = '10:00:00.180';     -- touch_inbound
```

| user_id | last_inbound_at | updated_at |
|---|---|---|
| `7e1c2a90..` | **10:00:00.180** | 10:00:00.180 |

### 3. Restart repair check: `memory/thread.repair_interrupted_turn`

```sql
SELECT ... FROM checkpoints WHERE thread_id = '7e1c2a90..' ORDER BY checkpoint_id DESC LIMIT 1;  -- none yet
```

Nothing is written: there is no tool call left without a result.

### 4. Is anything waiting for an answer? `drafts/pending.live_items`

```sql
SELECT * FROM pending_agent_actions
WHERE user_id = '7e1c2a90..' AND kind IN ('send_email','create_event','update_event','delete_event',
      'respond_event','place_food_order','forget_memory',
      'nudge_cancel','nudge_modify_series','nudge_pending_create','nudge_deadline_suggestion')
  AND status = 'PENDING' ORDER BY created_at DESC;                        -- 0 rows -> yes/no step skipped
```

### 5. Time zone and profile: `user/timezone.resolve_timezone`, `user/profile.load`

`users` is read (`timezone`, `location_*`, `linkedin_*`). Nothing is written.

### 6. How every model call is recorded

There is no step in front of the agent: clarifying questions are asked
inside `get_answer` (step 8), only for important questions. Every model
call, there and below, adds to `llm_usage` (one row per day, user, feature,
model) and `llm_daily_spend` (one row per day):

```sql
-- llm_gateway/budget.py _RECORD_SQL: one statement, both tables
WITH usage AS (
  INSERT INTO llm_usage (day, user_id, feature, model, calls, input_tokens, output_tokens, cost_usd, updated_at)
  VALUES ('2026-11-29', '7e1c2a90..', 'agent.research', 'gpt-4o', 1, 1180, 95, 0.003900, now())
  ON CONFLICT (day, user_id, feature, model) DO UPDATE SET
    calls = llm_usage.calls + 1, input_tokens = llm_usage.input_tokens + EXCLUDED.input_tokens,
    output_tokens = llm_usage.output_tokens + EXCLUDED.output_tokens,
    cost_usd = llm_usage.cost_usd + EXCLUDED.cost_usd, updated_at = now()
)
INSERT INTO llm_daily_spend (day, cost_usd, calls, updated_at) VALUES ('2026-11-29', 0.003900, 1, now())
ON CONFLICT (day) DO UPDATE SET cost_usd = llm_daily_spend.cost_usd + EXCLUDED.cost_usd,
  calls = llm_daily_spend.calls + 1, updated_at = now()
RETURNING cost_usd;                       -- the day's total, checked against the $5 cap
```

The same upsert runs after every model and Exa call below. Only the
feature/model row and the amounts change.

### 7. The agent runs: `graph.ainvoke`. Each step is one `checkpoints` row

Every `checkpoints` row has `thread_id = '7e1c2a90-..-0001'`, `checkpoint_ns = ''`,
`type = NULL`, and a `metadata` that includes the run's settings, e.g.

```json
{"step": 1, "source": "loop", "parents": {}, "user_id": "7e1c2a90-..-0001",
 "from_number": "919800000000", "inbound_message_id": "wamid.HBgM..A1", "wi.usage": "agent.reply"}
```

The `checkpoint` column (JSON) keeps the **small values inline** and only
version numbers for `messages`:

```json
{
  "v": 4, "id": "1f1ebcc6-7103-..", "ts": "2026-11-29T10:00:02.410+00:00",
  "channel_values": {"user_id": "7e1c2a90-..-0001", "from_number": "919800000000",
                     "timezone": "Asia/Kolkata", "profile": "Lives in: HSR Layout, Bangalore, India"},
  "channel_versions": {"messages": "00000000000000000000000000000003.0.98..", "user_id": "..02.0.32..", "...": "..."},
  "versions_seen": {"agent": {"branch:to:agent": "..02.0.32.."}, "__start__": {"__start__": "..01.0.09.."}},
  "updated_channels": ["messages", "__pregel_tasks"]
}
```

The **message list** lives in `checkpoint_blobs` (msgpack). It is stored once
per version and holds the whole list, not just what changed.

| checkpoint (step) | parent | source | what happened | `messages` version in `checkpoint_blobs`: the whole list |
|---|---|---|---|---|
| `..6a0` (-1) | none | input | turn input arrives | none yet |
| `..141` (0) | `..6a0` | loop | user message added | **v2** = `[Human "What's the best way to prepare for system design interviews?" (id wi1764410400180-..)]` |
| `..9aa` (1) | `..141` | loop | gpt-4o chose a tool | **v3** = v2 + `[AI tool_calls=[get_answer(question="What's the best way to prepare for system design interviews?", details="") id=call_A1]]` |
| `..4a7` (2) | `..9aa` | loop | `get_answer` finished | **v4** = v3 + `[Tool(call_A1) "*How to prepare for system design interviews*\n\n1. Learn the building blocks [1] ...\n\n*Watch*\n...\n\n*Sources*\n[1] ..." artifact={kind:"research", text:...}]` |
| `..a39` (3) | `..4a7` | loop | gpt-4o's last turn (its words are dropped: research is sent exactly as written) | **v5** = v4 + `[AI "Here's a plan ..."]` |

**`checkpoint_writes`**: each task's output, keyed to the checkpoint the task started from:

| checkpoint_id | task_path | idx | channel | what it holds |
|---|---|---|---|---|
| `..6a0` | `~__pregel_pull, __start__` | 0–5 | messages, user_id, from_number, timezone, profile, branch:to:agent | the turn input |
| `..141` | `~__pregel_pull, agent` | 0 | messages | the AI tool call |
| `..141` | `~__pregel_pull, agent` | 1 | __pregel_tasks | "run get_answer with these args" |
| `..9aa` | `~__pregel_push, tools` | 0 | messages | the tool result (research text) |
| `..4a7` | `~__pregel_pull, agent` | 0 | messages | the final AI message |

### 8. What happens inside `get_answer` (between steps 1 and 2)

1. Clarification first, before any score (`agent/tools/answers/clarify/in_answer.py`): one gpt-4o
   call (`agent.research`) reads the question - its topic, how big it is, whether it may be an emergency,
   what the user already said. If details from the topic's list (`topics.py`) are missing, `get_answer`
   returns the questions instead, sent once as they are with a [Just suggest] button; the next turn
   answers and says what it assumed. Here nothing is missing. (When it does ask, the questions are
   saved as an open item - see "Open items" below - and the button's id names that item.)
   - Then wi-criticality scores the complete question: `POST /v1/classify {"prompt": "What's the best way ...", "context": []}`,
     which answers `{"status": "ok", "band": "critical", "score": 0.88}`. Wi writes no row for it.
2. 0.88 ≥ RESEARCH_THRESHOLD (0.60), so Exa research runs. That's 6 more `llm_usage` upserts:

| feature | model | calls added | input tok | output tok | cost added (USD) | step |
|---|---|---|---|---|---|---|
| agent.research | gpt-4o | 1 | 620 | 140 | 0.002950 | plan the searches |
| agent.research | exa | 3 | 0 | 0 | 0.015000 | 2 searches + 1 YouTube search (Exa's own price) |
| agent.research | gpt-4o | 1 | 5400 | 820 | 0.021700 | write from the sources |
| agent.research | gpt-4o | 1 | 6300 | 830 | 0.024050 | review (fit, costs, no self-promotion, videos) |

Agent model calls (steps 1 and 3) go under `feature = 'agent.reply', model = 'gpt-4o'`:
2 calls, about 3,900 + 5,200 input tokens.

### 9. Sent, logged, done: `turns._answer_and_send`

The reply goes to Meta's API (one WhatsApp message). Then:

```sql
INSERT INTO query_events (id, user_id, phone_number, question_preview, status, duration_ms, error_message, created_at, updated_at)
VALUES ('9b3e..', '7e1c2a90..', '919800000000',
        'What''s the best way to prepare for system design interviews?', 'SUCCESS', 23840, NULL, now(), now());
UPDATE inbound_messages SET status = 'DONE', done_at = '10:00:24.010' WHERE wamid = 'wamid.HBgM..A1';
```

`question_preview` is the first 200 characters of the message.

### 10. Demo cards, after the reply: `demo/expert.py`

The score was ≥ 0.85, so the Wi Expert picks are saved and sent as a carousel:

| token | user_id | expert_id | question | reason | paid_at | expires_at |
|---|---|---|---|---|---|---|
| `xk29..` | `7e1c2a90..` | `priya-sd` | What's the best way to prepare … | Ran 200+ system design mock interviews | NULL | 2026-12-06 10:00:26 |
| `pq71..` | `7e1c2a90..` | `arun-arch` | What's the best way to prepare … | Staff engineer, designs payments systems | NULL | 2026-12-06 10:00:26 |

These rows are in **`expert_recommendations`**, and the pick adds `llm_usage`
(`expert.match`, gpt-4o, +1 call). The Circle cards (`circle.search`) are the same kind of thing.

---

## Message 2, 10:01:10: "Email that to ravi@example.com"

Steps 1–5 are the same as before:
- `inbound_messages` gets row `wamid.HBgM..A2` = RECEIVED;
- `nudge_preferences.last_inbound_at` is set to 10:01:10;
- the repair check reads the latest checkpoint `..a39`: no unanswered tool call;
- `pending_agent_actions` has 0 PENDING rows.

**Clarify** says this is an action and it's ready: `llm_usage` (agent.research, gpt-4o) +1 call.

**The agent** chooses `draft_send_email`, and the tool saves the draft:

```sql
INSERT INTO pending_agent_actions (id, user_id, kind, payload, status, expires_at, executed_result, created_at, updated_at)
VALUES ('d7f0..', '7e1c2a90..', 'send_email',
        '{"to": "ravi@example.com", "subject": "How to prepare for system design interviews",
          "body": "Hi Ravi,\n\nHere is the plan I found:\n1. Learn the building blocks ...\n\nAsha"}',
        'PENDING', '2026-11-29 11:01:12', NULL, now(), now());
```

**`pending_agent_actions`**

| id | user_id | kind | payload | status | expires_at | executed_result |
|---|---|---|---|---|---|---|
| `d7f0..` | `7e1c2a90..` | send_email | `{to, subject, body}` (as above) | **PENDING** | 11:01:12 (+60 min) | NULL |

**Checkpoints for this turn** (the chain continues from `..a39`):

| step | source | `messages` = previous list + |
|---|---|---|
| 4 | input | (turn input) |
| 5 | loop | `[Human "Email that to ravi@example.com"]` |
| 6 | loop | `[AI tool_calls=[draft_send_email(to="ravi@example.com", subject="How to prepare…", body="Hi Ravi,…") id=call_B1]]` |
| 7 | loop | `[Tool(call_B1) "Draft ready - To: ravi@example.com, Subject: How to prepare… Reply 'yes' to send it, or tell me what to change."]` |
| 8 | loop | `[AI "Here's the draft to Ravi… Reply 'yes' to send it."]` |

**Done:**
- `query_events` gets a row (`Email that to ravi@example.com`, SUCCESS, 4120 ms);
- `inbound_messages` `..A2` → **DONE**;
- `llm_usage` (agent.reply, gpt-4o) +2 calls.

Nothing has been sent to Ravi yet.

---

## Message 3, 10:01:40: "yes"

**Received:** `inbound_messages` gets `wamid.HBgM..A3` = RECEIVED, and `nudge_preferences.last_inbound_at` is set to 10:01:40.

**A draft is waiting.** The same `pending_agent_actions` query now finds one row:

```
d7f0.. | send_email | PENDING | expires 11:01:12
-> item d7f0a1b2: "an email to ravi@example.com with subject 'How to prepare for system design interviews'"
   answers: "y" = yes, go ahead; "n" = no, drop it
```

**The one yes/no step** (`drafts/confirm.decide`, the fast model, `llm_usage` agent.confirmation +1 call) sees
every waiting item with its answers, the last 2 turns and the message, and answers `{"decision": "answer", "item":
"d7f0a1b2", "answer": "y"}`. The message the agent sees becomes `[Pending-action classifier: CONFIRM item=d7f0a1b2] yes`.
(With two drafts and nothing showing which one was meant, it says `ask`, and Wi asks which one.)

**The agent** chooses `confirm_pending`, which then:

```sql
SELECT * FROM pending_agent_actions WHERE user_id = '7e1c2a90..' AND kind IN (...) AND status = 'PENDING'
ORDER BY created_at DESC;                                   -- exactly one, not expired -> act on it
SELECT * FROM google_connections WHERE user_id = '7e1c2a90..' AND status = 'ACTIVE';
-- the access token is fresh, so nothing is written here (a refresh would UPDATE last_token_refresh_at)
```

Gmail API: `users.messages.send(userId="me", raw=<MIME To: ravi@example.com ...>)` returns `{"id": "18c2f0a9b7"}`.

```sql
UPDATE pending_agent_actions
SET status = 'EXECUTED', executed_result = '{"message_id": "18c2f0a9b7"}', updated_at = now()
WHERE id = 'd7f0..';
```

| id | kind | status | executed_result |
|---|---|---|---|
| `d7f0..` | send_email | **EXECUTED** | `{"message_id": "18c2f0a9b7"}` |

**Checkpoints:**

| step | source | `messages` = previous list + |
|---|---|---|
| 9 | input | (turn input) |
| 10 | loop | `[Human "[Pending-action classifier: CONFIRM item=d7f0a1b2] yes"]` |
| 11 | loop | `[AI tool_calls=[confirm_pending() id=call_C1]]` |
| 12 | loop | `[Tool(call_C1) "Sent the email to ravi@example.com."]` |
| 13 | loop | `[AI "Sent the email to ravi@example.com."]` |

**Done:**
- `query_events` gets a row (`yes`, SUCCESS, 3010 ms);
- `inbound_messages` `..A3` → **DONE**;
- `llm_usage` (agent.reply, gpt-4o) +2 calls.

---

## Open items: everything Wi is waiting on (`agent/tools/approvals/open_items.py`)

Every question Wi is waiting on is one row in `pending_agent_actions` (no new table):
drafts (`send_email`, `create_event`, ...), reminder questions, a tool's missing details
(`awaiting_details`), clarifying questions (`clarify_questions`, 30 min) and the plan offer
(`plan_offer`, 1 day).

- **Buttons carry the item's id**: `oi:<ref>:<code>`, e.g. `oi:3f2a9c1b:s` for [Just suggest].
  `ainvoke_agent` sends a tap straight to that item - the reply matcher never sees it.
  [Drop it] and [No thanks] are answered directly with no model call.
- **A newer question parks the older one** (clarifying questions and a tool's missing details;
  drafts and reminder questions are never parked): `payload.parked = true`.
- **Typed replies** still go through the one matcher (`confirm.py`), which prefers the newest
  item that isn't parked. A typed answer to clarifying questions or the plan offer closes it.
- **The resume offer**: when a reply asks nothing new and an item is parked, Wi adds one message,
  once per item: "Your question "..." is still waiting for a few details - want to finish it?"
  with **[Finish it]** (`oi:<ref>:resume`, asks the question again) and **[Drop it]**
  (`oi:<ref>:drop`, cancels it).
- `OPEN_ITEMS_ENABLED=false` falls back to the old fixed button ids (`clarify:just_suggest`, `plan:make`).

## Every table after the three messages

**`inbound_messages`**

| wamid | from_number | status | received_at | done_at |
|---|---|---|---|---|
| `wamid.HBgM..A1` | 919800000000 | DONE | 10:00:00.120 | 10:00:24.010 |
| `wamid.HBgM..A2` | 919800000000 | DONE | 10:01:10.050 | 10:01:14.170 |
| `wamid.HBgM..A3` | 919800000000 | DONE | 10:01:40.020 | 10:01:43.030 |

**`pending_agent_actions`**: `d7f0..` `send_email` **EXECUTED** `{"message_id":"18c2f0a9b7"}`

**`query_events`**: 3 rows (the first 200 characters of each message, SUCCESS, 23840 / 4120 / 3010 ms)

**`llm_usage`** (what these three messages added today)

| feature | model | calls | what |
|---|---|---|---|
| agent.reply | gpt-4o | 6 | 2 per turn: the agent choosing a tool, then answering |
| agent.research | gpt-4o | 4 | clarification, research plan, write, review |
| agent.research | exa | 3 | 2 searches + 1 video search |
| agent.confirmation | gpt-4o | 1 | "yes" → CONFIRM |
| expert.match | gpt-4o | 1 | picking the experts |

**`expert_recommendations`**: 2 rows (from message 1)

**`checkpoints`**: 14 rows (steps -1 … 13), one chain, each pointing to its parent

**`checkpoint_blobs`**: about 12 `messages` versions, each the whole list so far
(the last one has 15 messages), plus small `__start__` / `__pregel_tasks` values

**`checkpoint_writes`**: about 20 rows, one or more per task (input, each model step, each tool)

---

## What happens to these rows later

| When | Job | Rows |
|---|---|---|
| Every minute | restart recovery (`whatsapp/recovery.py`) | `inbound_messages` still `RECEIVED` after 4 min (from the last 30 min) → `RECOVERING` → resumed or apologised → `DONE` |
| 1 day after `expires_at` | chat retention (`agent/memory/chat/retention.py`, every 6 h) | `pending_agent_actions` row deleted |
| 30 days later | chat retention | turns older than 30 days → one summary message; their `checkpoints` / `checkpoint_blobs` / `checkpoint_writes` deleted; `query_events.question_preview` blanked |
| Account deleted | `DELETE /internal/users/{id}` | both threads (all 3 checkpoint tables), the knowledge graph, then the `users` row, which cascades to every table keyed by `user_id` |

## Where the email text ends up

The body of the email to Ravi is stored in:
- `pending_agent_actions.payload`;
- the thread: `checkpoint_blobs` holds the `draft_send_email` tool call's arguments and the tool's reply;
- `checkpoint_writes`, for the same steps.

All of these are deleted by the jobs above: the draft row a day after it
expires, and the thread's copies after 30 days. The research answer text is
stored only in the thread.
