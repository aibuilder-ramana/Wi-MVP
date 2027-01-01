# Wi-MVP

Wi — a personal AI assistant ("We" + "AI" → "Wi"). This repo holds the **server-side backend**
only: Gmail/Calendar ingestion into a Graphiti temporal knowledge graph (Neo4j), a WhatsApp agent
over it, and a phone+OTP web login with account settings/workspace management.

The Android app, its on-device AI layer, and the minimal backend it talks to moved to a separate
repo — see [Wi-MVP-App](https://github.com/aibuilder-ramana/Wi-MVP-App) (full commit history for
that side of the project is preserved there).

## Layout

```
wi_connectors/            Every data source (wi_google: Gmail via Pub/Sub; wi_linkedin) → S3 + Kafka ingestion events
wi_consumers/             Everything that reads those Kafka events:
  wi_rag/                   writes each email into Graphiti (graph/ = GraphService + ontology); answer/ = RAG answer pipeline
  wi_nudges/                typed reminders + deadline detection; its own always-on WhatsApp delivery worker - see docs/nudges/NUDGES_RUNBOOK.md
  wi_personfinder/          real-network people matching, called by wi_super_root as a tool
wi_super_root/            The LangGraph WhatsApp agent (also hosts the wi_rag and wi_personfinder consumers) - see docs/agent/LANGGRAPH_AGENT_PLAN.md
wi_web_service/           Phone+OTP web login, Google OAuth, settings/workspace API
wi_common/                Shared by everyone: config/, db/ (session, models, migrations), events/ (Kafka + outbox), storage/ (S3), google/ (OAuth), security/, utils/
llm_gateway/              Chat completions + embeddings + reranking, for all of the above
redpanda/                 The Kafka broker's Railway settings (runs the official image; see redpanda/README.md)
docs/architecture/ARCHITECTURE.md      Design rationale, start here
```

## Server-side backend

Gmail/Calendar ingestion into a Graphiti temporal knowledge graph (Neo4j), a WhatsApp agent over
it (`wi_super_root`, built on LangGraph - see `docs/agent/LANGGRAPH_AGENT_PLAN.md`), and a phone+OTP web
login with account settings/workspace management (`wi_web_service`'s `/login`, `/settings`,
`/workspace`). Every LLM/embedding call goes through the `llm_gateway` package, which each
service imports in-process: the services that make LLM calls hold the provider key themselves,
under the shared daily budget. Which service may hold which secret is listed in
`llm_gateway/secret_policy.py` (and docs/security/SECRETS.md), and an alert fires on any other.

## Running it

```bash
cp .env.example .env        # fill in real values
make infra                  # Postgres, Neo4j, Redis, MinIO
make migrate                # Alembic (wi_common/db/migrations)
make services                # all services
```

Before your first commit, run `pip install pre-commit && pre-commit install` so every commit
runs the same ruff and mypy checks as CI (`.pre-commit-config.yaml`).

See **[docs/architecture/ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md)** for the full design rationale and
**[docs/agent/LANGGRAPH_AGENT_PLAN.md](docs/agent/LANGGRAPH_AGENT_PLAN.md)** for the agent's tool-by-tool
design, kept in one place rather than scattered per-service notes.

## License

MIT
