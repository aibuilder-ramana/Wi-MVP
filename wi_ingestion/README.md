# Ingestion Pipeline

Reads your Gmail and Calendar and turns them into a knowledge graph - a
database of "who, what, when, and how things connect" that `wi_super_root`
can later search to answer your questions on WhatsApp.

## How it works, step by step

Here's exactly what happens when your Gmail/Calendar gets synced, using a
real example: **an email lands in your inbox from your bank saying "You
paid ₹500 to Amazon on Sept 15."**

1. **Fetch** (`connectors/gmail.py`) - asks the Gmail API for new/changed
   messages since the last sync. Google gives us a checkpoint (`historyId`
   for Gmail, `syncToken` for Calendar) after every sync, so a normal sync
   only asks "what's new since last time," not "give me everything again."

2. **Clean up the text** (`processors/gmail.py`) - the raw email is often
   messy HTML full of footers, unsubscribe links, and marketing boilerplate.
   This step strips all of that out, but is careful to **never remove or
   reword an actual fact** - amounts, dates, names, order numbers all stay
   exactly as written. Our email becomes something like: *"You paid ₹500 to
   Amazon on Sept 15 using your HDFC card ending 1234."*

3. **Save a copy in Postgres** (`persistence.py`) - the cleaned email gets
   stored as a row (`GmailMessage`) so we always know what was fetched, and
   as an `IngestionDocument` keyed by a hash of its content. This hash is
   important: if the same email gets fetched again (e.g. a re-sync), we
   recognize the content hasn't changed and **skip re-processing it** -
   otherwise every re-sync would burn LLM calls re-extracting the same
   information over and over.

4. **Hand it to Graphiti** (`GraphService.add_episode`, in
   `wi_data_access/graphiti/service.py`) - only for genuinely new or
   changed content. This is the one step that actually understands the
   *meaning* of the text, not just its words - the next section explains
   how.

5. **Graphiti extracts entities and facts using an LLM** - it reads "You
   paid ₹500 to Amazon on Sept 15 using your HDFC card" and turns it into:
   - A **Transaction** node: amount=₹500, transaction_type=payment
   - An **Organization** node: Amazon
   - A **fact/edge** connecting them: "PAID" (you → the transaction)
   - It also remembers *when* this happened and *which email it came from*,
     so a later question can be answered with "you paid Amazon ₹500 on
     Sept 15" and Wi can point back to the exact source email.

6. **It goes into Neo4j** - a graph database, not a normal table-based one.
   Instead of rows and columns, everything is a node (a person, a company, a
   transaction) connected to other nodes by labeled edges (PAID, ATTENDS,
   EMPLOYED_BY, ...). This shape is what makes "how does X relate to Y"
   questions fast later, at query time.

That's the whole pipeline for one item. `SyncRunner` (`sync/runner.py`) just
repeats steps 1-6 for every new/changed item, one at a time (not
"fetch everything, then process everything" - so a crash partway through
never loses more than whatever hadn't been fetched yet).

## The knowledge graph "ontology" - why raw text becomes 16 specific categories

Left alone, an LLM extracting facts from your inbox would invent whatever
category names feel natural in the moment - sometimes "Payment," sometimes
"Transaction," sometimes "Charge" for the exact same kind of fact. That
inconsistency makes the graph hard to search reliably later. So instead, we
give Graphiti a fixed list of categories to sort things into - defined in
`wi_data_access/graphiti/ontology.py` as 16 entity types and 19 relationship
("edge") types:

| Category | What it captures | Example |
|---|---|---|
| `Person` | Someone you email or meet with | "Priya" (role: colleague) |
| `Organization` | A company | "Amazon", "AQR Capital" |
| `Event` | A calendar meeting | "Team standup, 10am Tuesday" |
| `Commitment` | A promise, made by you or to you | "Send the report by Friday" |
| `Transaction` | Money moving - payments, bills, refunds | "Paid ₹500 to Amazon" |
| `Booking` | A reservation with a confirmation number | "Flight AI202, confirmation XJ4K9" |
| `Account` | A subscription/membership and its renewal | "Netflix, renews Oct 1" |
| `Shipment` | A package being tracked | "Package via FedEx, out for delivery" |
| `Document` | A file or attachment | "Invoice.pdf" |
| `Topic` | A subject several things are about | "Taxes", "Trip planning" |
| `Location` | A place | "14 Wall Street, New York" |
| `Preference` | Something you like/dislike/require | "Prefers window seats" |
| `Medication` | A prescription and its refill schedule | "10mg twice daily, refill Oct 1" |
| `HealthCondition` | An allergy/diagnosis mentioned | "Allergic to peanuts" |
| `Issue` | A tracked work item (Linear/GitHub) | "Bug #42, in progress" |
| `Project` | A grouping of issues (Linear project/GitHub repo) | "wi-platform repo" |

Every fact also gets a **relationship type**, not just a generic
"related to" - e.g. `EMPLOYED_BY` (Person → Organization), `PAID`
(Person → Transaction), `ATTENDS` (Person → Event). See `ontology.py` for
the full list and exactly which pairs of categories each relationship
connects (`EDGE_TYPE_MAP`).

**Why these 16, specifically, and not more or fewer?** Every one traces back
to a real source, not a guess: Zep/Graphiti's own defaults for personal
assistants, Google's own email-markup standard (the same one banks/airlines/
retailers use to tag transactional email), and a real Zep production case
study on health tracking. Nothing here that doesn't have real-world backing.
If something in your data genuinely doesn't fit any of these 16, it's *not*
lost - Graphiti still stores it as a plain, untyped fact, just without one
of these specific labels. See "Watching for gaps" below for how we find out
if a 17th category turns out to be needed.

## Communities - a "table of contents" for your graph

Once your graph has a few hundred facts in it, answering something broad
like *"what's going on with my finances lately?"* by scanning every
individual fact one by one gets slow and shallow. **Communities** solve
this: periodically, an algorithm groups tightly-connected nodes together
(e.g. every fact touching "Amazon," "your HDFC card," and "your recent
orders" might form one community) and writes a short AI-generated summary
of that whole cluster. A broad question can then be answered by that one
summary instead of stitching together 40 separate facts.

Two ways communities stay up to date:
- **Incrementally, for free** - every time `add_episode` runs, it passes
  `update_communities=True`, so a new fact gets folded into its nearest
  existing community automatically.
- **Fully rebuilt overnight** - incremental updates drift from the
  ideal grouping over time (this is Graphiti's own documented behavior, not
  a bug), so a separate scheduled job, `wi-ingestion-communities-cron`,
  runs `python -m wi_ingestion.scheduler --rebuild-communities` every night
  at 3am UTC to recompute communities from scratch across every user.

## Watching for gaps - the ontology-gaps dashboard

Not every fact will match one of the 16 categories above, especially early
on. Rather than guessing what's missing, there's a live view into exactly
what's falling through: `GET /graph/ontology-gaps` returns a count and
real examples of facts that didn't match anything, surfaced on the internal
dashboard (`wi_web_service`'s `/internal/dashboard`, "Ontology gaps" panel).
From there you can:
- **Read the actual examples** to see if a pattern is worth its own category
  (e.g. if a lot of "job application" facts pile up, that's a signal).
- **Ask for an AI-generated suggestion** (`POST /graph/ontology-gaps/suggest`)
  that skims the pile and proposes candidate category names.
- **Reclassify** existing items into a real category once you decide one is
  needed (`POST /graph/reclassify`) - note this relabels old items but
  doesn't retroactively fill in that category's specific fields (e.g. a
  `Transaction`'s amount) for them, since those are only populated during
  the original extraction. New matching items going forward get full
  structured data automatically once the category exists.

This is deliberately not automatic - the system never invents and starts
using a new category on its own. It only ever surfaces evidence for a human
to decide on.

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
│  │          Connector Manager          │   │  wi_data_access.graphiti │    │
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
hands it that text (using the ontology above to guide it); pre-extracting
with regex/keyword heuristics would just redo Graphiti's job, with a worse,
hand-invented taxonomy instead of the LLM's own judgment.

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

### Ontology (`wi_data_access/graphiti/ontology.py`)
The 16 entity types / 19 edge types described above, as Pydantic models -
this is what gets passed into every `add_episode` call so extraction is
consistent instead of ad-libbed per email.

## Google OAuth Scopes Required

```python
GMAIL_SCOPES = [
    'https://www.googleapis.com/auth/gmail.readonly',
]

CALENDAR_SCOPES = [
    'https://www.googleapis.com/auth/calendar.calendarlist.readonly',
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

# Neo4j (Graphiti's graph store - see wi_data_access.graphiti.GraphService)
NEO4J_URI=bolt://localhost:7687
NEO4J_USER=neo4j
NEO4J_PASSWORD=password

# LLM - GraphService routes Graphiti's extraction, embeddings, and reranking
# through llm_gateway's client library (imported directly, not a network
# hop). Set ANTHROPIC_API_KEY for Claude, or OPENAI_API_KEY (+ OPENAI_BASE_URL
# for a self-hosted/OpenAI-compatible endpoint) - see llm_gateway/clients/llm_client.py.
ANTHROPIC_API_KEY=your_key
LLM_GATEWAY_MODEL=claude-opus-5
OPENAI_EMBEDDING_MODEL=text-embedding-3-small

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
| `POST` | `/sync/full` | Run full resync for a user |
| `GET` | `/sync/status/{user_id}` | Latest sync job per connector |
| `GET` | `/connectors` | List available connector types + required scopes |
| `GET` | `/graph/ontology-gaps` | Count + samples of facts that didn't match any known category |
| `POST` | `/graph/reclassify` | Relabel existing untyped facts into a known category |
| `POST` | `/graph/ontology-gaps/suggest` | AI-generated suggestion for a new category, based on current gaps |

## Scheduled jobs (Railway Cron)

Two separate cron-triggered services run `wi_ingestion` code on a schedule,
alongside the always-on `wi-ingestion` API service:

- **`wi-ingestion-cron`** - `python -m wi_ingestion.scheduler`, every 3 hours.
  Runs an incremental sync for every active Google connection.
- **`wi-ingestion-communities-cron`** - `python -m wi_ingestion.scheduler
  --rebuild-communities`, nightly at 3am UTC. Full community rebuild (see
  "Communities" above).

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
5. **Fixed ontology, evidence-based growth**: entity/edge types are a small,
   deliberately curated set (see above) - grown only from real gaps observed
   in production, never speculatively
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
