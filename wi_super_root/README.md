# wi-super-root: Wi on WhatsApp

The service that answers when you message Wi on WhatsApp. It receives Meta's
webhook, works out what you need (asking first when details are missing),
answers with a LangGraph agent that can read and act on your Gmail, Calendar,
reminders and more, and sends the reply back on WhatsApp.

## How a message flows

```
Meta webhook                 whatsapp/webhook.py
  └─ one turn per person     whatsapp/turns.py        (in order; "still working" note; time limit)
       ├─ criticality score  criticality/             (Ramana's service, alongside)
       ├─ ask first?         clarify/readiness.py     (missing details -> questions; quotes verified)
       │   └─ critical?      clarify/router.py  ->  research/answer.py (Exa, steps, sources, videos)
       └─ the agent          agent/graph.py + agent/tools/
  └─ reply                   whatsapp/formatting.py -> whatsapp/send.py
```

## File map

```
server.py            FastAPI app: routes, startup, background jobs
config.py            this service's settings (AgentConfig, AppConfig)
telemetry.py         metrics (wi.agent.*)
evals.py             tool-routing evals: python3 -m wi_super_root.evals

whatsapp/            WhatsApp in and out
  webhook.py           Meta webhook: signature check, taps, messages
  inbound.py           inbound message records, button taps
  turns.py             one turn at a time per person, the reply pipeline
  formatting.py        Markdown -> WhatsApp formatting, splitting long replies
  reply.py             AgentReply / OutboundMessage
  send.py              sending through wi_meta
  cards/               carousel cards and templates (demo)

internal_api/        service-to-service endpoints (service token)
  tasks.py             scheduled agent tasks, account deletion
  graph_admin.py       graph admin

agent/               the LangGraph agent
  graph.py             system prompt, graph, ainvoke_agent()
  state.py llm.py checkpointer.py
  memory/              conversation thread and the 30-day retention sweep
  tools/               email, calendar, reminders, food, location, search...

clarify/             before the agent: ask first, then route
  readiness.py         is the message ready? which details are missing?
  router.py            clarify -> criticality -> Exa research or the agent

research/            Exa research for critical requests
  exa.py               Exa search client (cost counted in the daily budget)
  answer.py            plan, search, write, review; sources and videos

criticality/         client for the wi-criticality service
user/                what Wi knows about the user
  profile.py location.py timezone.py
  connections/         google.py swiggy.py linkedin.py
drafts/              drafts waiting for a yes or no, and the reply classifier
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
