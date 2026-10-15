# Wi-MVP

Wi — a personal AI assistant ("We" + "AI" → "Wi"). This repo holds the server-side backend:
Gmail/Calendar ingestion into a Graphiti temporal knowledge graph (Neo4j), a WhatsApp query
endpoint over it, and a phone+OTP web login with account settings/workspace management.

The Android app, its on-device AI layer, and the minimal backend it talks to moved to a separate
repo — see [Wi-MVP-App](https://github.com/aibuilder-ramana/Wi-MVP-App) (full commit history for
that side of the project is preserved there).

## Layout

```
docs/ARCHITECTURE.md   Design rationale, start here
wi_data_access/        Postgres models, Neo4j/Graphiti (GraphService), S3
wi_ingestion/           Google Workspace connectors → knowledge graph
wi_super_root/          WhatsApp query endpoint over the knowledge graph
wi_web_service/         phone+OTP web login, Google OAuth, settings/workspace API
llm_gateway/            chat completions + embeddings + reranking, for the above
expertise_demo_data/    Demo/golden-dataset generation and verification scripts
```

## Running it

`wi_web_service`'s endpoints are `/login`, `/settings`, `/workspace`. Every LLM/embedding call
across the five services is routed through `llm_gateway` rather than any service holding a
provider key directly.

```bash
cp .env.example .env        # fill in real values
make infra                  # Postgres, Neo4j, Redis, MinIO
make migrate                # Alembic, against wi_data_access's models
make services                # all five services
```

See **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** for the full design rationale, the query/ingestion
pipeline's step-by-step structure, and known gaps — kept in one place rather than scattered
per-service notes.

## License

MIT
