# The AI/ML Stack: What's Used Where, and What to Use Instead

A full inventory of every LLM call, every embedding, every similarity
calculation, and every search/ranking algorithm in the live system (the 5
deployed services: `wi_web_service`, `wi_connectors`, `wi_super_root`,
`wi_common`, `llm_gateway`) - plus concrete recommendations for each.
`applications/wi_agent` is excluded - it's a separate, older prototype, not
one of the live services.

## The six techniques behind "hybrid search"

When someone asks "how does the search work," there are really **six**
distinct techniques involved, only three of which are LLM/embeddings/cosine
similarity. The other three are plain algorithms with no AI in them at all:

| # | Technique | What it is | AI/ML? |
|---|---|---|---|
| 1 | **BM25 (keyword search)** | Classic word-frequency ranking - like a smart Ctrl+F. Runs natively inside Neo4j's full-text index. | No - pure statistics |
| 2 | **Embeddings + cosine similarity** | Text converted to number-vectors that capture meaning; two vectors close together mean similar meaning, regardless of shared words | Yes |
| 3 | **BFS (breadth-first graph traversal)** | Once a few relevant nodes are found, walk to their direct neighbors in the graph - only possible because the data is a graph, not a table | No - pure graph algorithm |
| 4 | **Cross-encoder reranking** | An LLM reads the question next to each shortlisted candidate and scores true relevance | Yes |
| 5 | **Leiden algorithm (community detection)** | Groups tightly-connected graph nodes into clusters (used to build "Communities") | No - pure graph-clustering algorithm |
| 6 | **LLM community summarization** | Once Leiden groups nodes, an LLM writes a plain-language summary of what the cluster is about | Yes |

Techniques 1, 2, and 3 run together on every single search
(`COMBINED_HYBRID_SEARCH_CROSS_ENCODER`, in
`wi_consumers/wi_rag/graph/service.py::search()`), then 4 reranks the merged
results. 5 and 6 run separately, on a schedule, to build/maintain
Communities (see `wi_connectors/README.md`).

---

## 1. LLM (text generation) - every call site

Every call below goes through the same `get_default_client()`
(`llm_gateway/clients/llm_client.py`) - one client used for jobs with very
different needs, from "output one word" to "write the final answer."

| Where | What it does | Task size | Currently | Recommended | Why |
|---|---|---|---|---|---|
| `wi_consumers/wi_rag/graph/llm_adapter.py` (Graphiti's own extraction) | Reads raw email/event text, extracts entities+edges into the 16-type ontology as structured JSON | **Large** - the most important call in the system | `claude-opus-5` (`LLM_GATEWAY_MODEL`) | A strong model with reliable structured/JSON output - Claude Sonnet or Opus, or GPT-4o | Extraction quality is capped by this call. Graphiti's own docs warn smaller/weaker models fail to reliably honor structured output - not a place to cut cost. |
| `wi_consumers/wi_rag/graph/reranker.py` (cross-encoder reranking) | Scores 0-10 how relevant each candidate fact is to the question | Small, but runs on every query, on a whole shortlist at once | Same big chat model, hand-prompted to output scores | **`BGERerankerClient`** (bundled with `graphiti-core`, runs locally via `sentence-transformers`, zero API cost/latency) or `OpenAIRerankerClient` | Real cross-encoder rerankers are purpose-built for exactly this job and are far cheaper/faster than asking a general chat model to play reranker via a hand-written prompt. **Highest-leverage single change in this list.** |
| `wi_super_root/query/helpers.py::synthesize_grounded_answer` | Writes the actual WhatsApp reply from retrieved context | Large - the most nuanced prompt in the codebase (`prompts.py`) | `claude-opus-5` | Keep a strong model - Sonnet is a reasonable cost/quality step down if desired | This is the answer the user actually reads. |
| `...::classify_message` | One-word classification: personal question / general question / write action / unclear | Tiny | Same big model | Small/fast model - Haiku, or GPT-4o-mini | Single-word output, no reasoning depth needed. |
| `...::extract_topic_keywords` | Pulls named things out of the question | Tiny | Same big model | Small/fast model | Same reasoning. |
| `...::extract_relevant_entity_types` | Guesses which of the 16 categories the question is about | Tiny | Same big model | Small/fast model | Same. |
| `...::extract_date_range` | Resolves "last week" etc. into real dates | Tiny-medium (needs correct date arithmetic) | Same big model | Small/fast model - verify date math holds up before downgrading | Simple but easy to get subtly wrong. |
| `...::answer_from_general_knowledge` | Answers non-personal questions ("capital of France") | Small-medium | Same big model | Small/fast model | General trivia doesn't need the best model. |
| `wi_connectors/processors/gmail.py::_clean_content` | Strips email boilerplate while preserving every fact exactly | Medium (precision-sensitive - must never reword a fact) | Same big model | Small/fast model, but test it first | Has a strict "never reword" requirement - verify before downgrading. |
| `wi_connectors/main.py` `/graph/ontology-gaps/suggest` | Occasional, human-triggered clustering of "misc" items into candidate category names | Small, infrequent | Same big model | Doesn't matter - runs rarely, on a button click | Not worth optimizing. |

**Pattern:** one expensive model currently handles everything from "classify
into 4 buckets" to "write the final answer." Splitting into a **small/fast
tier** (classification, keyword/date/type extraction) and a **large tier**
(graph extraction, final synthesis) would cut cost and latency with no real
quality loss on the small-tier calls - this is a config change
(`LLM_GATEWAY_MODEL` is already read per-process), not a rebuild.

---

## 2. Embeddings - every call site

| Where | What it embeds | Currently | Recommended |
|---|---|---|---|
| `wi_consumers/wi_rag/graph/embedder_adapter.py` | Every new entity/edge/episode, automatically, whenever `add_episode` runs | OpenAI `text-embedding-3-small` (if `OPENAI_API_KEY` set) - else a non-semantic hash fallback | Fine as a default. `text-embedding-3-large` is the direct upgrade path on the same API shape if quality needs a boost. |
| Same adapter, at query time | The user's question, so it can be compared against stored embeddings | Same | Must match the ingestion-time model exactly, or similarity scores become meaningless - keep these in lockstep. |
| `wi_consumers/wi_rag/graph/service.py::_filter_by_relevance` (the `search_by_keyword` fast-path) | Question + candidate facts/entities/episodes, for a manual relevance cutoff | Same `get_embeddings()` | No change needed - correctly reuses the same embedder. |

**Known gap:** Anthropic has no embeddings API. If `ANTHROPIC_API_KEY` is set
without `OPENAI_API_KEY`, embeddings silently fall back to a non-semantic
hash function (`feature_hash_embedding`) - breaking the "meaning matching"
half of hybrid search with no error raised. **Best fit for an Anthropic-first
stack:** [Voyage AI](https://www.voyageai.com) - Anthropic's own recommended
embeddings partner, and `graphiti_core.embedder.voyage` is already bundled
and importable, so this would be a small adapter swap, not new
infrastructure. (Not touched in this pass - this is the same open item
flagged before, left for whenever the Anthropic-only backend work happens.)

---

## 3. Cosine similarity - every call site

| Where | Compares what | Currently |
|---|---|---|
| Graphiti's own internal hybrid search (`COMBINED_HYBRID_SEARCH_CROSS_ENCODER`, via `GraphService.search()`) | Question embedding vs. every stored node/edge/episode embedding | Neo4j's native `vector.similarity.cosine()` - runs inside the database. This is the main-path usage. |
| `wi_consumers/wi_rag/graph/service.py::_cosine_similarity()` (hand-written Python) | Same idea, scoped to the `search_by_keyword` fast-path's relevance filter (`_filter_by_relevance`) | Plain Python dot-product/norm math - a deliberately separate, narrower path (see `wi_super_root/README.md`'s "fast path" explanation), not a duplicate bug. |

---

## Recommendations, in priority order

1. **Swap the reranker to `BGERerankerClient`.** Real, purpose-built
   cross-encoder, already available in the installed `graphiti-core`
   package - cheaper and faster than prompting a chat LLM to output
   relevance scores.
2. **Split LLM tiers.** Small/fast model for classification and
   keyword/date/type extraction; keep a strong model only for graph
   extraction and final answer synthesis. Pure config change
   (`LLM_GATEWAY_MODEL` per service), no code restructuring needed.
3. **Embeddings: no change needed today** (currently on `OPENAI_API_KEY`) -
   Voyage AI is the natural fill-in if/when the stack moves to
   Anthropic-only.

None of the above have been implemented yet - this file is the reference
for deciding what to act on next.
