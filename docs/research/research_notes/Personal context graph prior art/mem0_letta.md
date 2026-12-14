# Mem0 and Letta/MemGPT as Prior Art for a Graph-Based, Evidence-Provenance Personal Memory System

## Mem0: Is memory vector-only or graph-backed? What is "Mem0-graph" really?

### Takeaway
Mem0's core open-source product is a vector-store-based memory layer with an LLM-driven ADD/UPDATE/DELETE/NOOP consolidation loop; true graph memory (entity/relationship extraction into a graph) was pulled out of the open-source SDK and is now a Platform-only (paid, hosted) feature, and even that graph feature does not do real cross-source entity resolution — it is closer to entity-aware retrieval than a resolved identity graph.

### Cited Findings
- Mem0's published architecture (arXiv paper) is a two-phase pipeline: an **extraction phase** where an LLM extracts candidate facts from a conversation summary + recent message window, and an **update phase** where each candidate fact is compared via vector similarity against existing memories and an LLM function-call classifies it as ADD / UPDATE / DELETE / NOOP. — [Mem0: Building Production-Ready AI Agents with Scalable Long-Term Memory (arXiv 2504.19413)](https://arxiv.org/html/2504.19413v1)
- The graph variant, called Mem0^g in the paper, represents memory as a directed labeled graph G=(V,E,L): nodes are entities (people, locations, objects) with types/embeddings/metadata, edges are relationship triplets (source, relation, destination); it uses a two-stage LLM pipeline (entity extraction, then relationship generation) and a "conflict detection mechanism" that flags potentially conflicting existing relationships when new info arrives, resolved by an LLM update resolver. Neo4j is the underlying graph database in the paper's implementation. — [Mem0 arXiv paper](https://arxiv.org/html/2504.19413v1); [Dwarves Memo breakdown of Mem0/Mem0g](https://memo.d.foundation/breakdown/mem0)
- Mem0's own current documentation states plainly: **"Graph memory is removed from the open-source SDK. It is not being replaced by an OSS equivalent: graph memory is a Mem0 Platform feature, built in and always on, with no external graph database required."** The OSS SDK's `relations` field (previously populated by an external graph store) is no longer returned. The OSS product now instead ships a "hybrid retrieval system combining semantic search, BM25 keyword matching, and entity-aware scoring." — [Mem0 docs: Choose Vector vs Graph Memory](https://docs.mem0.ai/cookbooks/essentials/choosing-memory-architecture-vector-vs-graph)
- An independent comparison article states that in Mem0 v3, the OSS graph layer was replaced by **entity linking via spaCy** (not an LLM), storing results in parallel vector collections with "hub-and-spoke" linking rather than a queryable relationship graph; it contrasts this explicitly with Graphiti, which is "built entirely around the graph" with typed nodes/edges. — [Agent Memory Systems and Knowledge Graphs: Letta, Mem0, Graphiti (codepointer.dev)](https://codepointer.dev/p/agent-memory-systems-and-knowledge)
- Mem0's paid Pro tier ($249/month at time of review) is described as including "a knowledge graph that extracts entities and relationships, enabling multi-hop queries," while free/standard tiers rely solely on semantic similarity. — [vectorize.io: Mem0 vs Letta (MemGPT)](https://vectorize.io/articles/mem0-vs-letta)

### Inferences
- There is a real discrepancy between the academic paper's description of Mem0^g (LLM-based entity/relation extraction into Neo4j) and the current shipped product (OSS graph removed; replaced by spaCy-based entity-aware retrieval; real graph reasoning gated behind the paid Platform tier). The paper describes an offering that, as of current docs, no longer exists in that form in open source — treat the paper as describing an earlier/research architecture, not the current OSS default.
- Because OSS Mem0's entity handling now runs through spaCy NER rather than an LLM or a resolved graph, it is unlikely to perform genuine identity resolution (e.g., disambiguating "John" the coworker from "John" the brother) — it is lightweight entity tagging for retrieval boosting, not a resolved entity graph.

### Gaps
- No primary technical documentation was found describing exactly how the current Mem0 Platform graph memory feature does entity resolution/disambiguation (e.g., whether it merges same-named entities using any identity signal like email, or purely by string/embedding similarity). This is a meaningful open question for the comparison since it bears directly on the "Graphiti name-merge" issue known in our own system.

## Mem0: Fact extraction, updating, and handling of contradictory/updated facts

### Takeaway
Mem0 has a documented, explicit mechanism for handling updated/contradictory facts: an LLM classifies each new candidate fact against retrieved similar memories as ADD/UPDATE/DELETE/NOOP, and the graph variant adds a conflict-detection step for relationship triplets — but this is a memory-level overwrite/delete model, not a claims-with-provenance model that preserves prior states.

### Cited Findings
- "For each candidate fact, a dense embedding is computed and semantically similar memories are retrieved via a vector database using cosine similarity. An LLM then classifies the operation over the retrieved neighborhood as one of ADD / UPDATE / DELETE / NOOP, which is executed on the persistent memory store." DELETE is specifically defined as "removal of memories contradicted by new information." — [Mem0 arXiv paper](https://arxiv.org/html/2504.19413v1)
- For the graph variant, "a conflict detection mechanism ... identifies potentially conflicting existing relationships when new information arrives, and an LLM-based update resolver determines if certain relationships should be obsolete." — [Mem0 arXiv paper](https://arxiv.org/html/2504.19413v1)
- An independent comparison states plainly that Mem0 "simply replaces vectorized memories with no contradiction detection mechanism" and that Letta/Mem0 "overwrite facts without recording prior states," contrasted with Graphiti, which stamps contradicted edges invalid instead of deleting them, preserving bi-temporal history (valid time vs. transaction time). — [Agent Memory Systems and Knowledge Graphs (codepointer.dev)](https://codepointer.dev/p/agent-memory-systems-and-knowledge)

### Inferences
- There is a direct tension between the Mem0 paper (which documents an explicit conflict-detection step) and the independent comparison article (which says Mem0 has no contradiction detection and overwrites/deletes without history). The most likely reconciliation: the paper's conflict-detection logic applies specifically to the graph variant (Mem0^g) as originally researched, while the current OSS product — which no longer ships the graph layer — has no such mechanism, and even the paper's DELETE operation is a hard delete rather than an invalidation-with-history model. Either way, no version of Mem0 was found to preserve prior fact states/versions the way a bi-temporal graph does.
- Mem0's model is "collapse memory to current best state" rather than "accumulate a claims ledger with confidence and provenance" — it resolves contradictions by picking a winner and discarding/overwriting the loser, not by tracking competing claims over time.

### Gaps
- No source found describing whether Mem0 retains any audit trail, deleted-memory log, or timestamped history of what a memory used to say before an UPDATE/DELETE overwrote it — this is material to a provenance/evidence comparison and unresolved from public docs found so far.

## Mem0: Entity resolution / identity linking across sources

### Takeaway
There is no evidence Mem0 (OSS or Platform) performs true identity linking/entity resolution across sources with disambiguating identity signals (e.g., email); at best it does lightweight entity tagging (spaCy NER in OSS) or LLM-based entity/relationship extraction gated behind the paid Platform tier, with no documented deduplication-by-identity mechanism.

### Cited Findings
- Mem0 v3 OSS uses spaCy for entity extraction/linking rather than an LLM, storing entities in "parallel vector collections with hub-and-spoke linking" — described as materially different from, and less structured than, a resolved knowledge graph. — [Agent Memory Systems and Knowledge Graphs (codepointer.dev)](https://codepointer.dev/p/agent-memory-systems-and-knowledge)
- The Mem0 arXiv paper's graph variant nodes include "types, embeddings, and metadata" but the paper and secondary breakdown do not describe any explicit identity-resolution/deduplication step (e.g., merging two nodes referring to the same real-world person using anything beyond embedding similarity). — [Mem0 arXiv paper](https://arxiv.org/html/2504.19413v1); [Dwarves Memo breakdown](https://memo.d.foundation/breakdown/mem0)
- Memory in Mem0 is fundamentally organized per-user (via `user_id`) with optional `agent_id`/`session_id` scoping — the product framing throughout is "memory for a given user across sessions," not "resolve entities across many different people's/sources' accounts into one shared identity graph." — [Mem0 GitHub](https://github.com/mem0ai/mem0)

### Inferences
- Mem0's entity handling, in both its OSS and (from available descriptions) Platform forms, is scoped to improving retrieval relevance for a single end-user's memory pool, not to resolving identities of third-party people/entities mentioned in that memory (e.g., distinguishing two different real people who happen to share a name) — this is a different problem from what a personal-context relationship graph needs to solve.

### Gaps
- Could not find primary documentation on Mem0 Platform's graph-memory internals (it's a closed/hosted feature); the specific entity resolution logic behind the paid tier is not publicly documented in the sources found. Any claim about it doing "real" entity resolution should be treated as unconfirmed.

## Mem0: Production maturity — real usage, customers, benchmarks, activity

### Takeaway
Mem0 is a well-funded, actively maintained, widely-adopted open-source project with real production customers and integrations, not an early-stage research toy — but its published benchmark numbers come primarily from its own paper/blog rather than fully independent third-party evaluation.

### Cited Findings
- Mem0 raised $24M total across a $3.9M seed (led by Kindred Ventures) and a $20M Series A (led by Basis Set Ventures, with Peak XV Partners, GitHub Fund, and Y Combinator participating), announced October 2025. — [PR Newswire: Mem0 Raises $24M Series A](https://www.prnewswire.com/news-releases/mem0-raises-24m-series-a-to-build-memory-layer-for-ai-agents-302597157.html); [Mem0 Series A announcement](https://mem0.ai/series-a)
- Mem0's GitHub repo (mem0ai/mem0) has on the order of 41,000+ stars as of October 2025 reporting, with some later sources citing ~66k. — [search aggregation citing GitHub star counts](https://github.com/mem0ai/mem0)
- Reported usage: "Thousands of teams, from startups to Fortune 500 companies, now use Mem0 in production"; "100,000+ developers" per a State of AI Agent Memory 2026 report; frameworks including CrewAI, Flowise, and Langflow integrate it natively; AWS reportedly chose Mem0 as the memory provider for its Agent SDK. API call volume reportedly grew from 35M calls/quarter (Q1 2025) to 186M calls/quarter (Q3 2025), with 14M+ downloads. — [PR Newswire](https://www.prnewswire.com/news-releases/mem0-raises-24m-series-a-to-build-memory-layer-for-ai-agents-302597157.html)
- On the LOCOMO benchmark (their own paper), Mem0 reports LLM-as-Judge scores of 67.13 (single-hop) and 51.15 (multi-hop), with the graph variant Mem0^g scoring 58.13 (temporal) and 75.71 (open-domain); Mem0 claims "26% relative improvement... over OpenAI['s memory feature]," 91% lower p95 latency, and >90% token-cost savings vs. full-context baselines (full conversation ≈26k tokens vs. Mem0 ≈7k tokens vs. Mem0^g ≈14k tokens vs. a cited competitor Zep at >600k tokens). — [Mem0 arXiv paper](https://arxiv.org/html/2504.19413v1)
- In an independent third-party comparison, Mem0 is cited as achieving 49.0% on the LongMemEval benchmark; Letta has not published LongMemEval results, limiting direct comparability. — [vectorize.io: Mem0 vs Letta](https://vectorize.io/articles/mem0-vs-letta)

### Inferences
- Mem0 is clearly a real, commercially-backed, actively-growing production system (funding, named enterprise-scale usage, high API volume) — not early-stage or hobbyist. However, its headline benchmark numbers (LOCOMO, token/latency savings) come from the company's own paper, so should be treated as vendor-reported rather than independently verified; the LongMemEval number is more credibly third-party-sourced.

### Gaps
- No fully independent (non-vendor, non-aggregator) benchmark study comparing Mem0 head-to-head against graph-based systems (e.g., Graphiti/Zep) using a neutral methodology was found within scope of this research pass; comparison articles found (vectorize.io, codepointer.dev) are useful but are third-party blogs, not peer-reviewed evaluations.

---

## Letta/MemGPT: Core MemGPT paper architecture — core/archival/recall memory and virtual context management

### Takeaway
The original MemGPT paper (Packer et al., UC Berkeley, arXiv:2310.08560) proposes an OS-inspired "virtual context management" system: the LLM's fixed context window is treated as scarce physical RAM, and the model self-directs function calls that page information between an always-in-context "core memory," a searchable "recall" store of full conversation history, and a vector-indexed "archival" store for long-term/document knowledge.

### Cited Findings
- The paper's central analogy: "MemGPT borrows the idea of virtual memory that operating system designers perfected decades ago—an OS gives each process the illusion of vast, contiguous memory by transparently paging data between RAM and disk," applied to LLM context: "main context" (RAM, the active prompt window) is paged against "external context" (disk-like persistent storage). — [MemGPT: Towards LLMs as Operating Systems (arXiv 2310.08560)](https://arxiv.org/pdf/2310.08560)
- Three memory tiers: **core memory** (always in-context, holds always-relevant personal/system data — analogous to short-term working memory), **recall memory** (a searchable database of the full past conversation), and **archival memory** (cold, vector-indexed storage for documents and long-term knowledge, searched on demand). — [arXiv 2310.08560](https://arxiv.org/pdf/2310.08560); corroborated by [Letta docs: Archival memory](https://docs.letta.com/guides/agents/archival-memory/)
- Memory edits and retrieval are "entirely self-directed": the model itself issues function calls to move data between tiers, search archival/recall memory, and rewrite core memory — this self-editing-via-function-calls design is described as "the original MemGPT design." — [arXiv 2310.08560](https://arxiv.org/pdf/2310.08560); [Letta blog: Memory Blocks](https://www.letta.com/blog/memory-blocks/)
- The paper evaluates MemGPT on document QA (retrieval/comprehension across stored documents that exceed context limits) and multi-session chat coherence benchmarks; specific score breakdowns were not extracted from the fetched summary but the paper is confirmed to present these as its evaluation domains. — [arXiv 2310.08560](https://arxiv.org/pdf/2310.08560)

### Inferences
- MemGPT/Letta's core design goal is fundamentally about **context-window management under a token budget** (an engineering/systems problem: what to keep in-context vs. page out), not about **modeling relationships between entities** or **tracking evidence for claims**. It is solving a different, narrower problem than a personal-context graph, even though both are called "agent memory."

### Gaps
- Did not extract exact quantitative benchmark scores (e.g., accuracy percentages) from the original paper in this pass — the WebFetch of the PDF returned a qualitative summary rather than full tables; if exact numbers are needed, the paper should be re-fetched directly (arXiv:2310.08560, also mirrored at shishirpatil.github.io/publications/memgpt-2023.pdf).

## Letta/MemGPT: How does this differ from a graph-based approach — entity resolution, relationship modeling, provenance?

### Takeaway
MemGPT/Letta's memory hierarchy has no entity resolution, no relationship modeling, and no provenance/evidence tracking by design — memory "pages" are opaque, agent-edited text blocks, not structured records with typed relationships or source attribution; multiple independent sources converge on this characterization.

### Cited Findings
- "MemGPT treats memory pages as opaque text blocks without relational structure or provenance tracking, which limits the system's ability to understand relationships within stored data." — [search-synthesized finding citing academic characterization work, see also arXiv 2603.07670 "Memory for Autonomous LLM Agents"]
- A characterization study states MemGPT "does not maintain temporal or structural metadata about the stored content," which "prevents the system from reconstructing longer documents in their original form" and hurts tasks requiring structured retrieval. The same study reports MemGPT achieves only ~3% accuracy on multi-hop conflict-resolution scenarios in their benchmark (Table 2), evidence that it cannot adequately track or resolve contradictory/updated facts. — [Evaluating Memory in LLM Agents via Incremental Multi-Turn... (arXiv 2507.05257)](https://arxiv.org/html/2507.05257v1)
- Direct comparison: "Letta uses no graph — memory is organized into tiers (blocks, archival, recall, filesystem) that the agent self-edits as plain text... Letta performs no structured entity resolution — facts exist as editable text blocks... Letta and Mem0 offer no built-in evidence linkage [vs. Graphiti's EpisodicNodes that store the original input each fact was extracted from]... Letta depends entirely on whether the model notices the contradiction and chooses to overwrite [vs. Graphiti closing the old edge instead of deleting it]." — [Agent Memory Systems and Knowledge Graphs: Letta, Mem0, Graphiti (codepointer.dev)](https://codepointer.dev/p/agent-memory-systems-and-knowledge)

### Inferences
- Across every source found (the original paper's own design description, an academic evaluation paper, and an independent technical comparison), the conclusion is consistent and unambiguous: MemGPT/Letta is not a graph system and has no provenance model. Contradiction handling is entirely emergent/best-effort (dependent on the LLM "noticing" a conflict when it happens to re-read a memory block), not a guaranteed, structural mechanism. This is a categorically different (and shallower, for this use case) approach than a graph with bi-temporal edges and evidence nodes.

### Gaps
- None significant — this question is well-answered and corroborated by multiple independent source types (original paper, academic benchmark paper, technical blog comparison).

## Letta/MemGPT: What did Letta (the company) build on top of MemGPT — any graph/relationship features?

### Takeaway
Letta productized the original MemGPT research as a full agent-runtime platform (not just a library) with "core memory blocks" the agent edits via explicit tools, plus archival memory (Postgres/pgvector-backed vector search) and recall/message history — but it remains fundamentally a tiered, paged-memory-buffer system with no native graph engine; any "entity-relationship" capability found is a thin, manually-invoked API layer, not a built-in resolved knowledge graph.

### Cited Findings
- Letta (formerly MemGPT) rebranded/incorporated as Letta Inc. in September 2024, raising a $10M seed at a $70M post-money valuation led by Felicis Ventures, with Founders Fund and Y Combinator participating; co-founders Charles Packer and Sarah Wooders (MemGPT paper authors, UC Berkeley PhD researchers). — [Felicis: Bringing Persistent Memory to AI Agents](https://www.felicis.com/blog/letta); [Letta GitHub](https://github.com/letta-ai/letta)
- Letta's GitHub repo (letta-ai/letta) has roughly 25,000 stars; the earlier MemGPT-named repo had exceeded 13,000+ stars before rebranding. — [search-aggregated GitHub star data](https://github.com/letta-ai/letta)
- Letta's architecture (per its own docs): "Memory blocks (core memory)" are structured, always-in-context sections the agent edits directly using dedicated tools (`memory_replace`, `memory_insert`, `memory_rethink`); "Archival memory" is a semantically searchable store — "Each agent has a core memory plus an archival-memory store backed by PostgreSQL and pgvector; passages are inserted into archival memory via embedding, and retrieved by vector similarity." Agents generally cannot modify/delete archival memories themselves (developers can via SDK). — [Letta docs: Memory blocks](https://docs.letta.com/guides/agents/memory-blocks/); [Letta docs: Archival memory](https://docs.letta.com/guides/agents/archival-memory/); [Letta blog: Memory Blocks](https://www.letta.com/blog/memory-blocks/)
- One source describes an entity-relationship capability: "Letta does support entity-relationship memory, but ... you must explicitly call `client.memory.add_relationship(agent_id, entity_id, relationship)` or use the memory manager API — passive conversation storage does not persist facts across sessions. Additionally, Letta's memory manager requires entities to be created first before relationships can be added." — [theneuralbase.com: Entity-relationship memory](https://theneuralbase.com/letta/learn/beginner/entity-relationship-memory/)
- A direct comparison summarizes Letta's positioning as "a complete runtime environment where agents don't just use Letta for memory; they run inside Letta," contrasted with Mem0 as "a memory service with a simple API" usable inside other frameworks (LangChain, CrewAI, etc.). — [vectorize.io: Mem0 vs Letta](https://vectorize.io/articles/mem0-vs-letta)

### Inferences
- The `add_relationship` API found in one source appears to be a manual, developer-invoked convenience method for tagging relationships, not an automatic entity-resolution/graph-construction pipeline (there is no LLM- or embedding-driven relationship extraction described, no graph database backing it, and no evidence it does deduplication or conflict handling across relationships). This is materially different from an automatic, LLM/algorithmic entity-extraction graph like Mem0^g's design or Graphiti's model — treat this as the weakest/least-verified claim in this research pass and confirm against Letta's official docs/changelog before relying on it, since it did not appear in Letta's own primary docs (docs.letta.com) that were directly fetched.
- Letta's core value proposition remains "agent runtime with agent-controlled, tiered context," not "structured knowledge store." Even where light entity/relationship tooling exists, it is opt-in and manual rather than an automatic pipeline that ingests text and produces a resolved graph.

### Gaps
- Could not independently verify the `add_relationship` / entity-relationship memory manager API against Letta's own primary documentation (docs.letta.com) — the only source found describing it is a third-party tutorial site (theneuralbase.com), not letta.com or letta-ai/letta's official docs/changelog. This claim should be treated as unconfirmed/lower-confidence and flagged as such to the report writer.
- Did not find a Letta blog post or changelog entry announcing graph-database integration (e.g., Neo4j) as a first-party Letta feature; all available evidence points to Letta remaining Postgres/pgvector-based with no native graph engine.

## Letta/MemGPT: Documented limitations/criticism for structured personal/relationship data

### Takeaway
Multiple independent academic and technical sources document that the MemGPT/Letta paged-memory approach performs poorly on tasks requiring structured, relational, or contradiction-aware retrieval — exactly the kind of tasks a personal/relationship data system needs — because it lacks temporal/structural metadata and has no dedicated conflict-resolution mechanism.

### Cited Findings
- "MemGPT, although adopting a more agentic framework that permits multiple retrieval iterations, does not maintain temporal or structural metadata about the stored content" — cited as a direct cause of poor performance reconstructing structured/long documents and on tasks needing precise retrieval (e.g., needle-in-a-haystack style tasks), since it "depend[s] heavily on embedding-based retrieval mechanisms, which can be insufficient for fine-grained tasks." — [Evaluating Memory in LLM Agents via Incremental Multi-Turn Interactions (arXiv 2507.05257)](https://arxiv.org/html/2507.05257v1)
- The same paper reports MemGPT scored only ~3% accuracy on a multi-hop conflict-resolution evaluation, and states more broadly that "all memory agent methods fail on multi-hop situations," indicating a field-wide (not just MemGPT-specific) weakness in combining multiple pieces of relational information — but MemGPT's near-zero conflict score stands out even within that broader weakness. — [arXiv 2507.05257](https://arxiv.org/html/2507.05257v1)
- "MemGPT's self-editing approach is more adaptive as the agent uses its own reasoning to curate memory, but every memory operation costs inference tokens since the agent has to reason about what to store and how" — a cost/complexity criticism distinct from the accuracy criticism above. — [search-synthesized, corroborated across multiple secondary sources discussing MemGPT cost tradeoffs]

### Inferences
- The documented ~3% multi-hop-conflict accuracy and lack of structural/temporal metadata directly support the framing that MemGPT/Letta solves a shallower problem (context-budget paging) than a personal-context graph needs to solve (resolved entities, typed relationships, contradiction-aware claims with provenance). This is a well-corroborated, not merely inferred, conclusion — it rests on an academic evaluation paper's explicit benchmark numbers, not just architectural reasoning.

### Gaps
- Could not find a source specifically evaluating MemGPT/Letta on relationship/social-graph-style personal data (e.g., "who introduced whom," "who reports to whom") as opposed to general document/conversation QA — the multi-hop conflict numbers above are the closest available proxy but are from a general long-context memory benchmark, not a personal-relationship-data benchmark specifically.

---

## Overall Cross-Cutting Note for the Report Writer

Both Mem0 (open-source default) and Letta/MemGPT are, at their core, **retrieval/buffer systems augmented by LLM heuristics**, not resolved knowledge graphs:
- **Mem0 (OSS)**: vector store + LLM-driven ADD/UPDATE/DELETE/NOOP consolidation, with lightweight spaCy-based entity tagging for retrieval boosting; real graph reasoning (Mem0^g / "graph memory") exists only as a paid Mem0 Platform feature and is not independently documented in technical depth in public sources found.
- **Letta/MemGPT**: OS-inspired paged context management (core/recall/archival memory tiers) with agent-self-edited text blocks; no native graph engine, no automatic entity resolution, no provenance tracking, and contradiction handling is emergent/best-effort rather than structural. One third-party (unverified against Letta's own docs) source claims an opt-in, manually-invoked entity-relationship API exists but with no automatic extraction or resolution behind it.

Neither system was found, in any of the primary or secondary sources reviewed, to implement: (a) automatic cross-source identity resolution using disambiguating signals, (b) claims/evidence provenance nodes linking a fact back to its source utterance, or (c) bi-temporal versioning that preserves prior states of contradicted facts. All three of those are architectural properties independent evidence (the codepointer.dev comparison) attributes specifically to Graphiti-style graph systems, not to Mem0 or Letta. Both are real, well-funded, actively-used production systems (Mem0: $24M raised, reportedly used by Fortune 500s and 100k+ developers; Letta: $10M raised, ~25k GitHub stars, spun out of the original UC Berkeley MemGPT research) — this is a genuine, credible category of prior art, just one that is solving a shallower/different problem (context-budget management and per-user semantic recall) than longitudinal, evidence-backed entity/relationship graphs.
