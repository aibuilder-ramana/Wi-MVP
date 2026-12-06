# Agent flow design: reply, waiting, clarify, user, connections

Status: agreed 2026-12-06. Built in the PRs listed at the end, in that
order; each PR moves only the files it touches.

## Why

Wi grew one tool at a time. The same jobs are now done in several places:

- **Clarify** lives in 4 places: `answers/clarify/in_answer.py` (questions),
  `google/clarify.py` (email, calendar), `food/clarify.py`, and inside
  `wi_nudges` (reminders), with `approvals/awaiting.py` as the shared part.
- **Replies to Wi** (yes/no, answers to questions) go through a classifier
  that only runs when something is waiting, writes a note in front of the
  message, and relies on the agent following the prompt to call
  `confirm_pending` / `cancel_pending` or `get_answer` again.
- **Thanks and rubbish** have no handler: they fall through to the agent.
- **User data** has 5 small tools: `set_timezone`, `set_location`,
  `remember`, `forget`, `about_me`.
- **Names** don't match: `approvals/` and `pending_agent_actions` hold
  drafts, but also questions and offers that are not approvals.

## The flows Wi must handle

| User wants | Flow |
|---|---|
| Gmail / Calendar write | clarify (who, what, when) -> draft -> yes / no / ignore -> write |
| Food order | clarify (what) -> search, menu, cart -> draft -> yes / no / ignore -> order |
| Reminder | clarify (what, when; free text ok) -> yes / no / ignore -> create |
| Answer to a question | clarify (only what flips the answer) -> answer / Just suggest -> answer |
| Look something up | no clarify: search emails, events, free slots -> answer |
| Preferences, facts, attributes | save (checked first); `about_me`, `forget` |
| Connect Google / LinkedIn | asked only when a tool needs it, or the user asks |

Any of these can be followed by "thanks" / "ok". Rubbish text gets one short
"didn't get that" and nothing else runs.

## 1. The reply router: every message, first

One small fast-model call (structured output, under the daily budget) on
**every** message, before the agent. It sees what is waiting (drafts,
questions, offers, parked ones too) and the last few messages, and returns:

| Decision | Example | What happens |
|---|---|---|
| `answer` (item, answer) | "yes", "send it", "no", "backend role, 2 weeks", Just suggest | code hands it to the item's owner (below) |
| `modify` (item) | "make it 3pm" | the owner re-drafts and shows it again |
| `drop` (item) | "never mind" | item closed: "Okay, I've dropped it." |
| `which` | a bare "yes" with two drafts waiting | "Which one do you mean?" listing them |
| `ack` | "thanks", "ok", 👍 | a short reply; waiting items stay |
| `rubbish` | "asdfgh" | "Sorry, I didn't get that - what can I help with?" |
| `new` | "what's the weather?" | the agent runs; a waiting question is parked |

For an `answer` to questions it also returns the **complete request**:
"prepare for LLD" + "backend, 2 weeks" -> "Prepare for an LLD interview for
a backend role in 2 weeks".

An answer plus a new request in one message: the answer goes to its item,
then the agent runs on the rest. One message answering several items
("yes send it, and tomorrow for the reminder"): the router returns one
answer per item (`Decision.more`), all carried out in order; if any part
can't be placed, it asks which instead of doing half. A part only the agent
can finish runs the agent once, first, on the whole message. The router
sees at most the 10 newest waiting items.

**Who handles an answer (in code, the agent does not run):**

| Item | Owner | Does |
|---|---|---|
| email / calendar / food draft | `waiting/drafts.py` | yes -> the write; no -> cancelled |
| reminder question | `wi_nudges` | its answer, its reply as returned |
| missing details (email, calendar) | `clarify/<kind>.py` | fill the fields (narrow LLM call), draft if complete, else ask once for what is still required; what code can't finish (a recipient to look up, a time it can't read) goes to the agent with a note |
| missing details (food) | the agent, with a note | the search's results need the agent to pick from the menu |
| clarifying questions | `clarify/question.py` | `get_answer` on the complete request; never asks again, assumes and says the rest |
| plan offer | `answers/plan.py` | make the plan / "No problem." |

Removed: `reply_to_user`, `confirm_pending`, `cancel_pending`, the
classifier notes in the system prompt.

Cost: one fast call per message (today it runs only when something waits).
When unsure, the router says `which` or `new`, never guesses an item.

**Buttons first.** Every draft carries [Yes] [No], every reminder question
its options. A tap goes straight to its item by id (`oi:<ref>:<code>`), no
model involved; the router mostly sees typed replies.

**Every reply is in the chat.** A reply made by code (a yes carried out,
"which one?", a thanks) is written to the conversation thread like an
agent turn, so the next message has it as context.

**Decision log.** Every router decision is logged and counted
(`wi.agent.reply.decisions{decision}`) with how it ended, so misroutes show
in Grafana without evals. Offline tests (fake model) cover the hard cases:
yes with two drafts, thanks after a question, rubbish, answer + new request.

## 2. Waiting items: one shape

`pending_agent_actions` keeps all of them (no migration now; renamed to
`open_items` in the next schema cleanup batch). One payload shape for every
kind:

```
kind        email_draft | event_draft | food_draft | reminder_question |
            missing_details | clarify_questions | plan_offer
request     what the user asked, in their words
known       fields / facts already given
missing     what is still needed (for questions: with priority)
draft       what will be done on yes (drafts only)
asked       the exact text Wi sent
parked      true when a newer question came in
```

Expiry: drafts and missing details 15 min, clarifying questions 30 min,
plan offer 24 h (as today). A parked item is offered once: "X is still
waiting - finish it?" [Finish it] [Drop it].

## 3. One clarify, one file per use case

```
clarify(kind, request, known) -> Ask(questions) | Go(assumptions)
```

| File | Strategy |
|---|---|
| `clarify/question.py` | understand; priority = changes_answer x cost_if_wrong, ask from 6; max 0/1/3/3 by complexity; likely options; Just suggest |
| `clarify/email.py` | required: to, what it says. Wi writes subject and wording |
| `clarify/calendar.py` | required: what, when. Wi picks 30 min, title |
| `clarify/food.py` | required: what to order |
| `clarify/reminder.py` | required: what, when, which day, time zone, this one or all future ones |
| `clarify/missing_details.py` | shared: ask, save as waiting, recall what was given, finish |

Shared rules: ask once, only what Wi can't decide, all at once; everything
not asked is assumed and said; same question format and buttons.

Built (step 3): `clarify.answer(user_id, payload, reply, config)` runs the
use case's `finish()`: one fill call (`Feature.AGENT_CLARIFY`), a detail
counts only if its quote is in the user's own words, an event time is read
in their time zone and must not be past, a second miss goes to the agent.
The tools' drafting is `make_draft()` in `email_tool.py` / `calendar_tool.py`,
shared by the tool and the code path. `question.py` keeps its own entry
(get_answer's step 2): its strategy is the question check, not fields.

## 4. User data: fewer tools

| Tool | Does |
|---|---|
| `update_profile` | attributes: name, time zone, area + city (never street) - replaces `set_timezone`, `set_location` |
| `remember` | preferences and life facts; the save check picks the table (users don't know the difference) |
| `forget` | asks for a yes, then deletes |
| `about_me` | what Wi knows |

Storage stays one file per table in `agent/memory/`; the time zone and
location logic moves into `user_attributes.py`.

## 5. Reminders: the conversation in the tool, `wi_nudges` the engine

Today `wi_nudges` is both the reminder engine and a second small agent:
`commands.py` understands create / list / move / cancel, asks its own
questions and writes the reply text; `time_rules.py` was a hand-written
grammar for "tomorrow at 3" / "every Friday" (replaced in 4a, below).

After:

- **The agent tool** (`agent/tools/reminders/` + `clarify/reminder.py`)
  owns the conversation: one narrow fast-model call turns the message into
  typed fields (what, kind, time or repeat rule, time zone, which existing
  reminder); clarify asks what is missing through the shared waiting items
  and buttons; it writes the confirmation and the list.
- **`wi_nudges`** is the engine only, with typed calls and no conversation:
  `create(user, title, kind, schedule)`, `modify`, `cancel(scope)`,
  `snooze`, `complete`, `list` returning data; storage, the state machine,
  repeat-date maths, the worker that sends due reminders and the
  Done / Snooze buttons on them; deadline suggestions from email.
- **Times are never guessed**: the model returns structured fields, code
  checks them (a real date, not in the past, a valid zone), anything
  unclear is confirmed with the user before saving.

## 6. Connections

Google, LinkedIn, Swiggy linking in one place: `agent/connections/`
(`google.py`, `linkedin.py`, `swiggy.py`, and the tools: `google_tool.py`
with `connect_account`, `linkedin_tool.py` with `connect_linkedin`,
`career_context`) - built in step 5, a move with no behaviour change. Still asked only when a tool needs it
or the user asks. Progressive onboarding (offering LinkedIn after a career
question, etc.) is a separate design, not in this work.

## Layout

```
agent/
  graph.py  llm.py  state.py  system_prompt.py
  reply/        router.py  small_talk.py
  waiting/      store.py  drafts.py  open_items.py
  clarify/      __init__.py  missing_details.py  question.py  email.py
                calendar.py  food.py  reminder.py
  memory/       user_attributes.py  user_preferences.py  user_memories.py
                user_profile_imports.py  save_checks.py  chat/
  connections/  google.py  linkedin.py  swiggy.py  google_tool.py  linkedin_tool.py
  answers/      run.py  steps/  criticality/  write/  plan.py   (behind get_answer)
  tools/        user/  answers/ (get_answer only)  google/  food/  reminders/
```

## Order (one PR each; tests only, no evals; each moves only what it touches)

1. **Reply router + waiting** - `reply/`, `waiting/` (from `approvals/`);
   every message; ack, rubbish, yes / no / drop / which in code; answers to
   questions and the plan offer run `get_answer` in code; [Yes] [No] on
   drafts; code replies written to the thread; decision log. Removes
   `reply_to_user`, `confirm_pending`, `cancel_pending`.
2. **`update_profile`** replaces `set_timezone` and `set_location`.
3. **One `clarify/`** with the question, email, calendar and food
   strategies; missing details answered in code (email, calendar).
4. **Reminders**, in three PRs:
   - 4a: times read by one narrow call (`wi_nudges/reading.py`), the
     grammar and its model fallback deleted; the rules stay in
     `time_rules.py`.
   - 4b: typed fields from the agent's tool call (already structured
     output, so no extra model call): `setting` (time zone, reminders
     on/off, hide/show text, promise / deadline suggestions on/off) and
     `why`; a title is required. The settings / title / "why" regexes and
     the webhook's "stop suggesting promises" path are deleted - that
     message goes to the agent like any other.
     A settings call without a setting: one narrow call reads it from
     their words (`reading.read_setting`, checked against the known
     settings); still unclear, the user is asked.
   - 4c: one time-zone rule. Storage was already one (`users.timezone`,
     migration c5e9a2d4f7b1); now reminders pick it like the agent: named
     in the request > stored > Calendar > the phone country's single zone
     (said in the reply; +1 still asked), stored through
     `User.set_timezone` (never a weaker source over a stronger one).
     The reminder questions (which day, month end, confirm, scope) already
     live on the shared waiting items with buttons and are read by the
     reply router; moving their wording into `clarify/reminder.py` is a
     relocation with no user-visible change - left for later.
5. **`connections/`**.

## Risks

- **One more fast call per message** (~0.5-1 s, small cost) - in exchange
  the agent no longer runs for yes/no, thanks, rubbish and answers.
- **Yes runs in code**: the router must never guess. Unsure -> `which`.
- **Others' open PRs** (#234 nudges dates, #235 criticality record) touch
  files that step 1 moves; they will need a rebase.
- Behaviour is checked with tests and real messages from a demo number;
  no evals (they cost real model credits).
