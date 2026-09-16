# Wi MVP - Personal AI Assistant Platform

A personal AI assistant platform built around a Graphiti temporal knowledge
graph (Neo4j) and Google Workspace integration. There is no separate vector
database: Graphiti's own hybrid (semantic + keyword + graph) retrieval is the
search layer, per the project's data-platform RFC.

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                              Wi MVP Platform                                    │
├─────────────────────────────────────────────────────────────────────────────────┤
│                                                                                 │
│  ┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐             │
│  │  wi-web-service │    │  wi-super-root  │    │  llm-gateway    │             │
│  │   (Port 8003)   │    │   (Port 8002)   │    │   (Port 8000)   │             │
│  │                 │    │                 │    │                 │             │
│  │ • Google OAuth  │    │ • LangGraph     │    │ • Chat          │             │
│  │ • User Auth     │    │ • Agent Tools   │    │   completions   │             │
│  │ • Ingestion     │    │ • Query Engine  │    │ • Embeddings    │             │
│  │   Triggers      │    │ • Model Router  │    │ • Reranking     │             │
│  └────────┬────────┘    └────────┬────────┘    └────────┬────────┘             │
│           │                      │                      │                       │
│           └──────────────────────┼──────────────────────┘                       │
│                                  ▼                                               │
│                    ┌─────────────────────────┐                                  │
│                    │     wi_ingestion        │                                  │
│                    │      (Port 8004)        │                                  │
│                    │                         │                                  │
│                    │ • Google Connectors     │                                  │
│                    │ • Content Normalization │                                  │
│                    │ • Graph Ingestion       │                                  │
│                    │   (via wi-data-access)  │                                  │
│                    └───────────┬─────────────┘                                  │
│                               ▼                                                │
│                    ┌─────────────────────────┐                                  │
│                    │     wi-data-access      │                                  │
│                    │      (Port 8001)        │                                  │
│                    │                         │                                  │
│                    │ • PostgreSQL (Source)   │                                  │
│                    │ • Neo4j + Graphiti      │                                  │
│                    │   (GraphService)        │                                  │
│                    │ • MinIO / S3 (Files)    │                                  │
│                    └─────────────────────────┘                                  │
│                                                                                 │
└─────────────────────────────────────────────────────────────────────────────────┘
```

Every LLM call in the platform - chat, embeddings, and Graphiti's reranking -
is routed through `llm-gateway`. No other service holds an OpenAI/Anthropic
key directly; `llm-gateway` alone decides which real provider backs it
(currently Anthropic for chat, OpenAI for embeddings, both swappable - see
`llm_gateway/clients/llm_client.py`'s `get_default_client()`).

## Services

| Service | Port | Description |
|---------|------|-------------|
| **llm-gateway** | 8000 | Chat completions + embeddings + reranking, for every other service |
| **wi-data-access** | 8001 | Postgres models, Neo4j/Graphiti (`GraphService`), S3 |
| **wi-super-root** | 8002 | LangGraph agent with tools for querying all data sources |
| **wi-web-service** | 8003 | Google OAuth, user auth, ingestion triggers, webhooks |
| **wi_ingestion** | 8004 | Google Workspace connectors, feeds the knowledge graph |

## Infrastructure

| Component | Purpose |
|-----------|---------|
| PostgreSQL | Source of truth for normalized Google Workspace data |
| Neo4j | Graphiti temporal knowledge graph + hybrid retrieval (no separate vector DB) |
| Redis | Sessions, caching, prompt cache |
| MinIO | S3-compatible file storage |

## Quick Start

### Prerequisites
- Docker & Docker Compose
- Python 3.11+
- Google Cloud Project with OAuth credentials
- An API key for whichever provider `llm-gateway` is configured to use (see its `.env`)

### 1. Clone and Configure
```bash
cd ~/Desktop/Wi-MVP
cp .env.example .env
# Edit .env with your credentials
```

### 2. Start Infrastructure
```bash
make infra
```

### 3. Run Migrations
```bash
make migrate
```

### 4. Start All Services
```bash
make services
```

### 5. Test
```bash
# Check health
curl http://localhost:8000/health  # llm-gateway
curl http://localhost:8001/health  # wi-data-access
curl http://localhost:8002/health  # wi-super-root
curl http://localhost:8003/health  # wi-web-service
curl http://localhost:8004/health  # ingestion-pipeline
```

## Development

### Hot Reload Development
```bash
make dev
```

### Run Specific Service
```bash
make run-ingestion-pipeline
make run-wi-data-access
make run-wi-web-service
```

### View Logs
```bash
make logs
make logs-ingestion-pipeline
```

### Database Access
```bash
make psql          # PostgreSQL shell
make cypher        # Neo4j shell
make redis-cli     # Redis CLI
```

### Database Management
```bash
make migrate          # Run migrations
make migration msg="Add new table"  # Create migration
make reset-db         # Reset database (destructive)
```

## Project Structure

```
Wi-MVP/
├── wi_data_access/            # Models, PostgreSQL, Neo4j/Graphiti (GraphService), S3
├── wi_super_root/             # LangGraph agentic query layer
├── wi_web_service/            # Web API, OAuth, triggers
├── llm_gateway/               # Chat completions + embeddings + reranking
├── wi_ingestion/              # Google Workspace → knowledge graph
├── docker-compose.yml         # Full stack orchestration
├── Makefile                   # Development commands
└── .env.example               # Environment template
```

## Data Flow

```
User → wi-web-service (OAuth)
    → Google Connectors (Gmail/Calendar; Drive fetches metadata, not yet ingested)
    → wi_ingestion
        → Content normalization (no entity extraction here)
        → Postgres: source row + IngestionDocument (dedup'd by content hash)
        → GraphService.add_episode (wi-data-access) - only for new/changed content
    → wi-data-access (PostgreSQL + Neo4j/Graphiti)
        → Graphiti: LLM extraction + embedding + storage, all via llm-gateway
    → wi-super-root (LangGraph Agent)
        → Query Tools: GraphService.search, PostgreSQL, Source
        → Write Tools: Create, Update, Send
    → User Response (WhatsApp/Web)
```

## Key Features

### Temporal Knowledge Graph (Graphiti)
- Bi-temporal validity (valid_at / invalid_at)
- Automatic fact invalidation on updates
- Provenance tracking to source episodes
- Hybrid search: semantic + keyword + graph traversal - no separate vector DB
- Per-user tenant isolation via `group_id` (`user-{user_id}`), enforced by
  `GraphService`, never left to a caller to remember

### Google Workspace Integration
- Gmail: Incremental sync via historyId
- Calendar: Incremental sync via syncToken
- Drive: connector exists, ingestion not wired up yet
- Incremental authorization for additional scopes

### LLM Gateway
- Every LLM/embedding/reranking call in the platform goes through this one
  service - no other service holds a provider key directly
- Pluggable backend (`get_default_client()`): Anthropic, OpenAI, a hosted
  relay, or an offline deterministic fallback, selected by whichever
  credential is configured
- OpenAI-compatible request/response shapes so libraries like Graphiti's
  `OpenAIGenericClient`/`OpenAIEmbedder` can point at it directly

### Multi-Tenant Architecture
- User-scoped data isolation
- Per-user Graphiti namespace
- Encrypted OAuth tokens
- Per-tenant rate limiting

## Production Considerations

1. **Secrets Management**: Use Vault/Sealed Secrets instead of .env
2. **Monitoring**: Add Prometheus/Grafana for metrics
3. **Logging**: Structured JSON logs with correlation IDs
4. **Backup**: Automated PostgreSQL/Neo4j backups
5. **Scaling**: Horizontal pod autoscaling for stateless services
6. **Security**: mTLS between services, encrypted tokens at rest

## License

MIT