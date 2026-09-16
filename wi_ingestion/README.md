# Ingestion Pipeline

Fetches Gmail/Calendar data and feeds it into the Graphiti temporal knowledge graph.

## Architecture

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                        INGESTION PIPELINE                                    │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  ┌──────────────┐   ┌──────────────┐   ┌──────────────────────────────┐    │
│  │   Connectors │──▶│  Processors  │──▶│         Persistence          │    │
│  │              │   │              │   │                              │    │
│  │ • Gmail      │   │ • Gmail      │   │ Postgres: source rows +      │    │
│  │ • Calendar   │   │ • Calendar   │   │ IngestionDocument (dedup'd   │    │
│  │ • Drive (TBD)│   │ • Drive (TBD)│   │ by content hash)             │    │
│  └──────┬───────┘   └──────────────┘   └──────────────┬───────────────┘    │
│         │                                              │                    │
│         ▼                                              ▼ (new/changed only) │
│  ┌─────────────────────────────────────┐   ┌──────────────────────────┐    │
│  │          Connector Manager          │   │  wi_data_access.graph    │    │
│  │  • Multi-connector orchestration   │   │  .GraphService           │    │
│  │  • Incremental/Full sync           │   │  .add_episode(user_id,   │    │
│  │  • Sync token management           │   │   content) -> Neo4j      │    │
│  └─────────────────────────────────────┘   └──────────────────────────┘    │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

Processors do **not** extract entities/relations themselves - they normalize
raw connector output into plain text (`content`/`title`/`metadata`). Graphiti
does the actual LLM-based extraction and embedding when `GraphService.add_episode`
hands it that text; pre-extracting with regex/keyword heuristics would just
redo Graphiti's job, with a worse, hand-invented taxonomy instead of the LLM's
own judgment.

## Components

### Connectors (`connectors/`)
- **Base Connector** (`base.py`): Abstract interface for all connectors
- **Gmail Connector** (`gmail.py`): Fetches emails with incremental sync via historyId
- **Calendar Connector** (`calendar.py`): Fetches events with syncToken
- **Drive Connector** (`drive.py`): Fetches file metadata (no processor wired up yet)

### Processors (`processors/`)
- **Gmail Processor** (`gmail.py`): Normalizes a raw message into
  `{content, title, metadata}` - headers + body, ready for the graph
- **Calendar Processor** (`calendar.py`): Same, for a raw Calendar event

### Persistence (`persistence.py`)
- Upserts source rows (`GmailThread`/`GmailMessage`, `CalendarEvent`) keyed
  by their Google IDs - re-fetching the same item updates in place
- Upserts `IngestionDocument` keyed by content hash - unchanged content is
  skipped, so re-syncing never re-triggers graph extraction for the same text
- Records which Graphiti episode a document became (`graphiti_episode_uuid`)
  for traceability, without mirroring graph data into Postgres
- Opens/closes `SyncJob` records - the durable, queryable record of one sync
  attempt (`/sync/status/{user_id}` reads these)

### Sync internals (`sync/`)
- **`state.py`**: load/save/fail the provider-native checkpoint (Gmail
  `historyId`, Calendar `syncToken`, Drive `pageToken`). Only `save` on a
  fully clean pass - see below for why.
- **`connections.py`**: turns a user's `GoogleConnection` rows into
  authenticated connectors - resolves a live access token via
  `GoogleOAuthManager` (connections only ever persist an encrypted refresh
  token), loads each connector's last checkpoint, registers it for sync.
- **`runner.py`** (`SyncRunner`): the actual work loop.
  `process_and_ingest` handles one raw item (normalize → persist source row
  → persist `IngestionDocument` → `GraphService.add_episode` if new/changed).
  `sync_connector` streams items from a connector through that, one at a
  time - not collect-then-process, so a crash never loses more than
  whatever hadn't been fetched yet - and **only advances the checkpoint if
  every item in the pass succeeded**. A partial failure leaves the
  checkpoint untouched and marks the sync-state row `FAILED`, so the next
  run safely retries the same window instead of silently skipping whatever
  didn't make it through.

### Pipeline (`pipeline.py`)
Thin facade over the above - `IngestionPipeline` is the public API
`main.py`'s endpoints call (`run_incremental_sync`, `run_full_sync`,
`process_single_item`, ...); the actual logic all lives in `sync/`.

## Data Flow

```
Google APIs → Connectors → raw dict → Processors → {content, title, metadata}
                                                            ↓
                                              Postgres: source row + IngestionDocument
                                                            ↓ (only if new/changed)
                                            GraphService.add_episode(user_id, content)
                                                            ↓
                                    Graphiti: LLM extraction + embedding -> Neo4j
                                    (both routed through llm-gateway, not a
                                     provider directly - see wi_data_access/graph)
```

## Google OAuth Scopes Required

```python
GMAIL_SCOPES = [
    'https://www.googleapis.com/auth/gmail.readonly',
    'https://www.googleapis.com/auth/gmail.metadata'
]

CALENDAR_SCOPES = [
    'https://www.googleapis.com/auth/calendar.readonly',
    'https://www.googleapis.com/auth/calendar.events.readonly'
]

DRIVE_SCOPES = [
    'https://www.googleapis.com/auth/drive.readonly'
]
```

## Configuration

Environment variables (in `.env`):
```bash
# Database
DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/wi

# Neo4j (Graphiti's graph store - see wi_data_access.graph.GraphService)
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=password

# LLM Gateway - GraphService routes Graphiti's extraction, embeddings, and
# reranking through this. It never talks to Anthropic/OpenAI directly.
LLM_GATEWAY_URL=http://localhost:8000/v1
LLM_GATEWAY_API_KEY=local-gateway-key
LLM_GATEWAY_MODEL=claude-opus-5
LLM_GATEWAY_EMBEDDING_MODEL=text-embedding-3-small
LLM_GATEWAY_EMBEDDING_DIM=1536

# Google OAuth (GoogleOAuthManager, shared with wi-web-service)
GOOGLE_CLIENT_ID=your_client_id
GOOGLE_CLIENT_SECRET=your_client_secret

# Token encryption (GoogleConnection.encrypted_refresh_token)
ENCRYPTION_KEY=your-32-byte-or-44-char-base64-fernet-key
```

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|--------------|
| `GET` | `/health` | Health check |
| `POST` | `/sync/incremental` | Run incremental sync for a user |
| `POST` | `/sync/full` | Run full sync for a user |
| `POST` | `/process/gmail` | Process a single Gmail message |
| `POST` | `/process/calendar` | Process a single Calendar event |
| `GET` | `/sync/status/{user_id}` | Get sync status (stub) |
| `GET` | `/stats/{user_id}` | Get ingestion statistics (stub) |

## Running

### Development
```bash
pip install -e ".[dev]"
alembic upgrade head
python -m wi_ingestion.main
```

### Docker
```bash
docker build -t ingestion-pipeline .
docker run -p 8004:8000 ingestion-pipeline
```

### With Docker Compose (full stack)
```bash
cd ../..
docker-compose --profile services up -d ingestion-pipeline
```

## Testing

```bash
pytest tests/
pytest --cov=wi_ingestion
```

## Architecture Decisions

1. **Connector Pattern**: Each data source implements a common interface for uniform handling
2. **Processor Separation**: Normalization (this service) is separate from graph
   extraction (Graphiti, via `GraphService`) - processors never invent an
   entity/relation taxonomy themselves
3. **Incremental Sync**: Uses provider-native sync tokens (historyId, syncToken, pageToken)
4. **No separate vector store**: Graphiti + Neo4j handle semantic/hybrid
   retrieval directly; there is no `document_chunks`-style embeddings table
   in Postgres
5. **LLM Gateway**: every LLM/embedding/reranking call this service triggers
   (via `GraphService`) goes through `llm-gateway`, never a provider directly
6. **Multi-tenant**: every graph call is scoped by `group_id` (`user-{user_id}`),
   enforced by `GraphService`, never left to a caller to remember

## Extending with New Connectors

`ConnectorRegistry` (`connectors/base.py`) is the single source of truth for
what connector types exist - `sync/connections.py`'s OAuth-scope matching,
`SyncRunner`'s processor/persist dispatch, and `pipeline.py`'s default
connector-type lists all read it instead of each hardcoding their own copy
of "gmail, calendar, drive". Adding a new connector touches exactly three
files, all of which you'd write anyway:

1. Create the connector in `connectors/` implementing `BaseConnector`, with
   `CONNECTOR_TYPE` and `REQUIRED_SCOPES` set (`REQUIRED_SCOPES` is what
   `sync/connections.py` matches a `GoogleConnection`'s granted scopes
   against - no separate scope list to maintain there).
2. Create a processor in `processors/` that normalizes raw items into
   `{content, title, metadata}` - do not add entity/relation extraction here.
3. Add a `persist_<type>` function to `persistence.py` returning
   `(source_row, is_new, reference_time)` - the one contract every persist
   function follows so `SyncRunner` can call any of them generically.
4. At the bottom of the new connector module, register all three together:
   `ConnectorRegistry.register("newtype", NewConnector, processor=NewProcessor(), persist_fn=persistence.persist_newtype)`
   (see `connectors/gmail.py`). Add a sync state model if the connector
   needs its own checkpoint shape.

Nothing in `sync/connections.py`, `sync/runner.py`, or `pipeline.py` needs
editing - they all discover the new type through the registry. (`drive.py`
today registers only the connector, with no processor/persist_fn yet - a
type registered without a processor is fetched but not ingested until one
is written.)
