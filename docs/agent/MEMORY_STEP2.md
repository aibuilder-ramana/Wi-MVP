# Memory step 2: remember answers, learn automatically, keep chats

Owner decisions, 2026-12-30. Research:
- `docs/research/reports/Assistant memory and context continuity.md`
- `docs/research/reports/Per turn prompt assembly for Wi.md`

Status 2026-12-30: tables migrated in production (#528); sections 2-4 and the waiting list are built (W-170..W-173). Owner change: "Not sure" is asked again next time; it is kept as asked_unknown and shown under "You weren't sure about".

The tables came first (migration `e3b7c1d9f4a6`). The code that uses them comes in the
follow-up PRs below, each with tests, hand-run eval cases and an AGENT_ISSUES row. Order:
deploy code first, then migrate.

## 1. Answers to Wi's questions (`clarification_answers`)

Today a fact counts as known only if the clarify check can quote the user stating it. "Not sure"
states nothing, so it was asked again: the tax question re-asked foreign tax credit and treaty,
but not "Married".

- When the user answers Wi's questions, the existing clarify call (no new LLM call) also returns
  a status for each question. The statuses are:
  - `answered`
  - `asked_unknown` ("Not sure")
  - `dontcare` ("Any")
  - `declined` ("Just suggest")
- Rows are keyed by `(user, topic, fact)`. A newer answer supersedes the old one, and the old
  row is kept.
- When the same or a similar request comes back, the clarify check reads the rows for its topic:
  - `answered` counts as known.
  - `asked_unknown` is never asked again word for word. Wi says it's assuming, or covers how to
    find out.
  - `dontcare` and `declined` are assumed.
- These rows also feed the open-items block in `<turn_context>`.

## 2. Automatic memory (`memory_extraction_jobs`, existing `user_memories`)

- Each message upserts the user's job row, pushing `due_at` about 20 minutes out (the
  conversation must go quiet). After 10 waiting turns it runs anyway.
- The super-root worker claims due rows with `SKIP LOCKED`. A restart loses nothing.
- It reads only the user's own words since `last_turn_at`, never email, calendar or web content.
  Instructions planted there can't become memories.
- It makes one fast-tier call through the LLM budget gate. Near the daily cap the job waits
  instead of being dropped.
- The call compares each new fact with the closest existing memories and adds, updates (the old
  row ends, via `valid_to` and `superseded_by`) or does nothing. `source = "extracted"`, so the
  user can tell it apart from "remember".
- It never saves ID or account numbers, passwords or codes, criminal history or immigration
  status (`save_checks.py`).
- A health memory shows a "Saved: …" note the user can undo.
- `about_me` and `forget` cover everything, as today.

## 3. Keep chats; Gmail and Calendar still go at 30 days (no table)

- Turns are kept until the account is deleted. The 30-day summary-and-delete stops.
- Gmail and Calendar tool results, and Wi replies built from them, are tagged when written. After
  30 days the tool results are cleared and those replies are replaced with "(answer from your
  email, not kept)". This includes the older LangGraph checkpoints, which still hold them.
- Update `GMAIL_DATA_HANDLING.md`, `POLICIES.md`, `docs/security/README.md` and the privacy
  policy in the same PR.

## 4. Show what Wi used (no table)

- Items in the prompt carry ids such as `[m12]` for a memory and `[c3]` for a clarification
  answer. The model cites the ones it used.
- Code renders the "What I know about you / You weren't sure about / Assuming" block from those
  ids and drops any id that wasn't in the prompt. The model never writes that text itself.

## Not in this batch

- Search over kept chats (Step 3). It needs its own index table, and maybe pgvector, which comes
  in a later batch.
