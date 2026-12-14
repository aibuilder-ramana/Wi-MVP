# The Temporal Knowledge Graph — What It Is, How It Works, How Production-Ready It Is

## 0. Purpose of this document, and how it relates to `ARCHITECTURE.md`

`ARCHITECTURE.md` is a **code-module tour** — file by file, function by function. It predates most of the work described here and doesn't cover the structured query pipeline, the ontology, or any of the dedup/invalidation fixes.

This document is different: it explains the **concepts and current state** — what a temporal knowledge graph actually is, how this specific one is built and queried, how good it is right now, what's broken, what's been fixed, and what's genuinely still missing before this could serve real users from multiple data sources. Read `ARCHITECTURE.md` for "where is this function." Read this for "why does the system work this way, and can I trust it."

---

## 1. Executive Summary

**What this system does:** ingests a user's email (and eventually calendar, WhatsApp, etc.), builds a graph of people/organizations/topics/events and the facts connecting them, and answers natural-language questions about that data — either by computing an exact answer in code, or by having an LLM read relevant facts and write an answer.

**Current state, honestly:**
- The **ingestion pipeline** (one real connector: Gmail) works end-to-end and has been exercised against real pipeline code, not just test harnesses that bypass it.
- The **query pipeline**'s structured path (exact counts, comparisons, exclusions, frequency, existence checks) is the most heavily tested part of this system and is now solid across dozens of real test questions, including several classes of bug found and fixed this session.
- The single **biggest reliability risk** is that the classifier deciding *how* to answer a question is itself an LLM call, and LLMs sample probabilistically even at temperature 0 — this has caused several real, measured failures, most now mitigated (see §7).
- **Multi-source readiness is the weakest area.** Only Gmail is actually implemented. The connector pattern exists in the abstract, but nothing has exercised a second source, and nothing in the current design resolves "the same fact from two different sources disagreeing."

---

## 2. Prerequisites — what to know before touching this system

### 2.1 Graph database basics
A graph database stores **nodes** (things) and **relationships/edges** (connections between things), each able to carry their own properties — unlike a SQL table, there's no fixed schema forcing every "Person" row to have the same columns. This project uses **Neo4j**, queried in **Cypher**, a pattern-matching language (not SQL). See §6 for real examples.

### 2.2 Bi-temporal data modeling
"Temporal" here means every fact tracks **two independent timelines**:
- **Event time** (`valid_at` / `invalid_at`) — when the fact was actually true in the real world.
- **Transaction time** (`created_at` / `expired_at`) — when the system learned (or stopped believing) the fact.

These can differ — you might learn today about something that became true last month. This matters because it lets the system answer "what did we believe was true as of last week," not just "what's true right now," and because a contradicted fact is never deleted, only marked invalid — full history survives.

### 2.3 Why this system distrusts a single LLM call for anything countable
Repeated, direct testing (not theory) found that an LLM reading a list of facts and asked to count, compare, or rank them reliably gets it wrong once the list runs past a handful of items, or invents an entry that doesn't exist. The entire structured-query layer (§8) exists because of this, confirmed finding, not a hypothetical concern.

---

## 3. Part 1 — The Temporal Knowledge Graph

### 3.1 Core primitives
- **Episodic node** — one raw ingested item (one email). The atomic unit of provenance: every fact traces back to the specific episode it came from.
- **Entity node** — a person, organization, topic, etc. One node per real-world thing, reused across every episode that mentions it.
- **Edge (`RELATES_TO` in Neo4j, typed in this ontology)** — a fact connecting two entities, or an entity to the episode that mentioned it (`MENTIONS`).
- **`group_id`** — every node/edge carries `"user-{uuid}"`. This is the *only* thing separating one user's graph from another's; every query in this codebase starts by filtering on it.

**Worked example.** One real test email, subject "Re: Mortgage refi," from Jordan Blake, saying he found a 5.95% rate. This becomes:
- 1 **Episodic node**: the email's cleaned text, tagged with when it was sent and when it was ingested.
- 2 **Entity nodes**: a `Person` node named "Jordan Blake," a `Topic` node named "Mortgage Refinance" (`category: finance`).
- 3 **edges**: `(Episode) -[:MENTIONS]-> (Jordan Blake)`, `(Episode) -[:MENTIONS]-> (Mortgage Refinance)`, and `(Jordan Blake) -[:ABOUT]-> (Mortgage Refinance)` — the fact that connects the person to the topic, which is what a later query like "who emailed about finance" actually walks across.
All of this sits under one `group_id`, e.g. `"user-e22c8589-6d2f-573a-a8ba-f11ffecf4329"` — the test account used throughout this session's testing.

### 3.2 The Ontology — 12 entity types, 21 edge types

**Entity types**, split into tiers (core = always expected, domain = narrower/specialized):
| Tier | Types |
|---|---|
| core | Person, Organization, Event, Location |
| domain | Topic, Commitment, Document, Transaction, Account, Shipment, Medication, HealthCondition |

**Edge types** (21 total) include generic ones (`CONTACTS`, `MENTIONED_IN`, `ABOUT`) and typed, structured ones — e.g. `PAID` carries real `amount`/`currency`/`transaction_type`/`due_date`/`reference_number` fields, not just a free-text description. This was a direct fix: Graphiti's own generic extraction was found to bury real dollar amounts inside prose with no queryable field at all.

**Worked example.** A real test email from "SBI Card" saying a payment to IRCTC was processed. Before the typed-`PAID`-fields fix, this produced an edge whose only queryable content was the sentence it came from — a query asking "how much did I pay IRCTC" would have had to ask an LLM to re-read and re-parse that sentence every single time, with no guarantee of getting the number right twice in a row. With the fix, the same edge is stored as:
```
(SBI Card) -[:PAID {amount: 450.00, currency: "INR", transaction_type: "upi", reference_number: "..."}]-> (IRCTC)
```
Now "how much" is a direct property read, not a re-parse.

**`EDGE_TYPE_MAP`** constrains which edge types are even considered between which pairs of entity types — e.g. `("Person", "Organization")` only allows `EMPLOYED_BY`/`RESIGNED_FROM`/`APPOINTED_AS`/`REQUESTED`/`PAID`. This narrows what the extraction LLM has to choose from for any given pair, rather than letting it invent a relationship type from nothing.

A specific, real fix worth noting: bank-alert emails describe a payment as a relationship between two **Organizations** (the bank and the merchant) — there's no separately named "Transaction" entity in the text. Without `("Organization", "Organization"): ["PAID"]` explicitly added to the map, 10 out of 10 real transaction emails in testing produced an edge that was *named* "PAID" (the model's own fallback happened to guess right) but never got its structured amount/reference fields extracted, because the pairing wasn't recognized as a context where `PAID`'s typed attributes should be filled in.

### 3.3 Edge invalidation — what makes facts actually temporal, not just timestamped

Every edge type is classified in `EDGE_INVALIDATION_MODE`:
- **`current_state`** (only `EMPLOYED_BY` and `LOCATED_AT`) — a new fact *replaces* the old one. You work at one place at a time.
- **`repeatable`** (the other 19) — a new fact *coexists*. You can attend many meetings, make many payments, send many messages.

**Why this needed a deterministic code fix, not just a better prompt:** Graphiti's built-in contradiction detection casts a text-similarity net across *all* of a source entity's edges of a given relation name, regardless of target. Confirmed live: 10 real, independent "PAID" transactions from the same bank to 10 *different* merchants collapsed down to only the single most recent one ever staying valid — each new payment silently invalidated the previous real one. The LLM's own contradiction-detection prompt already had the right general instruction, including a worked example matching this exact shape, and still got it wrong **9 times out of 9** on real templated data. The fix (`edge_invalidation_patches.py`) enforces the classification in code: a `repeatable`-type edge is never allowed to invalidate another edge with a *different target*, full stop, regardless of what the LLM's own judgment says.

**Contrast with a `current_state` example to see why the two modes are genuinely different, not just a safer-vs-riskier setting:** if a new email says "I've resigned and joined Acme Corp," the new `EMPLOYED_BY -> Acme Corp` edge *should* invalidate the old `EMPLOYED_BY -> Previous Co` edge — you really can't work both jobs at once. Applying the `repeatable` rule here (never invalidate a different target) would be just as wrong as applying `repeatable`'s opposite to `PAID` — it would leave the graph claiming you work two jobs simultaneously forever. The classification isn't "safe default vs. risky default," it's a genuine, per-type fact about whether multiple simultaneous values make real-world sense.

### 3.4 Entity resolution & deduplication — the full mechanics

This is the process that decides, for every entity the extraction LLM just proposed, "is this a brand-new node, or the same real thing as something already in the graph?" It runs in four distinct stages, each narrowing down from the last — reading `graphiti_core/utils/maintenance/node_operations.py`'s `resolve_extracted_nodes` directly:

**Stage 1 — Candidate retrieval (recall, not a decision).** For every newly-extracted entity, the system runs a **cosine-similarity search** over this user's existing node embeddings (every entity's name/summary is embedded as a vector when it's created) to pull a short list of existing nodes that are semantically *close* to the new one. This stage never merges anything — it just narrows "every node this user has" down to "the handful that might plausibly be the same thing," which the later stages then judge properly. If this search finds zero candidates, the new entity is simply added as a genuinely new node — nothing to resolve against.

**Stage 2 — Exact name match (the fast path, zero LLM involvement).** Among the candidates from Stage 1, if *exactly one* existing node's name matches the new entity's name exactly (case/whitespace-normalized), it is merged **immediately** — no LLM call, no look at anything else about either entity. This is fast and usually fine ("Netflix" really is the same Netflix everywhere), but it is also the exact mechanism that merged two different real people both named "Priya Shah" into one node, since a human name is not reliably unique the way a company name usually is.

**Stage 3 — LLM-escalated judgment.** Anything that didn't resolve in Stage 2 (either zero exact-name matches, or *more than one* — an actual ambiguous case) gets batched into one LLM call (`dedupe_nodes` prompt) that reads the episode's own text and the candidates' summaries and decides which, if any, is the same real entity. This call is well-designed for genuine homonym cases (it correctly separates "Java the programming language" from "Java the island" when both already exist) — but its context object never includes a structured identity field like an email address, only names and free-text summaries.

**Stage 4 — Corroboration gate (this project's own fix, `dedup_patches.py`).** For `Person` and `Event` nodes specifically, two changes are layered on top of the above:
- Stage 2 is skipped entirely for these two types — they always escalate to Stage 3, because testing showed exact-name collision is both common and consequential for people and meeting titles in a way it mostly isn't for organizations or products.
- Stage 3's own merge decision is no longer trusted alone: a proposed merge only survives if the candidate node has no corroborating value stored yet (falls back to the LLM's tier-3 judgment), **or** that value (an email address, a meeting's start date) is literally found in the new episode's own text. Even escalating to the LLM alone did not fix the real Event-collision case found in testing — the LLM, shown the differing dates in each episode's content, still judged seven genuinely distinct meetings as duplicates. Requiring an actual corroborating fact, not just LLM "judgment," is what actually closed it.

**How the fix technically hooks in:** `resolve_extracted_nodes` calls `_resolve_with_similarity` and `_resolve_with_llm` as bare module-level function references, not methods on a class — so Python looks them up by name in the `node_operations` module's namespace at the moment they're called, not at the moment `resolve_extracted_nodes` itself was defined. `dedup_patches.py` takes advantage of exactly this: at import time, it does `node_operations._resolve_with_similarity = <wrapper>` and `node_operations._resolve_with_llm = <wrapper>`, rebinding those names in-place. Every future call inside the unmodified upstream library now transparently runs the wrapped version — no need to fork or patch `resolve_extracted_nodes` itself. The same technique is used in `edge_invalidation_patches.py`, rebinding `resolve_extracted_edge` across three separate modules that each imported their own reference to it.

**Edge resolution follows the same Stage 1-3 shape** (candidate retrieval by similarity → deterministic dedup → LLM judgment for ambiguous cases), just for facts instead of entities — the LLM step there is `dedupe_edges`'s `resolve_edge` prompt, which also handles contradiction detection (does this new fact *invalidate* an old one) in the same call. §3.3 covers why that contradiction judgment specifically needed a deterministic override on top.

**The confirmed bug:** tier 1 is dangerous wherever names collide often. Two different real people both named "Priya Shah" (different email domains) were merged into one node this way — zero LLM reasoning ever ran. Separately, seven genuinely distinct real meetings, all titled "Estate Planning review" on different dates with different attendees, collapsed into one Event node whose summary became a blended mess of all seven — and escalating to the LLM alone didn't fix it; the LLM, even shown the differing dates in each episode's own content, still judged them duplicates.

**The fix** (`dedup_patches.py`), for `Person` and `Event` specifically:
- Always skip the zero-LLM fast path — force escalation to LLM judgment.
- Then require more than LLM judgment alone: a proposed merge only survives if the candidate has no corroborating value stored yet, *or* the new episode's own text actually confirms the same email/date. "These seem similar" is no longer enough for these two types.

This is a documented, upstream gap in the open-source library itself (confirmed by reading `graphiti_core/utils/maintenance/dedup_helpers.py` and `dedupe_nodes.py` directly) — this project independently found and fixed the same bug the underlying library still has.

**Stage 5 — Force-merge, confidence flagging, and an ambiguity guard (2026-10, `dedup_patches.py`'s third and fourth patches).** Real cross-source calendar testing found the *opposite* failure from Stage 4: the same real "Jordan Blake," same real email, fragmented into two separate Person nodes across two episodes — the LLM's merge proposal is a probabilistic judgment call, not a guarantee, even when the deciding fact is completely unambiguous. A **force-merge** check was added, symmetric to the Stage 4 reject check: if any candidate in the same pool the LLM was given has a corroborating value that's also literally present in the episode's own text, merge deterministically regardless of the LLM's silence.

Verifying this at scale (15 people × 3 episodes) surfaced a second, deeper bug: **all 15 still fragmented**, despite the force-merge check firing. Root cause — `graphiti_core`'s own `_resolve_with_llm`, when the LLM judges "not a duplicate," sets the resolved node to the extracted node **itself** (`resolved.uuid == node.uuid`), never to `None`. The original check only tested `is None`, so it was dead code for the dominant case. Fixed by treating a self-reference the same as `None`; re-verified at the same scale: 15/15 now resolve to exactly one node.

Two further gaps closed the same week: (1) every merge outcome — rejected, force-merged, or silently accepted on name alone with nothing to check against — was indistinguishable once written to the graph, so a `resolution_confidence` flag (`"corroborated"` or `"name_only"`) is now written for exactly those three cases, surfaced via the `resolution_review` query domain (§8) so a name-only merge can be reviewed rather than trusted forever; and (2) the force-merge check itself took the *first* matching candidate without checking for a second, equally-matching one — exactly the "transitive/cascading merge" risk where a single bad link can chain unrelated records together — now requires an unambiguous single match, logging and leaving unresolved otherwise. Corroboration coverage was also extended past Person/Event to Organization (`domain`), Transaction (`reference_number`), and Shipment (`tracking_number`) — every other entity type with a comparably strong, literal identifier.

**A subtle persistence-ordering trap, found while building the confidence flag:** writing `resolution_confidence` directly to the node mid-resolution appeared to work (confirmed via direct trace) but read back as `None` once the episode finished. Cause: node persistence (`EntityNode.save`) runs *later in the same `add_episode` call* and does `SET n = $entity_data` — a full property **replacement**, not a merge — silently wiping anything set earlier in that call that isn't part of the node's own declared data. Fixed by buffering the flag and flushing it only after `add_episode` itself returns (a second monkeypatch, on `Graphiti.add_episode`).

**Backfill for already-fragmented nodes (`wi_consumers/wi_rag/graph/resolution_backfill.py`):** none of the above un-splits a node that fragmented *before* the fix landed — it only prevents new fragmentation. A one-time run against the test tenant merged **65 duplicate Person nodes across 57 email-sharing groups** (including Jordan Blake and Marcus Webb) via `apoc.refactor.mergeNodes`. This is now a reusable, idempotent function (`run_backfill_all_labels`) called automatically at the end of every full sync (`wi_connectors/main.py`'s `_run_full_sync`), piggybacking on the existing daily-sync cadence rather than needing new scheduling infrastructure. Deliberately excludes Event: the one confirmed real Event failure (seven distinct meetings collapsing into one) is *over*-merging, the opposite problem — a backfill that merges more same-date Event nodes would make it worse, not better; fixing that needs corrected resolution logic at ingestion time, not a Cypher merge after the fact.

### 3.5 The graph database itself — how it's actually stored and queried

Everything lives in Neo4j as `Entity` nodes (labeled with their specific type, e.g. `Person`) and `Episodic` nodes, connected by `MENTIONS` edges (episode → entity) and `RELATES_TO` edges (entity → entity, with a `.name` property holding the specific relation type like `PAID`). There is no separate node "table" per entity type — one flexible node shape, distinguished by labels and whatever properties that type's Pydantic model defines (a `Topic` node has a `.category` property; a `Person` node doesn't).

---

## 4. Part 2 — Ingestion Pipeline, Step by Step

Driven by `run_ingest_pipeline`, running a fixed ordered list (`INGEST_PIPELINE`) of steps against one shared `IngestionContext`, one email at a time:

1. **`ProcessRawItem`** — the connector-specific processor (`GmailProcessor`) cleans the raw email: strips quoted reply chains (so a forwarded old statement never reads as a fresh new assertion), removes footer/boilerplate noise via a small LLM call, and produces the clean `content` text that everything downstream reads from.
2. **`ExtractTopics`** — **the single most important step in this whole pipeline.** A dedicated, narrow LLM call — independent of Graphiti's own extraction — reads the email and answers "what topic(s) is this about, and which category does each belong to?" The category must be one of the real, current categories already in the graph (validated in code, never invented). Writes rows into Postgres's `TopicLink` table. This exists because Graphiti's own broad extraction was found genuinely incomplete at this specific job: two real emails with subjects literally "Discussion: Recruiting" / "Discussion: Career Coaching" mentioned only the sender, no Topic entity at all — and category-count queries recovered barely a third of real senders relying on the graph alone.
3. **`PersistSourceRow`** — saves raw email metadata (sender, subject, date, thread) to Postgres (`GmailMessage`/`GmailThread`). Also checks "has this exact content already been fully graphed?" — if yes, skips everything below (idempotent re-sync, crash-safe).
4. **`UploadToColdStorage`** — saves the full cleaned text to S3/MinIO, so the real content can be re-read later (e.g. answering "what did X actually say" needs the real snippet, not just a topic label).
5. **`RecordIngestionDocument`** — a tracking row linking the raw email to whatever gets created downstream.
6. **`PushToGraph`** — calls Graphiti's `add_episode` (the internals are §5 below). This is where entities, edges, dedup, and invalidation all happen.
7. **`WriteSupersedesEdge`** — calendar-only: if a meeting's start time changed, links the new version to the old one explicitly rather than treating it as an unrelated new event.
8. **`MarkGraphSynced`** / **`BuildIngestedResult`** — bookkeeping.

**Why a separate Postgres ledger (`TopicLink`) exists at all, next to the graph:** the query side needs an *authoritative*, always-trustworthy source for "which category is this topic." Graphiti's own graph-side `Topic.category` property is a second, independent LLM judgment that can — and has been confirmed to — disagree with the ledger. The fix applied this session (`people.py`'s `_people_for_topic`) stopped trusting the graph's own category property for aggregation entirely, relying on the ledger alone: an Enron-style test email that merely *mentioned* "hold off on any international travel" in passing (an immigration-case email) got its own graph Topic node mis-tagged `category="travel"`, which then surfaced its sender under a "who emailed about travel" query with no real travel content at all.

**Worked example — tracing one real email through all 8 steps.** Marcus Webb emails: *"the kitchen reno is now $28k, up from the original $19k quote because the cabinets we picked are 'custom' now."*

| Step | What actually happens to this email |
|---|---|
| 1. ProcessRawItem | Quoted-reply text (if any) stripped; boilerplate cleaned; clean text produced |
| 2. ExtractTopics | LLM call returns `{"topic": "Kitchen Renovation", "category": "home_improvement"}` → one row written to `TopicLink` |
| 3. PersistSourceRow | A `GmailMessage` row created: sender "Marcus Webb", subject, date |
| 4. UploadToColdStorage | Full cleaned text saved to S3, a `content_location` pointer returned |
| 5. RecordIngestionDocument | A tracking row links this email's ID to what gets built next |
| 6. PushToGraph | Graphiti's own extraction creates/reuses a `Person` node "Marcus Webb" and a `Topic` node "Kitchen Renovation," plus the `ABOUT` edge connecting them — and separately extracts the $28k/$19k figures into the edge or node summary text |
| 7. WriteSupersedesEdge | Skipped — this step only runs for calendar events |
| 8. MarkGraphSynced/BuildIngestedResult | Marked complete; a repeat sync of this exact email will now short-circuit at step 3 |

Later, asking *"How much did Marcus Webb's kitchen renovation end up costing?"* reads the `TopicLink` row to confirm he's connected to the right topic, then pulls the real text back from cold storage (step 4's pointer) to answer with the actual $23k-after-negotiation figure from his follow-up email — not just the topic label.

### 4.1 Connector architecture — what "adding a new source" actually requires

`ConnectorRegistry` maps a `connector_type` string (e.g. `"gmail"`) to two functions: a `processor` (raw data → clean text + metadata) and a `persist_fn` (raw data → Postgres rows). Only Gmail has both implemented. Adding a second real source (calendar sync exists partially; WhatsApp/Slack do not) means writing both functions for that source, plus deciding how its own topic/category extraction and entity resolution should work — none of that is automatic just because the registry pattern exists.

---

## 5. How Graphiti Works Internally — Inside One `add_episode` Call

1. **Create the Episode node** — tagged with `reference_time` (when it happened) and `created_at` (when it was added) — deliberately two different timestamps.
2. **Extract entities** — one LLM call: "what people/organizations/topics/etc. are mentioned?" (constrained to the 12-type ontology).
3. **Resolve (dedupe) entities** — the fast-path/LLM/corroboration mechanism from §3.4.
4. **Extract relationships** — a second LLM call, running at the same time as step 5: "what connects these entities?" (constrained by `EDGE_TYPE_MAP`).
5. **Extract attributes** — a third LLM call fills in each entity's/edge's own specific fields, deliberately shown only the *new* facts from this email, not the whole graph, to avoid regenerating things that already exist.
6. **Check for contradictions** — compare each new edge against existing edges between the same two nodes, applying `current_state` vs `repeatable` logic from §3.3.
7. **Save** — one batched write to Neo4j.

Every one of steps 2-5 is a separate LLM call reading the same email from a different angle — this is why ingestion is the slow, expensive part of the pipeline, and why episodes for one user must be added one at a time, never in parallel (two concurrent writes to the same node would race).

---

## 6. Cypher — the Query Language

Cypher describes graph *patterns* directly: `()` is a node, `-[]->` is a relationship. Two real examples from this codebase:

```cypher
MATCH (p:Entity {group_id: $group_id}) WHERE 'Person' IN labels(p)
  AND toLower(p.name) = toLower($person_name)
MATCH (ep:Episodic)-[:MENTIONS]->(p)
RETURN DISTINCT ep.uuid AS uuid, ep.content AS content
```
*"Find the Person node with this exact name in this user's own graph slice. Find every Episode with a `MENTIONS` arrow pointing at that person. Return each one's ID and text."*

```cypher
MATCH (t:Entity {group_id: $group_id}) WHERE 'Topic' IN labels(t) AND t.name IN $names
RETURN t.name AS name, t.category AS category
```
*"Find Topic-labeled nodes matching this list of names, return their category."*

Every real query in this codebase starts with `{group_id: $group_id}` — omit it, and you'd be querying across every user's data at once.

---

## 7. Part 3 — Query Pipeline, Step by Step

**Rewritten 2026-10: the structured-query layer described below (`ClassifyStructuredIntent`/`RunStructuredQuery`, steps 3-4 in the original 8-step list) was removed from `PIPELINE` by explicit decision — see §9's changelog entry for the full reasoning.** The short version: that layer answered by reading fixed-schema SQL tables (same shape as `financial_transactions`), and the same objection that killed the finance table applies to the whole approach — real messy data doesn't reliably fit a fixed table format, and forcing it to is where most of the genuinely hard bugs in this document came from. Every question now goes through the same plain fetch-and-synthesize path, including ones (counting, ranking, comparing) that used to get a guaranteed-exact computed answer — that accuracy guarantee is a known, deliberately accepted tradeoff now, not an oversight (§10).

The current, live pipeline (`PIPELINE`, 9 steps against one shared `QueryContext`):

1. **`ClassifyIntent`** — real question / small talk / unsupported write-action / general knowledge?
2. **`ExtractKeywordsAndDates`** — named topics, date ranges ("in August," "last 3 months"), and two-period comparisons ("this month vs last month").
3. **`RetrieveByKeyword`** — graph content search for each keyword, now **expanded through the topic-aliases table first** (2026-10, see §3.4's alias note and §9) — a keyword like "Lisbon offsite" also searches under any other real topic name confirmed to be the same subject (e.g. "Team Offsite"), so episodes filed under a differently-worded alias for the exact same real thing are no longer silently missed. Retrieval only - the alias table is never read as an answer source itself.
4. **`RetrieveByDateRange` / `RetrieveFallbackRankedSearch`** — date-filtered and ranked-search supplements to the keyword search above.
5. **`BuildContextSections`** — formats retrieved facts into a prompt, capped to a bounded size (found necessary: an uncapped 200-episode context blew the synthesis call's output token budget, causing every retry to fail silently).
6. **`SynthesizeAnswer`** — always the free-text path now: an LLM reads retrieved facts/entities/messages and writes the answer, with grounding checks layered on top (does every stated number match the actual bullet list; does every named person actually appear in the source facts; does every stated date actually appear in the source facts — the last one still only partially covered, see §10).
7. **`GeneralKnowledgeFallback` / `NotFoundFallback`** — last resorts; `NotFoundFallback` always runs last, guaranteeing an answer is never `None`.

**Worked example — tracing a real question end to end, as the pipeline runs today.** *"What is the latest on the immigration filing?"* (Elena Shaw's deliberately-conflicting email/calendar test case, §9)

| Step | What it actually produces |
|---|---|
| 1. ClassifyIntent | `PERSONAL_QUESTION` |
| 2. ExtractKeywordsAndDates | `["immigration filing"]` |
| 3. RetrieveByKeyword | Alias expansion finds "Immigration Filing" is linked to "Immigration Case Review" (confirmed the same real subject, §9's `normalize_topic_names.py`), so the graph search ALSO runs for that second phrase — finding the calendar episode, whose own text never contains the literal words "immigration filing" at all |
| 4. Date/ranked-search steps | No date range named; ranked search supplements with nothing new, both real episodes already found |
| 5. BuildContextSections | Both episodes' real content (the email's "pushed to next quarter," the calendar's "actually confirmed... THIS quarter, not next quarter as discussed by email") land in context, correctly dated |
| 6. SynthesizeAnswer | *"USCIS pushed the immigration interview to next quarter. The latest update from Elena Shaw on September 23, 2026, stated the interview was pushed, but a later meeting on October 1, 2026, confirmed it is actually happening this quarter."* — both sources present, conflict stated plainly, not silently dropped (the conflict-preservation instruction added to the synthesis prompt itself, §9) |
| 7. Fallbacks | Skipped — step 6 already produced a real answer |

Without the alias expansion in step 3, this would have missed the calendar episode outright (no literal keyword match) and answered from the email alone, silently omitting a real, confirmed contradiction.

### 7.1 Why step 3 ran 3 samples instead of 1 (historical — describes the removed structured layer)

LLMs are probability samplers, not deterministic lookups, even at temperature 0 — floating-point non-associativity in batched inference can flip which of two similarly-likely continuations a call lands on, run to run, for the *exact same prompt*. Confirmed live: "who emailed about both finance and travel" sometimes correctly returned both categories, sometimes silently dropped one — on identical input. Running the classification 3 times and merging (union for lists — an omission on one run rarely repeats on every run) makes a single sample's bad luck much less likely to become the final answer. It does not make any individual sample more reliable, and measured directly: for one specific phrasing, the single-sample success rate was ~7%, and even 3-way voting only reached ~20% — self-consistency has limits against a *systematic* bias, not just random noise (see §9). Kept here because the underlying lesson generalizes beyond the specific removed step it was built for.

### 7.2 The keyword-to-category verification pass (historical — describes the removed structured layer)

Even with self-consistency, a large and important class of questions kept failing: casual phrasings the classifier's examples never covered ("tech stuff," "cars," "my kids," "my dog," "fixing up the house," "health and wellness") — a measured **0-for-5 to 0-for-8** failure rate across spot checks, not a rare edge case. The fix is a second, narrow, focused LLM call: for any keyword that doesn't exactly match a known category name *or* a known specific topic, ask "does this phrase mean one of these real categories, worded differently, or is it genuinely specific and not in this list?" — grounded in the live taxonomy, not a hand-written list of paraphrases. After this fix, all 8 previously-failing phrasings resolved correctly, while specific real topics ("Mortgages," "Skiing") still correctly stayed narrow rather than being over-promoted to their whole parent category (a *different* bug, found and reverted earlier the same day — see §9). The general pattern here — a second, narrow, evidence-grounded verification call fixing a first call's over-reach — is the same shape later reused for `normalize_topic_names.py`'s alias verification (§9), independent of this specific removed step.

---

## 8. The 12 Structured Query Domains (historical — this entire layer is disabled, not part of the live pipeline)

**This whole section describes `ClassifyStructuredIntent`/`RunStructuredQuery`, removed from `PIPELINE` 2026-10 (§7, §9).** None of these domains run today; every question goes through free-text synthesis instead. Kept for historical record of what was built and why each domain existed - useful if this layer, or something like it, is ever reconsidered, but none of it is reachable right now.

Each existed because free-text synthesis was tested and found to reliably fail at that specific question *shape* — usually anything requiring counting, comparing, or ranking across more than a handful of items. That finding itself hasn't been invalidated - the tradeoff was accepted deliberately (§9, §10), not because the original failure mode stopped being real.

| Domain | Answers | Example question | Real example answer (from this session's testing) |
|---|---|---|---|
| `people` | who/how many relate to a topic/category — union, intersection, or exclusion | "who emailed about finance and travel" | "0 people found" (true — verified no real overlap at the time) |
| `people` (exclusion) | same, minus a second category | "who emailed about home improvement but never about finance" | "13 people found: Chloe Morgan, Diego Chen, ..." |
| `most_recent` | the single latest match, not the full list | "who most recently emailed about personal finance" | "Robert Murphy - 2026-09-16T00:56:00+00:00" |
| `topics_for_person` | every topic one named person has discussed | "what has Jordan Blake emailed me about" | "Jordan Blake has emailed/met about 4 topic(s): Budgeting, Car Loan Refinancing, Mortgage Refinance, refinancing" |
| `events` | count/list calendar events, with or without a topic filter | "what meetings do I have?" | "0 meetings found" (a confident, real zero — this test account has no calendar data) |
| `event_history` | one named event's own date/time, current or original | "when is my 1:1, has it moved" | *(not exercised in this session's test data — no real calendar events to test against)* |
| `event_attendees` | who's actually on one named event's attendee list | "who's attending the budget review" | *(same — untested, no real calendar data)* |
| `cross_type` | combined email + meeting count for one topic | "what's going on about career development, emails or meetings" | "26 email(s) and 0 meeting(s) found" |
| `finance` | real money — sums, bank/merchant comparisons, payment existence | "compare my finance emails this month vs last month" | "You received 5 finance emails last month and 0 this month" |
| `category_comparison` | which of two named categories has more emails | "do I get more emails about finance or about travel" | "You get more emails about finance (59) than travel (42)" |
| `person_topic` | does one named person relate to one named topic — scoped yes/no | "did Jordan Blake ever email about finance" | "Yes - Jordan Blake emailed about that (3 topic(s))..." |
| frequency ranking (a flag on `people`) | who did something the *most* — real per-sender counting | "who emails me most often about travel" | "Karan Mehta, Priya Anand emailed the most (2 email(s) each)" |
| `resolution_review` | which entities are flagged as low-confidence (name-only) merges | "which of my contacts might be wrongly merged" | "0 entities currently flagged" (clean after the 2026-10 backfill) |

Every one of these ends in a deterministic template, never an LLM phrasing call for the number itself — the single most common failure mode found in this project's testing was a template-shaped answer "forgetting" to use the exact number it was handed.

---

## 9. Full Changelog — Everything Fixed This Session

**Infrastructure / config:**
- `.env` was silently never read for most settings (a relative path bug in nested Pydantic config classes) — fixed with absolute paths; this had been masking a stale local-Neo4j fallback for an unknown period.
- `.env` was missing `LLM_PROVIDER`/`LLM_MODEL`/`LLM_FAST_MODEL` — the entire query pipeline had been silently using a fake templated LLM client instead of real calls.

**Entity/edge correctness (earlier this session):**
- Person/Event name-collision dedup (corroboration gating, §3.4).
- Edge over-invalidation for repeatable events/transactions (§3.3).
- Missing structured `PAID` data for Organization-to-Organization transactions.

**Query pipeline — logic bugs found and fixed:**
- Intersection questions silently computed a union instead (a multi-category list was always one OR-group, even with `intersection: true`).
- Period-comparison questions ("this month vs last month") misrouted to a bank/spending domain purely because of the word "finance."
- Broad date-range questions failed outright — 200 unfiltered results blew the synthesis token budget; fixed by applying an existing (but previously unused here) result cap.
- A date range with genuinely zero data got a confident, fabricated, different-every-run answer instead of "no info" — an empty-but-real result looked identical to "never searched" to a downstream guard.
- `count == 0` was treated as "no answer" (falling through to generic NOT_FOUND) in three separate formatters (`people`, `events`, `cross_type`) — fixed to report a confident "0 found" each time, consistent with an existing fix already applied to the `finance` formatter.
- The self-consistency merge function had its own bug: list-only fields (`topic_keywords`, `banks`) incorrectly collapsed to a bare string when there was only one value, silently breaking every downstream consumer expecting a list.
- A bullet-count reconciliation check was too permissive — it read bullets ending in a bare year ("...on August 7, 2026") as a count, once summing three years into "6078 emails." Tightened to require a colon immediately before the number.
- Keyword→category promotion only fired when `category` was empty, so a second category-equivalent keyword (e.g. "travel" alongside an already-set "finance") never got merged in — fixed to merge into an existing category, not just fill an empty one.

**New capabilities built this session:**
- `category_comparison` domain (§8).
- `person_topic` existence-check domain (§8) — also fixed the *routing*, which previously depended on an inconsistent classifier `domain` choice rather than which fields were actually populated.
- Negation/exclusion (`exclude_topic_keywords`/`exclude_category`) on the `people` domain.
- Frequency ranking (`rank_by_frequency`) — real per-sender counting, not an unordered subset.
- The self-consistency mechanism itself (§7.1).
- The keyword-to-category verification pass (§7.2) — the single highest-impact fix, closing a confirmed 0-for-5-to-8 failure rate on casual category phrasing.

**Found, fixed, then reverted (kept here for transparency):** a broader keyword→category promotion rule briefly caused "mortgages" and "skiing" to be over-promoted to their whole parent category (18→43, 11→76) by conflating "this keyword is A topic under category X" with "this keyword means category X broadly." Caught by regression testing, reverted same day.

**Misdiagnosed, corrected:** a test case ("who emailed about both finance and travel" → 1 person) was initially treated as a regression. It wasn't — the person's own email content genuinely mentioned both travel and tax-return topics; the ground truth had legitimately changed when new test data was added.

**Entity resolution deep dive and hardening (2026-10), prompted by deliberate cross-source calendar testing and a review of published entity-resolution practice:**
- Found and fixed the force-merge dead-code bug (§3.4, Stage 5) — a wrong `is None` check meant the fix shipped earlier that week had never actually fired for the dominant failure case. Verified with a 15-person × 3-episode batch before (0/15 fixed) and after (15/15 fixed) the one-line correction.
- Ran a one-time backfill merging 65 already-fragmented Person nodes across 57 groups (§3.4) — the forward-looking fix alone can't undo damage that happened before it existed.
- Added `resolution_confidence` flagging, the `resolution_review` query domain, an ambiguous-match guard against cascading merges, and extended corroboration to Organization/Transaction/Shipment (§3.4, Stage 5) — a direct application of published entity-resolution practice (tiered confidence, human review queues, transitive-merge guards) to this project's own LLM-judgment-based design.
- Found and fixed a persistence-ordering bug while building the flag above: a property set mid-resolution was silently wiped by the node's own later save within the same `add_episode` call (§3.4).
- Fixed `compute_topics_for_person`'s silent first-source-wins bug (`topics.py`): a topic mentioned by two different episodes kept only the first episode's detail snippet, with no source attribution — now accumulates every distinct snippet, labeled by source (`[Email] ... | [Calendar] ...`).
- Found and fixed a deeper, separate gap while verifying the above: calendar episodes had **zero** topic attribution through any path (graph `MENTIONS`, text-substring fallback, or the ledger) because the TopicLink-ledger query only ever joined through `GmailMessage`, despite calendar topics already being extracted and stored at ingestion time (`step01c_extract_topics.py` always ran for both connector types). Added the missing calendar-side join (`CalendarEvent` via `google_event_id`, matched by organizer email or attendee name) — confirmed live: a deliberately-conflicting calendar event's own topic ("Immigration Case Review," contradicting the email thread's stated timeline) is now visible in query output instead of silently absent.

**Complex-data stress testing (2026-10), prompted by a request to add messier test data and hunt for remaining bugs:**
- **Total query-pipeline outage found and fixed.** The database was 4 Alembic migrations behind the codebase (missing `is_demo` on `google_connections`, among others) — every single query crashed before doing anything else. Root cause of the gap: the migration that adds `is_demo` (needed on every query) bundles in an unrelated `demo_recommendation_cache` table requiring the `pgvector` Postgres extension, which isn't installed on this server — so the whole migration aborted atomically, including the unrelated column every request depends on. Unblocked by adding `is_demo` directly via raw SQL and stamping Alembic past the two vector-dependent migrations (both are for an unrelated demo-recommendation feature); the two clean migrations after them applied normally. The `demo_recommendation_cache`/`demo_answer_cache` tables remain unapplied until `pgvector` is actually installed — narrower blast radius (only that specific feature), not a universal blocker.
- **The entire `finance` structured-query domain is dead for new data (open, deferred by request).** `step01b_extract_financial_transaction.py` — the only thing that ever wrote to the `financial_transactions` table `compute_finance_result` reads — was removed from `INGEST_PIPELINE` at some point before this round, with nothing replacing it. Confirmed empirically: "Did I ever pay Nimbus Cloud more than $4000?" confidently answered "No" despite a real, correctly-resolved $4,500 transaction existing in the graph. Not fixed this round (deliberately deferred — out of scope for now, since fixing it means rebuilding structured-table ingestion work).
- **Topic-name canonicalization was missing across independent per-episode extractor calls**, confirmed precisely: the same three-email "Lisbon offsite" thread got tagged "Team Offsite," "Lisbon Offsite," and (from Graphiti's separate graph-side extraction) "team offsite" — one real subject, three names — which silently undercounted a frequency query (2 instead of 3 real emails). Fixed by grounding `topics/extractor.py`'s prompt against the user's own existing topic names (mirroring the pattern already used for categories), with explicit instruction to reuse an exact existing name only when unmistakably the same real subject. Net improvement, confirmed: a within-thread case now unifies correctly, and an initial over-eager version that falsely matched an unrelated "car registration renewal" onto an existing "Car Loan Refinancing" topic was caught and tightened. **Known remaining edge case:** a brand-new, never-before-seen specific topic can still sometimes snap onto an unrelated existing name instead of getting its own (confirmed: two separate test calls about a new "Reykjavik offsite" produced two different wrong existing-name matches, neither mentioning Reykjavik). A real fix needs either a pre-filtered candidate list or a two-stage classify-then-verify pass (same shape as §7.2's keyword-to-category verification) — deferred as a bigger piece of work, not a quick tweak.
- **`resolution_review`'s zero-result case gave a misleading answer.** Its `{"count", "entities"}` shape matched none of `synthesize_structured_answer`'s dedicated dispatch conditions, so a genuine "0 flagged" fell through to the generic LLM-phrasing path — which is told to treat an empty/zero result as NOT_FOUND — producing "I don't have any information about that yet. Try asking again once your Gmail/Calendar have synced" for what should read as a clean, confident "nothing to review." Fixed with a dedicated formatter, same pattern as the `people`/`events`/`finance` zero-count fixes already in this changelog.
- **Shipment attribute staleness found, LATER FIXED (see this section's final entry below).** A Shipment node's `status` stayed `"shipped"` after a later episode explicitly said "delivered." At the time this was found, not currently user-facing — free-text synthesis reads raw episode content directly rather than the stale structured attribute, and correctly answered "delivered" — but would have become a real problem if any future path ever read `Shipment.status` directly.
- **All Phase 5 corroboration types (Organization/domain, Transaction/reference_number, Shipment/tracking_number) exercised for the first time with real data and confirmed working**: an Organization mentioned two different ways ("Nimbus Cloud" vs. "Nimbus Cloud Solutions Inc.") correctly merged via shared domain; a templated invoice-then-payment-confirmation pair correctly merged via shared reference number; a first-ever Shipment entity correctly classified and deduplicated via tracking number.

**Grounding-check reliability bugs (2026-10), found tracing real query failures:**
- **A systemic false-positive in the anti-hallucination name check.** `_find_ungrounded_names` (`helpers.py`) flagged the ordinary word "Yes" as a fabricated name whenever an answer naturally started "Yes, [Name]..." immediately followed by a real, legitimately capitalized proper noun — the line-start exemption only covers a lone capitalized word with nothing capitalized right after it, so "Yes" lost that exemption the moment it was followed by a real name. Confirmed this silently exhausted every retry and fell through to "I don't have any information about that" on two genuinely correct, fully-grounded answers ("Is BlueWave Logistics a real company...", "Does Felix Agyemand know..."). Not a rare edge case — starting a yes/no answer with "Yes,"/"No," immediately before a name is an entirely ordinary sentence shape. Fixed by adding "yes"/"no" to the check's stopword list.
- **A second false-positive, same mechanism, different trigger: simple English pluralization.** Asking "are there two different Amara Chens in my contacts" produced a fully correct answer ("There are two different Amara Chens...") that still got rejected every time, because the literal string "chens" (plural) never appears anywhere in source text — only "Chen" (singular) does. Fixed by treating a candidate as grounded if its singular form (strip a trailing "s") appears in the source pool.
- Both fixes verified together: all three previously-failing real questions (BlueWave, Felix, Amara Chen) now answer correctly.

**Multi-attendee calendar edge misattribution (2026-10), found while investigating why a stronger synthesis model still couldn't fix a missing-meeting answer:**
- Confirmed a real Graphiti extraction bug: when a calendar event has multiple attendees, its own edge extraction can misattribute one attendee's `ATTENDS` fact onto a DIFFERENT attendee's Person node. Direct evidence: a real "Priya Deshmukh is attending..." fact ended up as an edge sourced from Victor Hale's node, while Priya's own node had zero `ATTENDS` edges at all — not a synthesis-quality problem (a stronger model, gpt-4o, still couldn't produce the right answer, because the retrieved context itself was already wrong).
- Fixed going forward with a new deterministic ingestion step, `WriteAttendsEdges` (`wi_connectors/sync/ingest/steps/step05c_write_attends_edges.py`, wired into `INGEST_PIPELINE` right after `WriteSupersedesEdge`): after each calendar episode is pushed to the graph, writes a correctly-attributed `ATTENDS` edge for every real attendee directly from `CalendarEvent.attendees` (already known precisely, no LLM guessing) - additive only, doesn't touch whatever Graphiti's own extraction wrote. Confirmed live with a fresh two-attendee event: both attendees got their own correctly-named edge.

**Structured-query layer removed entirely (2026-10), by explicit decision:** `ClassifyStructuredIntent`/`RunStructuredQuery` taken out of `PIPELINE` (§7, §8) — no more deterministic, SQL/Cypher-computed answers for counting/ranking/comparing questions. Rationale, in the user's own framing: the same objection that killed the `finance` domain (real data doesn't reliably fit a fixed table format) applies to the whole structured layer, not just that one table - `TopicLink`, the category taxonomy, the `people`/`events`/`cross_type` domains were all the same shape of thing. Accepted tradeoff, confirmed by re-testing: "How many people emailed me about personal finance?" regressed to the exact free-text miscounting/invented-phrasing failure mode this layer was originally built to prevent ("Robert Murphy is about Personal Finance" - not a real sentence) - deliberately accepted, since counting accuracy isn't a real usage pattern for this user. In exchange, a real false-negative was fixed as a side effect: "Did I ever pay Nimbus Cloud more than $4000?" now correctly finds the real transaction via retrieval instead of hitting the dead `finance` table first.

**The topic-aliases system (2026-10) - the real fix for topic-name fragmentation, replacing the write-time grounding approach above:** inspired directly by reviewing Instinct's (supermemory.ai) file-based memory architecture - rather than forcing one canonical name per episode at write time (the approach two entries up, which fixed fragmentation but caused real over-merges), topic names are now left alone at write time (`topics/extractor.py`'s grounding instruction removed again), and a separate, later, lower-stakes batch process (`wi_consumers/wi_rag/wi_rag_testing/expertise_demo_data/scripts/normalize_topic_names.py`) clusters genuinely-matching names into a new `topic_aliases` table - never renaming or merging anything, just adding a lookup. Explicit production-grade bar set for this work: duplicate/unlinked data is an acceptable outcome, inconsistent or incorrect data is never acceptable, even transiently. Getting there took four real, confirmed reliability fixes, each kept as a standing safeguard in the script, not a one-off tweak:
  1. *One-shot clustering, no verification* → ~30% of proposed groups were category-level false merges (e.g. "Project Atlas" generalized into "Project Management").
  2. *Added a verification pass, but name-only* → correctly caught the false merges, but also wrongly rejected a confirmed-true match (two differently-worded mentions of the same real USCIS immigration case) - judging from bare name strings alone is too thin evidence either way. Fixed by fetching a real content snippet (email body or calendar description) per topic name as actual evidence.
  3. *Verification batched across all candidate pairs in one call* → cross-contamination between judgments: the identical prompt, tested on the Immigration pair ALONE, correctly confirmed it; batched with 36 other pairs in one call, that exact pair was wrongly rejected again, and a different, genuinely wrong pair was wrongly confirmed instead. Fixed by isolating each candidate pair into its own call - more calls, but no shared context to contaminate the judgment.
  4. *Isolated calls, but no defense against thin evidence* → two pairs got confirmed on identical or generic-placeholder snippets (e.g. both sides reading only "Discussion: Sales") that carry no real distinguishing information - the model defaulted to confirming rather than refusing when it couldn't actually tell the two apart. Fixed with two deterministic pre-checks, applied before ever calling the LLM: reject outright if both snippets are identical, or if either snippet is a bare, generic placeholder.
  Final verified state on real data: 2 confirmed alias groups, both independently cross-checked as genuinely correct; every previously-wrong pair (including the original "Project Atlas"/"Project Management" case) now correctly rejected.
  Wired into the LIVE retrieval path only, per the same "never answer from a structured table, but you can use it to find the right real content" line drawn above: `RetrieveByKeyword` now expands each search keyword to any other name confirmed to be the same real subject before searching graph content (`expand_keywords_with_aliases`, `helpers.py`) - confirmed live, a question about "the immigration filing" now also finds the calendar episode filed under "Immigration Case Review," whose own text never contains the phrase "immigration filing" at all. The alias table is never read as an answer source itself, only ever to widen what retrieval is willing to match.

**Shipment/Commitment status staleness, fixed (2026-10) - the second Instinct-inspired fix:** rather than trusting graphiti_core's own attribute re-extraction to notice and correctly apply a status change across episodes (confirmed unreliable - see the earlier, now-resolved entry above), a new patch (`wi_consumers/wi_rag/graph/status_history_patches.py`, composing with `dedup_patches.py`'s own `add_episode` wrapper) reads the literal episode text directly after each episode completes, and if a different, more-advanced status value for that entity type is literally present, writes it as the new current value plus an explicit dated `status_history` entry - a dated correction instead of a silent attribute overwrite, the same principle Instinct's own architecture uses for any fact that changes. `status_history` is written as a bare top-level node property, not inside `node.attributes`, for the same reason `dedup_patches.py`'s `resolution_confidence` flag is (§3.4) - an undeclared attributes key gets silently wiped by the node's own later full-property-replacement save. Confirmed live with a fresh shipped-then-delivered test: status correctly advanced to `"delivered"`, with a correctly dated history entry. Forward-looking only, same as the entity-resolution backfill - does not retroactively fix a status already stuck stale from before this patch existed.

**Lessons reviewed from Supermemory's own docs/blog (2026-10), after the Instinct review above - one taken as a concrete recommendation, one explicitly rejected:**
- *Recommended, not yet built:* ongoing confidence reweighting. Supermemory's own architecture continuously reweights old facts' confidence "in light of everything that's come in since they were written," rather than deciding confidence once and freezing it. This project's `resolution_confidence` flag (§3.4) is set once at merge time and never revisited - a name-only merge that's been consistently, uncontradicted-ly referenced many times since is probably fine, but nothing currently upgrades it, and nothing downgrades a corroborated merge if later evidence turns out inconsistent.
- *Explicitly rejected:* automatic forgetting/decay of old facts. Supermemory's system actively removes contradicted facts and decays old memories over time - the direct opposite of this project's own explicit production-grade bar (duplicate data is fine, losing or inconsistent data is not) and its bi-temporal, nothing-ever-deleted design. Noted as a deliberate non-adoption, not an oversight.

---

## 10. Known Issues / Open Gaps, Ranked

1. **Counting/ranking/comparing accuracy is no longer guaranteed, by deliberate design (2026-10).** With the structured-query layer removed (§7-9), questions like "how many people emailed me about X" go through free-text synthesis alone, and the exact failure mode that layer was built to prevent has returned, confirmed live: "Robert Murphy is about Personal Finance" (not a real sentence; a person loosely associated with a topic, not a verified count). Accepted deliberately - this user's real usage doesn't lean on counting accuracy - but this is the single biggest behavioral change in this document and the thing most likely to surprise anyone who doesn't know the tradeoff was intentional. The `finance` domain's own dead-ledger problem (`financial_transactions` has had no writer since `step01b_extract_financial_transaction.py` was removed) is now moot either way, since nothing routes there anymore.
2. **Topic canonicalization: the alias-based fix (§9) closes the write-time risk, but the clustering itself is still narrow.** `normalize_topic_names.py` only confirmed 2 genuine alias groups out of 96 real topic names on this test tenant, after four rounds of real reliability bugs found and fixed (batched-call contamination, thin/identical-evidence false positives) - correctly conservative per the "duplicate ok, incorrect never" bar, but likely still missing real aliases a looser process would have caught had it also been safe. The original write-time grounding approach (which caused a "Reykjavik offsite" to twice snap onto an unrelated existing name) has been fully reverted, not just mitigated.
3. **Event over-merging is diagnosed but not fixed.** Seven genuinely distinct meetings sharing a generic title collapsed into one node (§3.4, Stage 4) — unlike the Person-fragmentation case, this is the opposite failure (too much merging, not too little), and the backfill mechanism built for Person (§3.4, Stage 5) deliberately does not apply: there's nothing for a Cypher merge to do about an event that needs to be *split back apart*, since the original per-episode identity isn't preserved once merged. Needs corrected resolution logic at ingestion time, confirmed via re-ingestion, not a backfill.
4. **Entity-resolution confidence is set once and never revisited (2026-10, from reviewing Supermemory's own architecture - see §9).** `resolution_confidence` (`name_only`/`corroborated`) is written at merge time and nothing currently reweights it later as more (or contradicting) evidence accumulates - recommended, not yet built.
5. **No second real connector beyond Gmail and Calendar has been exercised.** Calendar is a real, working connector (not a stub) — confirmed live via deliberate cross-source conflict testing (§3.4 Stage 5, §9) — but nothing beyond these two has ever been tried; the registry pattern itself remains unexercised for a third source shape.
6. **Cross-source conflict resolution is real but ad hoc, not a general mechanism.** The calendar-topic-attribution fix (§9) and the alias-based retrieval expansion (§9) both make a specific class of cross-source disagreement visible and findable. There is still no general mechanism for reconciling two sources disagreeing about an arbitrary structured *fact* (e.g. a different job title from a calendar invite signature vs. an email signature) — `current_state` edge invalidation handles one source updating itself over time, not two sources disagreeing about the same moment.
7. **No observability on retrieval, synthesis, or entity-resolution failure rate.** Nothing currently measures, in production, how often a grounding check fires, how often a merge gets flagged `name_only`, or how often free-text retrieval misses real content - all current confidence comes from manual, ad hoc test batteries, not live monitoring.
8. **External infra flakiness** (the hosted Neo4j instance) has caused real, transient connection failures during testing, unrelated to any code in this project — not something a code fix addresses, but worth monitoring in production (e.g., alerting on repeated `SessionExpired` errors).
9. **No expertise/"what does this person know" inference layer** — confirmed via prior-art research (`docs/research/research_notes/Personal context graph prior art - overview.md`) to be genuinely uncontested white space, not a gap specific to this project.

---

## 11. Production-Readiness for Multi-Source Ingestion

**Correction (2026-10):** an earlier version of this document overstated this gap, stating only Gmail was implemented. Calendar is a real, working second connector (`CalendarConnector`/`CalendarProcessor`/`CalendarEvent` — not a stub), with real production data for another user; it simply hadn't been exercised for this project's own test account until deliberate cross-source testing (§3.4 Stage 5, §9) was run specifically to find conflicts. WhatsApp is outbound-only (not a real second *source* of inbound data); Slack doesn't exist in this codebase at all.

**What a real second source already requires, confirmed by what Calendar actually does:**
- A `processor` + `persist_fn` pair registered in `ConnectorRegistry`, matching Gmail's pattern (Calendar already does this).
- Its own dedicated topic/category extraction via the `TopicLink` ledger (`step01c_extract_topics.py` already runs for both `gmail` and `calendar`) — given §3.2's confirmed unreliability of graph-side extraction alone for aggregation, this was the right call, not a one-off special case. What was *missing* until this round of fixes was the query side actually reading the calendar-side ledger rows (§9) — a reminder that "the ledger has the data" and "every query path actually uses it" are two different claims, worth checking separately for each new source.
- Explicit handling for cross-source identity resolution: does a calendar attendee's name resolve to the same Person node as that person's email address? This is now addressed for Person/Event (and extended to Organization/Transaction/Shipment) via the corroboration mechanism in §3.4 Stage 4-5 — confirmed, via deliberate testing, to still require the force-merge/flagging/backfill layers on top of plain LLM judgment to actually hold up.

**Cross-source conflict resolution** is partially addressed (see §10.3, §10.5) — a topic-level disagreement between two sources is now visible in query output (§9), which closes the most acute version of the gap this document originally flagged as the single largest design issue. General structured-fact conflict resolution (not topic-specific) remains open.

**Observability gaps:** no metrics today on classification accuracy, retrieval recall, or synthesis failure rate in anything resembling production traffic — all validation to date has been manual test batteries run on demand, which is thorough for what's been tested but not continuous.

**Cost/latency considerations:** every self-consistency mechanism (§7.1, §7.2) multiplies LLM calls — 3x for the main classifier, up to 2x more per unresolved keyword for the verification pass. These are small, fast calls, so the absolute cost is modest, but it compounds: a worst-case question (several unmatched keywords) could trigger 5+ LLM calls before a single user-facing answer is produced.

---

## 12. Configuration Reference — What's Tunable Today

All in `wi_super_root/config/__init__.py`'s `QueryConfig` unless noted:

| Setting | Default | Controls |
|---|---|---|
| `classify_structured_samples` | 3 | Self-consistency sample count for the main classifier |
| `resolve_keyword_category_samples` | 2 | Self-consistency sample count for the keyword-verification pass |
| `resolve_keyword_category_max_tokens` | 20 | Output budget for the verification call |
| `max_facts_in_reply` | 20 | Cap on facts/entities/messages fed into one free-text synthesis call |
| `llm_temperature` | 0.0 | Sampling temperature for every LLM call in the query path |
| `synthesize_max_attempts` | 4 | Retries before a genuine NOT_FOUND verdict |
| `classify_structured_max_tokens` | 120 | Output budget for the main classifier |

In `wi_consumers/wi_rag/graph/ontology.py`: `EDGE_TYPE_MAP`, `EDGE_INVALIDATION_MODE`, `ENTITY_TIERS`/`EDGE_TIERS`, and `CUSTOM_EXTRACTION_INSTRUCTIONS` are all plain Python dicts/strings — extending the ontology (a new entity or edge type) means adding an entry to each of these, not a schema migration.

---

## 13. How To Improve It Further — Prioritized

**1. Close the observability gap (§10, item 5) before adding more features.** Nothing today measures, in real usage, how often the classifier gets a plan wrong. Every fix this session was found through manual, ad hoc test batteries — valuable, but they only prove "the cases I thought to test work now," not "the system is reliable in general." A cheap first step: log every `ClassifyStructuredIntent` plan alongside the question, and periodically sample-review a handful for correctness — this alone would surface new paraphrase gaps (like §7.2's) without needing to guess what to test next.

**2. Design cross-source conflict resolution before building a second connector.** This is the single largest actual gap relative to "production ready for multiple sources" (see §11). Right now, `current_state` edge invalidation handles one source correcting *itself* over time (a new `EMPLOYED_BY` fact replacing an old one from the same source). It has no concept of two different sources disagreeing about the same real-world fact at the same time (a calendar invite's listed title vs. an email signature's job title). Worth deciding explicitly: does the most-recently-ingested source win, does a source get a trust ranking, or does a genuine conflict get surfaced rather than silently resolved?

**3. Extend the dedup corroboration fix (§3.4) to Organization, not just Person/Event.** The same "exact name match merges immediately, zero LLM involvement" fast path still runs unmodified for every other entity type. Organizations are usually safer (company names collide less than human names), but this hasn't actually been tested the way Person/Event were — it's an assumption, not a verified finding.

**4. Give the keyword-verification pass (§7.2) the same measurement rigor as the main classifier got.** It currently runs 2 self-consistency samples as a reasonable starting default, not a measured-sufficient number the way the main classifier's 3 samples were informed by a direct ~7%-per-sample measurement. Worth running the same kind of direct measurement (sample many times, check the real success rate) before assuming 2 is enough for every category paraphrase, not just the 8 tested so far.

**5. Add a lightweight "does this answer actually match the question's own words" check to the free-text synthesis path.** The structured domains (§8) are now well-guarded against wrong numbers; free-text synthesis still has fewer safety nets — a question about "the most recent" email can still retrieve and summarize an older one if retrieval ranking doesn't prioritize recency (confirmed in testing: a vague "what did they say about the kitchen" surfaced an earlier, less-complete fact than a more specific version of the same question).

**6. Build the expertise-inference layer deliberately, or explicitly decide not to.** Confirmed via prior-art research (§10, item 8) to be genuinely unclaimed territory — no existing open-source or commercial system does this well. That makes it either the best differentiation opportunity available, or a scope decision to consciously defer; either way, worth deciding on purpose rather than by default.

**7. Revisit whether Graphiti's own graph-side `Topic.category` should be written at all**, now that the TopicLink ledger (§4) is the trusted source everywhere it matters. Right now both exist, can disagree (§3.2, §4), and the fix applied this session was to stop *reading* the graph-side value for category matching in the `people` domain specifically — but it's still being *written*, and nothing stops another code path from trusting it later the same way `people.py` used to. Either stop writing it, or make every reader consistently ignore it the same way.
