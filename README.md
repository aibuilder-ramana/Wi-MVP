# Wi-MVP

Wi — a personal AI assistant ("We" + "AI" → "Wi"). This repo holds the **server-side backend**
only: Gmail/Calendar ingestion into a Graphiti temporal knowledge graph (Neo4j), a WhatsApp agent
over it, and a phone+OTP web login with account settings/workspace management.

The Android app, its on-device AI layer, and the minimal backend it talks to moved to a separate
repo — see [Wi-MVP-App](https://github.com/aibuilder-ramana/Wi-MVP-App) (full commit history for
that side of the project is preserved there).

## Layout

```
wi_data_access/           Postgres models, Neo4j/Graphiti (GraphService), S3
wi_ingestion/              Google Workspace connectors → knowledge graph
wi_super_root/             The LangGraph WhatsApp agent - see docs/LANGGRAPH_AGENT_PLAN.md
wi_answer_query/           Personal-RAG answer pipeline, called by wi_super_root as a tool
wi_personfinder/            Real-network people matching, called by wi_super_root as a tool
wi_nudges/                  Typed reminders (Nudges Phase 1): tool logic + the always-on WhatsApp delivery worker - see docs/NUDGES_RUNBOOK.md
wi_demo/                   The simple, non-agent WhatsApp demo pipeline (answer + recommendation)
wi_web_service/            Phone+OTP web login, Google OAuth, settings/workspace API
llm_gateway/                Chat completions + embeddings + reranking, for all of the above
docs/ARCHITECTURE.md       Design rationale, start here
```

## Server-side backend

Gmail/Calendar ingestion into a Graphiti temporal knowledge graph (Neo4j), a WhatsApp agent over
it (`wi_super_root`, built on LangGraph - see `docs/LANGGRAPH_AGENT_PLAN.md`), and a phone+OTP web
login with account settings/workspace management (`wi_web_service`'s `/login`, `/settings`,
`/workspace`). Every LLM/embedding call across these services is routed through `llm_gateway`
rather than any service holding a provider key directly.

## Running it

```bash
cp .env.example .env        # fill in real values
make infra                  # Postgres, Neo4j, Redis, MinIO
make migrate                # Alembic, against wi_data_access's models
make services                # all services
```

See **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** for the full design rationale and
**[docs/LANGGRAPH_AGENT_PLAN.md](docs/LANGGRAPH_AGENT_PLAN.md)** for the agent's tool-by-tool
design, kept in one place rather than scattered per-service notes.

## License

MIT
