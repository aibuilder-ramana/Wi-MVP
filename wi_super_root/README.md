# wi-super-root: Wi on WhatsApp

The service that answers when you message Wi on WhatsApp. It receives Meta's
webhook, asks first when details are missing, answers with one LangGraph
agent that can read and act on your Gmail, Calendar, reminders and more, and
sends the reply back on WhatsApp.

## How a message flows

```
Meta webhook                    whatsapp/webhook.py
  └─ one turn per person        whatsapp/turns.py         (in order; "still working" note; time limit)
       └─ the agent             agent/graph.py + agent/tools/
            ├─ Gmail, Calendar, reminders, food, user tools (missing details: agent/clarify/, drafts with Yes / No)
            └─ get_answer       agent/tools/answers/      (the tool; its steps: agent/answers/run.py + steps/)
                 ├─ score once  answers/criticality/      (Ramana's wi-criticality, the question alone)
                 ├─ >= 0.60     agent/clarify/question.py (missing details? ask once, assume the rest)
                 ├─ >= 0.85     answers/write/research.py + exa.py (Exa: steps, videos, sources; expert cards after)
                 └─ otherwise   answers/write/web_search.py        (quick answer)
  └─ reply                      whatsapp/formatting.py -> whatsapp/send.py
```

**A restart mid-turn** (crash or deploy): the next turn first answers any tool
call left without a result (`memory/chat/checkpoints.py`), so the thread stays valid,
and `whatsapp/recovery.py` continues the cut-off run from its checkpoint and
sends the answer - or, if there is nothing to continue, apologises once and
asks the person to send it again. Messages are tracked in `inbound_messages`
(RECEIVED -> DONE/FAILED).

The criticality service is called only from `get_answer`: greetings,
reminders, email, calendar and food never call it. The threshold is
`RESEARCH_THRESHOLD` (default 0.85). Scoring runs for demo numbers in
criticality "gate" mode; everyone else gets the quick answer.

## File map

```
server.py            FastAPI app: routes, startup, background jobs
internal_api.py      every endpoint our other services call (service token):
                     scheduled tasks, Google connected, account deletion
config.py            this service's settings (AgentConfig, AppConfig)
telemetry.py         metrics (wi.agent.*)
evals.py             tool-routing evals: python3 -m wi_super_root.evals

whatsapp/            WhatsApp in and out
  webhook.py           Meta webhook: signature check, taps, messages
  inbound.py           inbound message records, button taps
  turns.py             one turn at a time per person, the reply pipeline
  formatting.py        Markdown -> WhatsApp formatting, splitting long replies
  recovery.py          every minute: answers (or apologises for) messages a restart cut off
  reply.py send.py     AgentReply / OutboundMessage, sending through wi_meta
  cards/               carousel cards and templates (demo)

agent/               the one LangGraph agent
  graph.py             graph, ainvoke_agent()
  system_prompt.py     who Wi is: the system prompt (personality, rules, tools)
  state.py
  llm.py               the agent's chat model, and fast_client() for small calls
  reply/               every message first (docs/agent/AGENT_FLOW_DESIGN.md)
    router.py               what it is: an answer to something waiting, a change, which one?, thanks,
                            rubbish or a new request - one small model call
    handle.py               what happens next, in code: yes/no carried out, answers to questions
                            run get_answer, thanks and rubbish replied to; only new requests reach the agent
  waiting/             what Wi is waiting on the user for (pending_agent_actions)
    store.py                save, find, describe, expire
    drafts.py               yes -> the write, no -> cancelled; drafts shown with [Yes] [No]
    open_items.py           buttons that carry their item's id, parking, "finish it?"
  answers/             everything behind get_answer
    run.py                  answer(): the steps, in order, until one has the reply
    steps/                  one file per step: already asked? clarify, score, follow-up, write, plan offer
    criticality/            the wi-criticality score of the complete question
    write/                  research.py + exa.py (deep, with sources) or web_search.py (quick)
    plan.py                 buttons around an answer: Just suggest, Make it a plan, weekly check-in
  clarify/             ask once, only what Wi can't decide - one file per use case (docs/agent/AGENT_FLOW_DESIGN.md)
    question.py             questions (get_answer): understand, ask only what flips the answer and is
                            costly to guess, assume and say the rest
    email.py calendar.py    an email (who, what it says), an event (what, when): the answer is filled
                            in code and drafted with Yes / No, or asked once more
    food.py                 a food order (what to order): the agent carries the answer on
    missing_details.py      shared: ask, keep the request waiting, fill from the answer, recall
  memory/              what Wi knows about the user, one file per table (docs/agent/MEMORY_DESIGN.md)
    user_attributes.py      users table: who they are (name, area + city, time zone, work) - and the time zone rules
    user_preferences.py     user_preferences: how to treat them - in every message
    user_memories.py        user_memories: facts about their life (some short-term) - only the ones that match
    user_profile_imports.py user_profile_imports: the "about me" from Claude / ChatGPT
    save_checks.py          the small model calls before anything is saved (remember / forget)
    chat/                   the conversation (LangGraph's checkpoint tables)
      checkpoints.py          storage (checkpoint after every step) + repair of a turn a restart cut off
      messages.py             time-stamped message ids, the summary message
      window.py               how much of it each part sees (agent: summary + last 10 turns;
                              clarification: last 3; reply router 2) - the only reader
      retention.py            every 6 h: old turns become a summary, ended memories deleted
  connections/         the user's linked accounts, one file each: google.py swiggy.py linkedin.py,
                       and their tools: google_tool.py (connect_account), linkedin_tool.py
                       (connect_linkedin, career_context)
  tools/               grouped by folder; the agent sees one flat list
    user/                about_me, remember, forget, update_profile (name, area + city, time zone)
    answers/             get_answer - the only answer tool (thin: calls agent/answers/run.py)
    google/              email_tool.py calendar_tool.py
    reminders/           manage_reminders (the wi_nudges package)
    food/                Swiggy: search, menu, cart, order, track

onboarding/          signup.py: a new number's first message creates the account (plain code)
demo/                Circle and Wi Expert carousels (demo numbers only)
```

## Running it

The container starts `uvicorn wi_super_root.server:app`. Locally:
`docker-compose up wi-super-root`, or `python3 -m pytest wi_super_root/tests`
for the tests (set `NUDGES_TEST_DATABASE_URL` to a disposable Postgres to
include the database tests).

Every new package folder must be listed in `pyproject.toml`
(`test_packaging.py` checks this), or it may not be installed in the image.

## Evals (run by hand, never in CI)

Live-model checks of each narrow model call; run one when its prompt or the
model changes. `tests/test_evals_cases.py` keeps every case well-formed.

    python3 -m wi_super_root.evals_reply_router     every kind of waiting item, several waiting, one message answering several
    python3 -m wi_super_root.evals_missing_details  an answer to "What should the email say?" / "When should it be?"
    python3 -m wi_super_root.evals_reminders        reminder times (fixed "now") and reminder settings
    python3 -m wi_super_root.evals_untrusted        instructions hidden in emails / invites are never acted on
    python3 -m wi_super_root.evals_clarify          high-stakes questions read two ways get asked which; clear ones get nothing extra
    python3 -m wi_super_root.evals                  whole conversations through the agent
