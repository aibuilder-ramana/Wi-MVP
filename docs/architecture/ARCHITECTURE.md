# Wi-MVP Architecture

Design rationale for the pipeline, kept in one place instead of scattered
per-folder notes. Organized by package.

---

# wi_super_root

> **Historical (superseded October 2026).** This section describes the
> first design: Twilio for WhatsApp and a fixed query pipeline. Today
> wi_super_root is a LangGraph agent with tools, on Meta's WhatsApp Cloud
> API (`wi_super_root/agent/`, see `docs/agent/LANGGRAPH_AGENT_PLAN.md`), with
> conversation memory kept 30 days (`agent/retention.py`). Twilio is no
> longer used anywhere. Kept for the design reasoning only.

The WhatsApp query endpoint. Deliberately not the LangGraph agent yet, per
explicit direction: this is just "receive a WhatsApp message, authenticate
who sent it, fetch from the knowledge graph, reply" — no reasoning step, no
on-demand sync trigger. Both of those are designed (see memory:
sync_cadence_design) for when the actual agent gets built here later.

## `main.py`

Twilio webhook mechanics (signature verification, TwiML reply construction,
parsing the inbound form) are adapted from the prior WhatsApp bot prototype
at `~/Desktop/rag-kg/whatsapp_bot/app/services/twilio.py` — the query/
answer logic there was a separate mock KG+RAG demo unrelated to our real
`GraphService`, so only the Twilio plumbing carried over.

### `_request_url`

The exact URL Twilio signed — respects a reverse proxy's forwarded scheme/
host (Railway, ngrok) rather than what FastAPI sees internally, since a
mismatch there is the most common cause of a "valid" webhook failing
signature verification.

### `whatsapp_webhook`

Twilio calls this on every inbound WhatsApp message. Replies inline via
TwiML in this same response — no outbound Twilio API call, no background
task, since a graph search plus a few sequential LLM calls needs to answer
synchronously within Twilio's webhook timeout. This process is configured
to use Anthropic's Haiku model (`claude-haiku-4-5-20251001`) for exactly
that reason - see "LLM/embeddings backend" below for why the earlier
control-plane path couldn't reliably meet this budget.

## `config/__init__.py`

`wi_super_root`'s own local settings — Postgres/Neo4j config comes from
`wi_common`, this covers what's specific to this service.

- **`TwilioConfig.auth_token`** is used only to verify that an incoming
  webhook request genuinely came from Twilio (HMAC signature check) — this
  service never calls Twilio's REST API outbound, it replies inline via
  TwiML in the same webhook response, so no `account_sid`/client is needed.
  `validate_signatures` skips verification when unset — convenient for
  local dev against a plain `curl`, but leave `auth_token` set in any real
  deployment or every request is accepted as genuine.
- **`QueryConfig`** holds every tunable in the `answer_query` path — token
  limits, retry counts, search breadth, sampling temperature — as env vars
  instead of module-level constants, so any of them can be adjusted
  per-deployment without a code change/redeploy:
  - `max_facts_in_reply` (default 20): how many results to pull per type
    (edges/nodes/episodes/communities) from the ranked cross-encoder
    search. Verified against real data: at 5, a real fact known to exist
    still didn't rank into the top candidates for a broadly-phrased
    question; at 20, it did, for ~6s of added search latency — an
    acceptable trade for a WhatsApp reply given this replaced a search
    that was silently missing real facts.
  - `llm_temperature` (default 0.0): sampling temperature for every LLM
    call in this path (classify, extract-topic, extract-date-range,
    synthesize) — 0.0 for consistency on what should be factual/repeatable
    judgments, not creative ones. Five identical synthesize calls (same
    prompt, same context) were observed returning a correct answer three
    times and a false "not found" twice at the provider default — this is
    what fixed most of that.
  - `synthesize_max_attempts` (default 2): total attempts (not retries —
    includes the first) at the synthesize call before giving up on a
    NOT_FOUND verdict. 2 catches most of the sampling-noise NOT_FOUNDs
    observed above without masking a genuine one (which would need to
    reproduce twice in a row to still show).
  - `classify_max_tokens`, `extract_topic_max_tokens`,
    `extract_date_range_max_tokens`, `synthesize_max_tokens`,
    `general_knowledge_max_tokens`: per-call token caps.
- **`AppConfig.web_service_url`** is shown to a WhatsApp sender whose
  number isn't linked to any account yet, so they know where to go
  register instead of just being told no.

## `prompts.py`

Every prompt sent to the LLM in the query path, kept out of the pipeline
steps so the prompt text can be found, read, and tuned in one place
separate from the control-flow logic that calls it. Genericized
deliberately — no wording lifted from any one real test case, since a
prompt tuned to match specific sample phrasing stops generalizing the
moment real traffic phrases things differently.

`build_synthesize_prompt()` and `build_extract_date_range_prompt()` are
built fresh per call (not module-level constants) so "today" is always
current — without it the model has no way to judge whether a dated fact
(a meeting, a bill due date) is upcoming or past, and was observed failing
an otherwise-answerable "what meetings do I have coming up" query by
defaulting to NOT_FOUND out of date confusion.

## `query/` — the query pipeline

Runs as an ordered list of steps (`query/steps/__init__.py`'s `PIPELINE`),
each a class implementing `wi_common.pipeline.Step` and reading/
writing a shared `QueryContext` (`query/context.py`). One file per step,
under `query/steps/`. To change, add, remove, or reorder a step: edit that
one step's file, or edit the `PIPELINE` list — nothing else needs to
change. The low-level one-call helpers each step calls into (`classify_message`,
`extract_topic_keywords`, `extract_date_range`, `merge_search_results`,
`answer_from_general_knowledge`, `synthesize_grounded_answer`) live in
`query/helpers.py`.

Step order: `ClassifyIntent` → `ExtractKeywordsAndDates` →
`RetrieveByKeyword` → `RetrieveFallbackRankedSearch` →
`BuildContextSections` → `SynthesizeAnswer` → `GeneralKnowledgeFallback` →
`NotFoundFallback`. The pipeline stops at the first step that sets
`ctx.answer` — `NotFoundFallback` always sets it unconditionally, so it
must stay last (guarantees the pipeline never returns `None`).

### `ClassifyIntent`

Returns `WRITE_ACTION` / `PERSONAL_QUESTION` / `GENERAL_QUESTION` /
`UNCLEAR`, or `PERSONAL_QUESTION` on any classification failure — if the
LLM call itself breaks, falling through to a normal graph search (which
safely returns `NOT_FOUND_MESSAGE` on no results) is a much better failure
mode than blocking every query or, worse, silently answering from
ungrounded general knowledge. `WRITE_ACTION`/`UNCLEAR` set `ctx.answer`
immediately, stopping the pipeline before any graph work.

### `ExtractKeywordsAndDates`

Only runs for `PERSONAL_QUESTION`. `extract_topic_keywords` returns every
specific thing (merchant, person, company, etc.) the question names, or an
empty list if it's a broad/general question with no named subject — a
question can name more than one thing ("X and Y spends this month"), each
becomes its own keyword, searched separately and merged. `extract_date_range`
returns `(start, end)` as UTC datetimes (end exclusive, one day past the
stated end date), or `None` if the question names no range — a real,
database-level filter passed through to `search_by_keyword`'s
`since`/`until`, not just an annotation for the LLM to reason about after
the fact. Both fail open (empty list / `None`) rather than raising.

### `RetrieveByKeyword` / `RetrieveFallbackRankedSearch`

For a question naming one or more specific things, `search_by_keyword` has
no top-N cutoff to lose a real fact against, unlike the ranked `search()`,
whose underlying methods each only pull a fixed-size raw candidate pool
before reranking — a real fact can lose out to unrelated noise simply
because the graph has grown large. Each named thing gets its own search,
run concurrently and merged (`merge_search_results`) — a question naming
two merchants would otherwise only ever search for whichever one keyword
extraction picked. `RetrieveFallbackRankedSearch` runs whenever keyword
retrieval found no keywords at all, or found keywords but zero facts/nodes
came back (episodes alone don't count for this check — see
`GraphService._filter_by_relevance` below for why episodes and
facts/entities are filtered differently) — it replaces `ctx.results`
entirely, not merges into it, so any episodes keyword search already found
are discarded when this fires.

**Known limitation, confirmed live**: this fallback path (Graphiti's own
`COMBINED_HYBRID_SEARCH_CROSS_ENCODER` recipe) has never received the
precision work built for `search_by_keyword` — no date filtering, a flat
`num_results` count cap instead of a score threshold, and it depends on
Neo4j vector similarity against node/edge embeddings. If the embeddings
model in use changes (see "LLM/embeddings backend" below), those stored
embeddings and the query embedding can end up at different dimensions,
which fails outright (`Neo4j vector.similarity.cosine(): vectors do not
have the same number of dimensions`) rather than degrading gracefully.

**Known limitation, confirmed live**: a common keyword (e.g. a bank's
name, when it also appears as a stock ticker in unrelated financial
newsletters) can genuinely over-match at the retrieval layer before
relevance filtering — this was observed pulling in 47 facts / 153 entities
from 19 episodes for one real query, most of them irrelevant noise before
the cosine-similarity relevance filter (see `GraphService._filter_by_relevance`)
was added to `search_by_keyword` to address exactly this.

### `BuildContextSections`

Builds the three context lists handed to synthesis:
- **Facts** (edges) — annotated with `(source: ...)` (the episode name(s)
  a fact came from — a fact edge is often terser than its source, e.g.
  "paid X to some merchant" with the app/service it went through living
  only in the episode title) and `(date: ...)` (Graphiti's own `valid_at`
  temporal-validity timestamp — real extracted data, not something
  inferred from prose; this is what fixed a real bug where a fact reading
  "has an upcoming interview" carried no date in its own text, so judging
  "is this in the upcoming week" from text alone was asking the model to
  guess).
- **Entities** — an entity's summary accumulates across every episode that
  mentions it, so it can carry aggregate context no single fact edge
  captures alone (Zep's own paper describes retrieved context as
  facts+entities together, not facts alone). Annotated with source episode
  names the same way, via `get_entity_episode_names` (an `EntityNode` has
  no episode field of its own, unlike an edge — see `wi_consumers/wi_rag/graph`
  section below).
- **Messages** — the full, un-trimmed episode content, not just what got
  extracted from it. Facts/entities are Graphiti's own lossy extraction
  over an episode's content (a structured "who/what/when" relationship,
  not the message itself) — a question asking what a message actually
  said has nothing to answer from otherwise.

### `SynthesizeAnswer`

One LLM call that both filters (Graphiti's search has no relevance cutoff
of its own) and synthesizes a real answer, including summing amounts when
the question asks for a total — rather than just dumping whichever raw
facts survive a filter. Returns `None` if nothing relevant was found
(pipeline continues to `GeneralKnowledgeFallback`/`NotFoundFallback`).
Falls back to joining all three context lists on any LLM error — showing
possibly-loose context is a much smaller problem than an LLM hiccup
silently hiding a real answer.

Grounding (never stating a number the context doesn't support) is handled
entirely by `build_synthesize_prompt`'s own instructions plus the quality
of what's retrieved — **not** by inspecting the model's output after the
fact. An earlier version of this code added a regex-based mechanical check
on the model's output (extracting currency amounts and verifying each
against the source text) after a real hallucination was caught in
production. That check was deliberately removed at the user's direction —
retrieval quality and prompt design are the intended fix for grounding,
not a mechanical pattern-matching check bolted onto the output.

Two real bugs fixed here, both confirmed via live repeated testing:
- **Sampling flakiness**: five identical synthesize calls (same prompt,
  same context) returned a correct, fully-grounded answer three times and
  a false NOT_FOUND twice, at the provider's default temperature. Fixed
  with `temperature=0.0` plus a retry loop (`synthesize_max_attempts`).
- **Over-literal interpretation of vague/generic requests**: a bare topic
  name, or a word implying a complete record (e.g. "statement" vs.
  "spends"), was reproducibly returning NOT_FOUND even with real, relevant
  facts present in context — the model was requiring an exact wording
  match or a complete/exhaustive answer before it would answer at all.
  Fixed via prompt additions: read a terse/generic request as asking for
  whatever real information exists on the topic, treat a partial-but-real
  answer as better than a refusal, and explicitly deduplicate the same
  real-world fact appearing across Facts/Entities/Messages before counting
  or summing it.

### `GeneralKnowledgeFallback` / `NotFoundFallback`

`GENERAL_QUESTION` falls back to a plain, ungrounded LLM answer (the
model's trained-in knowledge, not a live search — Wi has no browsing tool
today) since it was never a personal-data lookup to begin with.
`PERSONAL_QUESTION` gets the grounded-only `NOT_FOUND_MESSAGE` instead —
never fabricate personal facts.

## LLM/embeddings backend — retired the control-plane experiment

**Current setup:** `llm_gateway.clients.get_default_client()` (used by
every LLM call in both `wi_super_root` and `wi_connectors`) now picks a
backend by priority: Anthropic, then any OpenAI-compatible endpoint, then
an offline demo placeholder - no relay to a paired desktop anymore.
`wi_super_root` (the synchronous WhatsApp query path) is configured with
`ANTHROPIC_API_KEY` and `LLM_GATEWAY_MODEL=claude-haiku-4-5-20251001` -
fast and predictable, which the webhook timeout budget above needs.
`wi_connectors` (no hard latency budget - it's a background cron sweep) is
configured with `OPENAI_API_KEY`/`OPENAI_BASE_URL` pointed at a GPU rented
on-demand (vast.ai), rather than a hosted API, for cost. A caller can also
override api_key/model/base_url per-request instead of using either
process's env default (`ChatCompletionRequest` in `llm_gateway/main.py`,
ported from the old on-device app's BYOK feature - see
`applications/wi_agent/wi_agent/llm_client.py`).

**What follows is a postmortem, kept for the record.** The Wi-Bridge relay
and the Wi Control Plane (a relay to one paired desktop running a local
model via Ollama, `qwen3:32b` at time of writing) used to sit ahead of
Anthropic/OpenAI in that priority list. Both were removed entirely
(`BridgeLLMClient`/`ControlPlaneLLMClient`/`ControlPlaneWithFallbackLLMClient`
no longer exist in `llm_gateway/clients/llm_client.py`) once it was
non-viable in practice - kept below because it's real, measured evidence
for why. Two real, confirmed correctness issues surfaced when routing
production traffic through the control-plane/qwen path instead of OpenAI:

- **Schema-echo**: `GatewaySDKLLMClient._generate_response`
  (`wi_consumers/wi_rag/graph/llm_adapter.py`) asks for structured JSON by
  showing the model a JSON Schema. qwen3:32b reproducibly echoed the
  schema definition itself back as its "answer" instead of data shaped by
  it. Fixed by showing a concrete filled-in example instead of a bare
  schema, plus detecting the failure pattern (`$defs`/`properties`/
  `"type": "object"` at the top level) and issuing one corrective retry
  before giving up.
- **Silent fallback corruption**: `ControlPlaneWithFallbackLLMClient`
  (`llm_gateway/clients/llm_client.py`) originally fell back to
  `OfflineTemplateLLMClient` (a demo placeholder that returns canned
  English text, meant only for "no backend configured at all") whenever
  the control plane failed and no real hosted key was configured. That
  canned text got written into the graph as if it were real email
  content — confirmed directly: a real newsletter email's body was found
  replaced verbatim with the placeholder text. Fixed by making the
  fallback raise instead of ever returning that placeholder for a real
  pipeline call — every caller already has a safe handler for a raised
  failure (keep original text, log and retry), none had one for "this
  looks fine but is fabricated."

**Embeddings are a separate axis** (`llm_gateway/clients/embeddings.py`) —
real semantic embeddings require `OPENAI_API_KEY`; without it, embeddings
silently degrade to a non-semantic feature-hash. This breaks the
calibrated cosine-similarity relevance filtering in
`GraphService._filter_by_relevance` (tuned against real OpenAI embedding
score distributions) and causes the vector-dimension crash noted above in
`RetrieveFallbackRankedSearch`, since existing graph data was embedded at
1536 dimensions and a feature-hash is 384. Recommendation, not yet fully
acted on: keep `OPENAI_API_KEY` configured for embeddings regardless of
which chat-completion backend is active elsewhere.

**Latency, confirmed live**: one query (`ClassifyIntent` → `ExtractKeywordsAndDates`
→ `SynthesizeAnswer`, ~3-4 sequential LLM calls) took 48.8s over the
control-plane/qwen path uncontended, vs. a few seconds under OpenAI.
Ingestion is worse — Graphiti's own extraction fires ~5-10 LLM calls per
episode, observed at 51.6s-599.3s per email under the same setup, and a
concurrency semaphore (`WI_CONTROL_PLANE_MAX_CONCURRENT`, default 2, since
removed along with the client that read it) capped how many of those ran
at once against the one paired desktop, since it had nowhere near a hosted
API's concurrency headroom. Real correctness
regressions were also observed on simple, non-JSON extraction calls under
qwen (date-range extraction silently returning no range for "last 1
week", a write-action request misclassified as a personal question, empty
keyword extraction for a query that previously worked) — not yet
root-caused or fixed, unlike the two structural bugs above.

---

# wi_consumers/wi_rag/graph

Temporal knowledge graph access, via real Graphiti + Neo4j.

Every other service should depend on `GraphService` rather than importing
`graphiti_core` directly — this is the RFC's GraphService boundary (personal
data platform RFC, section 20), kept here since `wi_common` already owns
the other storage backends (Postgres, encryption).

## `service.py` — `GraphService`

Wraps `graphiti_core.Graphiti`, adding the one thing it doesn't do itself:
mandatory per-user tenant scoping via `group_id` (personal data platform RFC,
section 8) — every call takes a `user_id` and threads `"user-{user_id}"`
through as the `group_id`, so callers can't forget it and the LLM never sees
or chooses it.

Callers hand it raw, normalized text (e.g. an ingestion document's cleaned
content) and nothing else — Graphiti does its own LLM-based entity/
relationship extraction and its own embedding internally. Pre-extracting
entities before calling `add_episode` would just be redoing Graphiti's job
incorrectly — and today, no custom `entity_types` schema is passed either,
so extraction is entirely freeform (see "Known gap: no entity schema"
below for what that costs).

Graphiti's extraction (LLM) and embedding calls are routed through
`llm_gateway`'s own backend-selection logic (`get_default_client()`) rather
than a provider directly — no OpenAI/Anthropic key is read in this module.
That routing is an in-process call into `llm_gateway`'s Python package (see
`llm_adapter.py`/`embedder_adapter.py`), not an HTTP call to a separately-
running gateway service — one less service to deploy, at the cost of this
process now needing the same provider env vars `llm_gateway` itself needs.

### `group_id_for_user`

`graphiti-core`'s own `validate_group_id` only allows alphanumeric/dash/
underscore — the RFC's literal `"user:" + userId` example fails that
validation, so this uses `"user-"` instead. Same tenant-scoping intent,
different separator.

### `__init__`

Graphiti's own `uri=`/`user=`/`password=` kwargs always build a
`Neo4jDriver` hardcoded to `database="neo4j"` — passing a driver we built
ourselves is the only way to point it at a non-default database name (e.g.
Neo4j Aura instances, which use their instance id as the database name
instead of `"neo4j"`).

### `initialize`

Creates Graphiti's indices/constraints. Call once at startup — idempotent.

### `add_episode`

Ingests one normalized document as an episode. Direct pass-through to
`self._graphiti.add_episode(...)` — see "How the graph actually gets
built" below for what happens inside that call.

### `search`

Full hybrid search, scoped to one user — BM25 + cosine similarity +
breadth-first graph traversal, cross-encoder reranked, across edges
(facts), entity nodes (with their accumulated summaries), episodes, and
communities.

This is `graphiti-core`'s own recommended combined recipe
(`COMBINED_HYBRID_SEARCH_CROSS_ENCODER` via the advanced `search_()`
method) — **NOT** the same as calling `self._graphiti.search()` (the
"basic" method), which silently uses a much narrower recipe: BM25 + cosine
over edges ONLY, RRF reranking (not the cross-encoder we built and pass
in), and never touches nodes/episodes/communities at all. Don't
"simplify" this method to call the basic `search()` — that reintroduces a
real recall bug that was fixed this way on purpose. This is also the path
called `RetrieveFallbackRankedSearch` in `wi_super_root/query` — see that
section above for its current known limitations (no date filtering, a
flat count cap, and a live vector-dimension bug under non-OpenAI
embeddings).

### `search_by_keyword`

Merchant/topic-scoped retrieval. Matches episodes by keyword (and
optionally a `since`/`until` date-range Cypher filter), then everything
connected to those episodes, then filters by relevance (see
`_filter_by_relevance` below) before returning.

`search()`'s hybrid ranking is still the right default for open-ended
questions, but each of its underlying methods only pulls a fixed-size raw
candidate pool before reranking — a real fact can lose out on a slot to
unrelated content simply because the graph has grown noisy. When the
question already names one specific thing, matching episodes by that name
directly has no such cutoff to lose against.

Implementation notes:
- The episode-title `LIMIT` (`GRAPHITI_KEYWORD_SEARCH_EPISODE_LIMIT`) is a
  recall-net ceiling against a keyword broad enough to match a large
  fraction of a user's episodes (e.g. "bank") ballooning the raw candidate
  pool — not a relevance decision (see `_filter_by_relevance`, which is
  the actual precision mechanism).
- `ep.content` is checked too, not just `name`/`source_description` — a
  person's name in particular often only appears in a `"From:"` header
  captured in content, never restated in the subject line.
- The edge query, node query, and episode fetch run concurrently
  (`asyncio.gather`), not one after the other, since every second matters
  against Twilio's webhook timeout.
- The matched episodes themselves (with their raw content) are returned
  alongside facts/entities, not just what got extracted from them — see
  `BuildContextSections`'s "Messages" note above for why.

### `_filter_by_relevance`

Cosine-similarity relevance filter, run after `search_by_keyword`'s broad
recall match, since that recall step alone let unrelated content through
(confirmed live: one broad keyword pulled in 47 facts / 153 entities from
19 episodes, most of them noise from an unrelated context that happened to
share vocabulary). Embeds the question plus every candidate fact/entity/
episode text in **one batched call**, then computes cosine similarity
locally (no further API calls).

Facts and entities use a **threshold** (`GRAPHITI_KEYWORD_SEARCH_MIN_COSINE_SIMILARITY`,
0.40 by default) — score-based, no count cap, per explicit direction: a
count cap can't distinguish "the 5 best of 5 great matches" from "the 5
best of 5 bad ones," a threshold can. Calibrated against real data: real
relevant content scored 0.44-0.65 against a real question, unrelated
content sharing surface vocabulary (a stock-ticker mention of a bank name
in an unrelated newsletter) scored 0.23-0.34 — the threshold sits in that
gap.

Episodes (raw message content) use a **different rule**: rank by cosine
similarity, take the top-N (`GRAPHITI_KEYWORD_SEARCH_EPISODE_TOP_K`,
default 5) — no threshold at all. This is deliberately different from
facts/entities: a full raw episode's real signal gets diluted by
boilerplate folded into the same embedding, so it systematically scores
lower than a short, clean fact/entity summary for the same underlying
event, even when it's exactly what the question asked about — confirmed
live, a threshold tuned for facts/entities rejected every one of 5
genuinely on-topic emails for a real query ("what is the message from
Aaron Desai," scores 0.28-0.39, all below 0.40). A top-N with no floor
accepts the risk of occasionally including a mediocre match when there's
no floor to reject it, in exchange for never wrongly rejecting the one
real answer purely because it's long.

### `delete_user` / `delete_episodes_before`

`delete_user` removes every node/edge belonging to this user's `group_id`
— Graphiti has no built-in "delete a whole group" call, so this runs the
scoped Cypher directly. `delete_episodes_before` is a two-phase retention
primitive (delete old `Episodic` nodes, then garbage-collect any `Entity`
left with zero remaining `MENTIONS`) — built but **not wired to anything**
(no scheduler calls it). Known caveat: an entity/fact with other surviving
episodes keeps its accumulated summary text unchanged even after the
episode that contributed part of that text is deleted — deletion reclaims
raw episode storage, it does not scrub derived summary content.

### Module-level `graph_service` singleton

Matches `wi_common.db.session`'s `db_manager` pattern.

## How the graph actually gets built (inside `add_episode`)

From our own code's side, building the graph is one call —
`GraphService.add_episode()`, called once per document from
`wi_connectors/sync/ingest/steps/push_to_graph.py`. We write zero
extraction logic ourselves. Everything else happens inside
`graphiti-core`'s library:

1. **Extract entities** from the episode text (its own LLM prompt, generic
   `"Entity"` type — no custom `entity_types` schema is passed today).
2. **Resolve/dedup entities** against what's already in the graph for that
   `group_id` — first via embedding similarity search, then an LLM call
   for anything ambiguous, merging into the existing node when it's the
   same real-world thing rather than creating a duplicate.
3. **Extract edges** (relationships/facts) between those entities, again
   its own LLM prompt.
4. **Resolve/dedup edges** the same two-tier way, plus temporal logic —
   checking if a new fact contradicts an existing one (e.g. "phone number
   changed") and marking the old edge `invalid_at` instead of just adding
   a new one.
5. **Extract entity attributes/summaries** — updates each entity's
   accumulated `summary` field.
6. **Write it all** — the episode node, entity nodes, `RELATES_TO` edges,
   `MENTIONS` edges (episode→entity), embeddings — to Neo4j.

We never pass `update_communities=True`, so **no Community nodes are ever
built** in our graph, even though our search recipe includes a
community-search step — it's always a no-op for us right now.

### Known gap: no entity schema

`add_episode` supports `entity_types`/`excluded_entity_types`/`edge_types`/
`edge_type_map`/`custom_extraction_instructions`/`previous_episode_uuids` —
none of them are used today. Concrete, confirmed cost of that: a real
transaction email produces a shared "HDFC Bank" hub entity whose summary
accumulates unrelated content from every email that ever mentions the
bank's name (CEO news, IPO notices, other people's transactions, KYC
updates — all in one node's summary, forever, unbounded), while the
transaction's own amount, merchant, and reference number each become
separate, disconnected entities instead of fields on one `Transaction`
node. A schema (e.g. a `Transaction` type with `amount`/`merchant`/
`reference_no` fields) would fix the fragmentation; it would not by itself
fix the hub-growth problem, which is inherent to Graphiti's name-based
dedup regardless of schema. Not yet built.

## `llm_adapter.py` — `GatewaySDKLLMClient`

Routes Graphiti's LLM extraction calls through `llm_gateway`'s SDK
in-process — no HTTP hop, no separate llm-gateway service to run.
`llm_gateway` is still the only place backend selection happens (see the
"LLM/embeddings backend" section under `wi_super_root` above for the full
priority order and the two real bugs found/fixed there — they apply here
too, since ingestion's extraction calls go through this exact same
adapter).

`json_object` mode (the response schema is injected into the prompt text,
not enforced API-side) — the same choice made when this went through HTTP,
since not every backend `get_default_client()` can select supports
OpenAI's strict structured-output mode. As of the schema-echo fix, the
schema is shown as a concrete filled-in example rather than a bare JSON
Schema object, with one corrective retry if the model echoes the schema
back anyway (see `_example_instance`/`_looks_like_schema_echo`).

`complete()` is synchronous (the underlying provider SDKs are sync) — run
it off the event loop, same as `llm_gateway/main.py`'s own HTTP endpoint
does for the exact same call.

## `embedder_adapter.py` — `GatewaySDKEmbedder`

Routes Graphiti's embedding calls through `llm_gateway`'s SDK in-process —
see `llm_adapter.py` above for why (same reasoning applies here). See the
"LLM/embeddings backend" section under `wi_super_root` above for why this
one specifically should stay on real OpenAI embeddings regardless of what
chat-completion backend is active.

## `reranker.py` — `GatewayRerankerClient`

Minimal LLM-based reranker, routed through `llm_gateway`'s SDK in-process,
used by `search()`'s cross-encoder step (not by `search_by_keyword`, which
uses `_filter_by_relevance`'s cosine similarity instead).

`graphiti-core`'s built-in `OpenAIRerankerClient` scores passages via
logprobs/logit_bias on a boolean-classifier prompt — a provider-specific
chat-completions feature `llm_gateway`'s own `LLMClient.complete()`
interface doesn't expose. This asks for a plain 0-10 relevance score per
passage instead, batched (`rerank_batch_size` passages per call, not one
call per passage) to keep call count down.

`complete()` is synchronous — run it off the event loop so scoring
passages concurrently (`asyncio.gather`) actually overlaps instead of
serializing on one blocked thread.

---

# wi_connectors

## `sync/ingest/` — the per-item ingestion pipeline

`SyncRunner.process_and_ingest` (`sync/runner.py`) runs an ordered list of
steps (`sync/ingest/steps/__init__.py`'s `INGEST_PIPELINE`), each a class
implementing `wi_common.pipeline.Step` and reading/writing a shared
`IngestionContext` (`sync/ingest/context.py`). One file per step, under
`sync/ingest/steps/`. Step order: `ProcessRawItem` → `PersistSourceRow` →
`UploadToColdStorage` → `RecordIngestionDocument` → `PushToGraph` →
`MarkGraphSynced` → `BuildIngestedResult`.

**Not one long-held transaction.** The two slow calls (`UploadToColdStorage`,
`PushToGraph` — observed at 5-35+ seconds per item on OpenAI, much longer
relayed through qwen/control-plane) never run while a Postgres transaction
sits open, since that holds a pool connection (and whatever row locks the
source-row write took) idle for the entire call. Each Postgres-touching
step (`PersistSourceRow`, `RecordIngestionDocument`, `MarkGraphSynced`)
opens and closes its own short `db_manager.session()` — never one shared
across steps. This is also what makes a crash between steps safely
resumable without re-fetching or re-uploading already-durable work:

- crash after `PersistSourceRow`: source row exists, no document row yet
  (or an unchanged one) — next attempt just redoes everything, cheaply.
- crash after `UploadToColdStorage` but before `RecordIngestionDocument`:
  nothing persisted yet points at the upload — next attempt re-uploads
  (harmless, same key) and proceeds normally.
- crash after `RecordIngestionDocument` but before `MarkGraphSynced`:
  content_hash/content_location are saved, `graphiti_episode_uuid` is
  still empty — the next attempt's `PersistSourceRow` check sees exactly
  that and redoes only the graph step.

## `orchestration/pipeline.py` — `IngestionPipeline`

Orchestrates: load connections → authenticate connectors → sync → persist
+ graph. Deliberately thin — the actual per-item logic lives in
`sync/ingest/`, the actual per-connector loop in `sync/runner.py`'s
`SyncRunner.sync_connector`; this class is just the API `main.py`'s
endpoints and `orchestration/scheduler.py` call.

## `orchestration/scheduler.py` — `run_due_syncs`

The one piece of "scheduling" this service owns — does not schedule
itself; something external (Railway Cron, currently `0 */3 * * *`) is
expected to call this periodically. "Due" means every active connection,
every registered connector type it has scopes for, every time this runs —
no per-connection cadence/backoff yet. Connections are processed
concurrently, bounded by `SYNC_MAX_CONCURRENT_SYNCS`, since this is an
I/O-bound workload (waiting on the Google API, Neo4j, the LLM backend, not
burning CPU).

## `persistence/` — Postgres row-level CRUD

Read/write helpers for `ingestion_documents`, `connector_sync_state` and related
tables. Used by both `sync/ingest/steps/` (per-item) and
`sync/runner.py`'s `sync_connector` (per-job).

## `processors/gmail.py` — `GmailProcessor`

Normalizes a raw Gmail message into the text Graphiti extracts from. No
entity/relation extraction happens here — that's entirely Graphiti's job
(see `wi_consumers/wi_rag/graph` section above).

**Content cleaning, not summarizing.** Body text over
`SYNC_GMAIL_CONTENT_CLEAN_MIN_CHARS` (default 200) goes through one LLM
call (`_clean_content`) before becoming episode content. The prompt is
explicit: strip boilerplate (greetings, sign-offs, legal/support
footers, calendar-tool/marketing branding) but preserve every concrete
fact — amounts, dates, names, reference numbers — verbatim and in order.
A true summary would risk losing exactly the numbers Graphiti needs to
extract later; cleaning only removes text that adds no information. No
character cap anywhere in this path — cleaning is what shrinks the
content, not a truncation cutoff (a cutoff risks slicing off a fact
partway through, same reasoning as `_filter_by_relevance`'s episode
top-k using rank instead of a hard limit). Falls back to the original
uncleaned text on any failure — never blocks ingestion over a cleaning
step, and never accepts a fabricated placeholder in its place (see the
silent-fallback-corruption bug under `wi_super_root`'s "LLM/embeddings
backend" section — the same fix applies here since this call also goes
through `get_default_client()`).

Most transactional/marketing email (order confirmations, bank alerts) is
HTML-only with no `text/plain` MIME part — falling back straight to
Gmail's `snippet` (a ~100-200 char auto-generated preview, deliberately
truncated mid-sentence) was silently discarding the entire real body,
amounts and all; `body_html` is only used as a last resort when there's
truly no `text/plain` part.

## Known gaps, not yet built

- **No PDF/attachment ingestion.** `extract_body`'s MIME-part walker only
  recognizes `text/plain`/`text/html` — any attachment (PDF, image) is
  silently skipped, even though Gmail's API exposes an `attachmentId` for
  it via the already-fetched `raw_payload`.
- **Graph retention covers email text only.** `wi_rag/retention.py` runs in
  wi-super-root and blanks email text in graph episodes after 24 hours; the
  extracted facts stay until account deletion. Graph building itself is
  paused in production (`FEATURE_RAG_INGESTION_CONSUMER_ENABLED=false`).
