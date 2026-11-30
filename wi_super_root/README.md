# wi-super-root: Wi on WhatsApp

The service that answers when you message Wi on WhatsApp. It receives Meta's
webhook, asks first when details are missing, answers with one LangGraph
agent that can read and act on your Gmail, Calendar, reminders and more, and
sends the reply back on WhatsApp.

## How a message flows

```
Meta webhook                    whatsapp/webhook.py
  └─ one turn per person        whatsapp/turns.py         (in order; "still working" note; time limit)
       ├─ 1. ask first?         clarify/                  (the ONE place Wi asks clarifying questions)
       └─ 2. the agent          agent/graph.py + agent/tools/
            ├─ Gmail, Calendar, reminders, food, user tools
            └─ get_answer       agent/tools/answers/      (only for questions that need the web)
                 ├─ score once  answers/criticality/      (Ramana's wi-criticality, the question alone)
                 ├─ >= 0.85     research.py + exa.py      (Exa: steps, videos, sources; expert cards after)
                 └─ otherwise   web_search.py             (quick answer)
  └─ reply                      whatsapp/formatting.py -> whatsapp/send.py
```

**A restart mid-turn** (crash or deploy): the next turn first answers any tool
call left without a result (`memory/thread.py`), so the thread stays valid,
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

clarify/             before the agent: the one clarifying step
  readiness.py         is the message ready? which details are missing?
  router.py            ask, or hand the agent the message with the details note
  pending.py           Wi's questions in the thread; does the reply answer them?

agent/               the one LangGraph agent
  graph.py             system prompt, graph, ainvoke_agent()
  state.py
  llm.py               the agent's chat model, and fast_client() for small calls
  memory/              everything Wi knows, one file each (docs/MEMORY_DESIGN.md)
    soul.py              who Wi is: the system prompt
    identity.py          who the user is: users table (time zone, city, work)
    preferences.py       how to treat them (user_preferences) - every message
    memory.py            long-term facts (user_memories) - only the ones that match
    shape.py             the small model calls for remember / forget
    context.py           how much of the conversation each part sees (agent: summary + last 10 turns;
                         clarify 3 turns; yes/no 2; criticality: user's last 2 from 30 min) - the only reader
    thread.py            storage (checkpoint after every step) + repair of a turn a restart cut off
    messages.py          time-stamped message ids, the summary message
    retention.py         the 30-day sweep: old turns become a summary
  tools/               grouped by folder; the agent sees one flat list
    user/                about_me, remember, forget, set_timezone, set_location,
                         connect_account (Google), connect_linkedin, career_context
                         + location.py timezone.py connections/ (google, swiggy, linkedin)
    answers/             get_answer - the only answer tool
                         + criticality/ research.py exa.py web_search.py (plain functions)
    google/              email_tool.py calendar_tool.py
    reminders/           manage_reminders (the wi_nudges package)
    food/                Swiggy: search, menu, cart, order, track
    drafts/              confirm_pending / cancel_pending (tools.py) for whatever is waiting -
                         drafts and reminder questions (pending.py); the one yes/no step
                         that reads the answer (confirm.py)

onboarding/          the chat before sign-up
demo/                Circle and Wi Expert carousels (demo numbers only)
```

## Running it

The container starts `uvicorn wi_super_root.server:app`. Locally:
`docker-compose up wi-super-root`, or `python3 -m pytest wi_super_root/tests`
for the tests (set `NUDGES_TEST_DATABASE_URL` to a disposable Postgres to
include the database tests).

Every new package folder must be listed in `pyproject.toml`
(`test_packaging.py` checks this), or it may not be installed in the image.
