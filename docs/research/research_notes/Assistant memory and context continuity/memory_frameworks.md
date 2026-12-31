# Agent memory architectures and frameworks for LLM agents (2025–2026)

Researched 2026-12-30. All pages fetched that day; doc pages change often, so version and date are noted where the source gave them. Values that a source shows only as examples are marked **(example)**, not default.

## MemGPT / Letta: core memory blocks, recall memory, archival memory, context management, summarisation on overflow

### Takeaway
MemGPT (arXiv 2310.08560, v2 Feb 2024) treats the prompt like OS memory. The main context holds system instructions, a fixed-size working context and a FIFO message queue whose first slot is a recursive summary. Everything else lives in recall storage (every message) and archival storage. Overflow is handled by a warning at about 70% of the context and a flush at 100% that evicts about 50%, all given as examples. Letta, the product built on MemGPT, keeps this model. It has labelled, character-limited memory blocks pinned to the system prompt, stores every message in a database so it can still be retrieved after compaction, and runs background "dreaming" (sleep-time) subagents that rewrite memory.

### Cited Findings
- The main context has three parts: (1) system instructions, which are read-only and cover control flow, how to use each memory level and the function definitions; (2) working context, "a fixed-size, read/write block of unstructured text" that can be written only through function calls; (3) a FIFO queue, a rolling message history whose first entry is a recursive summary of evicted messages. — [MemGPT paper (ar5iv)](https://ar5iv.labs.arxiv.org/html/2310.08560)
- Recall storage: the queue manager writes every incoming message and every generated output to it. Evicted messages stay there indefinitely and can be retrieved through function calls. Archival storage is a read/write database for text objects of any length. — [MemGPT paper](https://ar5iv.labs.arxiv.org/html/2310.08560)
- Queue manager thresholds: a memory-pressure warning when prompt tokens exceed the "warning token count (e.g. 70% of the context window)", and a flush at the "flush token count (e.g. 100% of the context window)". A flush evicts "e.g. 50% of the context window" worth of messages. The paper labels all three figures as examples. — [MemGPT paper](https://ar5iv.labs.arxiv.org/html/2310.08560)
- Recursive summary: on a flush, a new summary is generated from the existing summary plus the newly evicted messages, and it takes the first FIFO slot. — [MemGPT paper](https://ar5iv.labs.arxiv.org/html/2310.08560)
- Control flow: the model sets `request_heartbeat=true` to get an immediate follow-up inference, which lets it chain function calls. Without the flag it yields and waits for the next external event (a user message or a scheduled interrupt). — [MemGPT paper](https://ar5iv.labs.arxiv.org/html/2310.08560)
- MemGPT v1 was submitted 12 Oct 2023 and v2 revised 12 Feb 2024. It was evaluated on document analysis and multi-session chat. — [arXiv abstract](https://arxiv.org/abs/2310.08560)
- Letta memory blocks have four fields: `label` (unique id), `description`, `value` and `limit` (size cap in characters). The docs' examples use `limit` 5000 and 4000, and a sample context dump shows `chars_limit=5000`. No default limit is stated. — [Letta memory blocks](https://docs.letta.com/guides/agents/memory-blocks)
- "Letta autogenerates default descriptions" for the `persona` and `human` blocks. Chat apps are advised to create both. Blocks are read-write by default, and `read_only: true` stops the agent from editing a block. "The `description` is the main information used by the agent" to decide how to read and write a block. — [Letta memory blocks](https://docs.letta.com/guides/agents/memory-blocks)
- Shared blocks: one block can be attached to several agents, and every update is visible to all of them. "Setting `value` completely replaces the entire block content", so concurrent writes can overwrite each other. — [Letta memory blocks](https://docs.letta.com/guides/agents/memory-blocks)
- Attached blocks are "in-context (pinned to the system prompt)". The API stores all messages, so "even after a compaction / eviction, an agent's old messages are still retrievable via the API (for developers) and retrieval tools (for agents)." — [Letta context engineering](https://docs.letta.com/guides/agents/context-engineering); [Letta memory overview](https://docs.letta.com/guides/agents/memory)
- Dreaming (Letta's current name for sleep-time agents) uses "background subagents to review recent conversations" and update memory without interrupting active work. It runs "after a set number of completed agent steps" or when the context window is compacted. An optional "Agent reviews before applying" setting has the agent revise proposed updates in a second background conversation. — [Letta sleep-time / dreaming](https://docs.letta.com/guides/agents/architectures/sleeptime)

### Inferences
- The MemGPT pattern maps onto a LangGraph agent like this: memory blocks become a small, always-injected profile; recall storage becomes the Postgres message log, searched with a tool; archival storage becomes a vector store; the FIFO queue with a recursive summary becomes a summarisation node.
- Letta now moves memory writing off the hot path (dreaming every N steps or at compaction), which matches the LangMem background guidance below.

### Gaps
- Letta's current default block `limit`, compaction trigger percentage and kept/evicted fraction were not stated on the pages fetched. The dedicated Compaction and Context-hierarchy pages did not return those details.
- The exact names of the current Letta tools (`conversation_search`, `archival_memory_insert`/`archival_memory_search`) were not confirmed on fetched pages. The sleep-time frequency default (for example `sleeptime_agent_frequency`) was not found.

## Mem0: extraction + update pipeline (ADD/UPDATE/DELETE/NOOP), graph variant, latency and token savings

### Takeaway
Mem0 (arXiv 2504.19413, April 2025) extracts facts with an LLM from a rolling summary, the last 10 messages and the newest message pair. For each candidate fact it retrieves the top 10 similar memories and has the LLM choose ADD, UPDATE, DELETE or NOOP through a tool call. The graph variant Mem0g stores triplets and marks contradicted edges invalid instead of deleting them. On LOCOMO, Mem0 scores about 6 points below full context but has about 92% lower p95 latency and about 93% fewer tokens.

### Cited Findings
- Extraction context: a conversation summary S, refreshed asynchronously; the last m messages before the newest pair, with **m = 10**; and the new pair (m_{t-1}, m_t). An LLM extraction function produces candidate facts from this. — [Mem0 paper](https://arxiv.org/html/2504.19413)
- Update phase: for each candidate fact, the **top s = 10** semantically similar memories are retrieved from a vector DB. The LLM chooses ADD / UPDATE / DELETE / NOOP through a function call, with no separate classifier. — [Mem0 paper](https://arxiv.org/html/2504.19413)
- Mem0g stores memories as a directed labelled graph of triplets (source, relation, destination). An entity extractor finds entities and their types, and a relationship generator derives the triplets. New entities merge into existing nodes when embedding similarity is above a threshold t. Conflict detection flags contradicted relationships, and an LLM update resolver marks them **invalid rather than deleting** them, which preserves temporal reasoning. The graph runs on Neo4j. — [Mem0 paper](https://arxiv.org/html/2504.19413)
- Model: GPT-4o-mini with function calling for both extraction and update. — [Mem0 paper](https://arxiv.org/html/2504.19413)
- LOCOMO J score: Mem0 66.88%, Mem0g 68.44%, full context 72.90%, best RAG about 60.97%. — [Mem0 paper](https://arxiv.org/html/2504.19413)
- p95 total latency: Mem0 1.440 s, Mem0g 2.590 s, full context 17.117 s. The paper reports about 92% and 85% reductions (the abstract says 91% for Mem0). — [Mem0 paper](https://arxiv.org/html/2504.19413)
- Tokens per query: Mem0 about 1,764, Mem0g about 3,616, full context about 26,031. That is about 93% and 86% fewer, computed from Table 2; the abstract says ">90%". — [Mem0 paper](https://arxiv.org/html/2504.19413)

### Inferences
- The two-phase design (extract candidates, then reconcile each against the top-k existing memories with an LLM operation choice) is the standard pattern for conflict resolution in "collection"-style memory.
- Full context still wins on accuracy at LOCOMO scale. The case for memory extraction is cost and latency, plus history that will not fit, not better recall.

### Gaps
- The current Mem0 platform/OSS defaults (for example the `search` limit and the custom fact-extraction prompt hooks) were not fetched. The paper's numbers are the reliable reference. Mem0's numbers are self-reported; Zep has publicly disputed LOCOMO methodology, but this was not verified in this session.

## Zep / Graphiti: temporal knowledge graph, bi-temporal edges, episode ingestion, retrieval

### Takeaway
Zep (arXiv 2501.13956, Jan 2025) builds on Graphiti, a three-tier temporal KG made of episodes, entities/facts and communities. Every fact edge has two timelines: event validity (t_valid/t_invalid) and ingestion time (t′_created/t′_expired). Contradicted edges are invalidated, not deleted. Retrieval combines cosine, BM25 and BFS, followed by a reranker (RRF, MMR, episode-mentions, node distance or cross-encoder) and a constructor that formats facts with their date ranges.

### Cited Findings
- Subgraphs: episode (raw messages, text or JSON), semantic entity (entities and fact edges), and community (clusters with summaries). — [Zep paper](https://arxiv.org/html/2501.13956)
- Bi-temporal model: timeline T, when a fact held (t_valid, t_invalid); timeline T′, when it was ingested or expired in the system (t′_created, t′_expired). — [Zep paper](https://arxiv.org/html/2501.13956)
- Extraction window: the current message plus the previous **n = 4** messages ("For this paper and in Zep's general implementation, n=4"). — [Zep paper](https://arxiv.org/html/2501.13956)
- Edge invalidation: when a new edge contradicts an overlapping existing edge, the old edge's t_invalid is set to the new edge's t_valid, so new information wins. — [Zep paper](https://arxiv.org/html/2501.13956)
- Retrieval f = χ∘ρ∘φ. Search φ uses cosine, Okapi BM25 and breadth-first graph search. Rerankers ρ are RRF, MMR, episode-mentions, node distance and cross-encoder (the most accurate and the most costly). The constructor χ renders facts with date ranges, entity summaries and community summaries. — [Zep paper](https://arxiv.org/html/2501.13956)
- DMR accuracy: Zep 94.8% (gpt-4-turbo) and 98.2% (gpt-4o-mini); MemGPT 93.4%; full conversation 94.4% / 98.0%; session summaries 78.6% / 88.0%. — [Zep paper](https://arxiv.org/html/2501.13956)
- LongMemEval: gpt-4o-mini 55.4% → 63.8%, gpt-4o 60.2% → 71.2%. Latency 31.3 s → 3.20 s and 28.9 s → 2.58 s. Context fell from about 115k to about 1.6k tokens. — [Zep paper](https://arxiv.org/html/2501.13956)
- Top-k inconsistency: the paper says top-10 nodes and edges in one place for DMR and 20 in another. — [Zep paper](https://arxiv.org/html/2501.13956)

### Inferences
- Plain session summaries did clearly worse than either full context or structured retrieval (78.6% vs 94%+ on DMR). A single rolling summary alone loses facts.
- The bi-temporal "invalidate, don't delete" design also answers forgetting: stale facts drop out of current-state retrieval but stay available for history questions.
- Graphiti's dedup/merge step works on names. Project memory (known issue) notes that same-name, different people get merged because the dedup prompt never sees Person.email, so the temporal-KG approach has entity-resolution risk.

### Gaps
- Current Graphiti library defaults (search config recipes, default `num_results`) were not fetched.

## LangGraph / LangMem: short-term memory, long-term store, background memory manager, memory types, hot path vs background

### Takeaway
In LangChain/LangGraph v1, short-term memory is the checkpointed `messages` state (for example `PostgresSaver`). Context is controlled with `@before_model` trimming through `RemoveMessage`, `SummarizationMiddleware` (default `keep=('messages', 20)`, no automatic trigger unless `trigger` is set, `trim_tokens_to_summarize=4000`) and `ContextEditingMiddleware` (default `[ClearToolUsesEdit()]`). LangMem adds `SummarizationNode`/`summarize_messages` with a `RunningSummary`, a memory manager that extracts, updates and consolidates memories into the LangGraph `BaseStore`, and `ReflectionExecutor` for debounced background extraction, recommended at 30–60 min. It frames memory as semantic, episodic and procedural, and spells out the trade-off: writing on the hot path adds latency, while background writing has none but updates are delayed.

### Cited Findings
- Postgres checkpointer: `pip install -U langgraph-checkpoint-postgres "psycopg[binary]"`, then `PostgresSaver.from_conn_string(DB_URI)` and `checkpointer.setup()`, which creates the tables. The checkpointer is passed to the agent as `checkpointer=`. — [LangChain short-term memory](https://docs.langchain.com/oss/python/langchain/short-term-memory)
- Trimming example (`@before_model`): return `None` when `len(messages) <= 3`. Otherwise keep the first message plus the last 3 messages (or 4, to keep pairs aligned), replacing the history with `RemoveMessage(id=REMOVE_ALL_MESSAGES)`. Warning: the resulting history must stay valid for the provider, for example starting with a user message and keeping each tool call with its tool result. — [LangChain short-term memory](https://docs.langchain.com/oss/python/langchain/short-term-memory)
- `RemoveMessage(id=m.id)` deletes one message. It needs a state key with the `add_messages` reducer, which the default `AgentState` has. — [LangChain short-term memory](https://docs.langchain.com/oss/python/langchain/short-term-memory)
- Example: `SummarizationMiddleware(model="gpt-5.4-mini", trigger=("tokens", 4000), keep=("messages", 20))`. — [LangChain short-term memory](https://docs.langchain.com/oss/python/langchain/short-term-memory)
- SummarizationMiddleware defaults: `model` is required; `trigger` has no default, and "If `trigger` is not provided, summarization will not trigger automatically"; `keep` defaults to `('messages', 20)`; `token_counter` "Defaults to character-based counting"; `summary_prompt` uses a built-in template with a `{messages}` placeholder; `trim_tokens_to_summarize` defaults to 4000. — [LangChain built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in)
- ContextEditingMiddleware: `edits` defaults to `[ClearToolUsesEdit()]`, and `token_count_method` defaults to `approximate` (the alternative is `model`). `trigger=100000, keep=3` appears as an example; the ClearToolUsesEdit defaults could not be confirmed from the truncated page. — [LangChain built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in)
- LangMem `SummarizationNode`/`summarize_messages`: `max_tokens` is the "max token budget for the resulting list of messages after summarization" (256 in the examples); `max_tokens_before_summary` is the trigger and "Defaults to `max_tokens`" (256, or 1024 in the ReAct example); `max_summary_tokens` is 128 in the examples. `RunningSummary` lets it "avoid re-summarizing the same messages on every conversation turn", and the new summary overwrites the previous one. Results go into a separate `context` state key and a private `LLMInputState.summarized_messages`. The docs advise keeping the full `messages` history intact and rendering it unmodified in the UI. — [LangMem summarization guide](https://langchain-ai.github.io/langmem/guides/summarization/)
- Memory types: semantic memory is "the essential facts and other information that ground an agent's responses"; episodic memory "preserves successful interactions as learning examples that guide future behavior"; procedural memory "encodes how an agent should behave and respond" (prompt or instruction updates). — [LangMem conceptual guide](https://langchain-ai.github.io/langmem/concepts/conceptual_guide/)
- Hot path ("conscious"): the agent decides what to store and is "easy to implement", but "it adds perceptible latency to user interactions". Background ("subconscious"): it runs after or between calls with no latency impact and "is perfect for ensuring higher recall of extracted information", but updates are delayed. — [LangMem conceptual guide](https://langchain-ai.github.io/langmem/concepts/conceptual_guide/)
- Collections versus profiles. A collection holds individual records that must be reconciled with what is already stored; the risk is lower precision if the system over-extracts and lower recall if it under-extracts. A profile is "a single document that represents the current state", and new information updates that document. Profiles suit quick access to current state; collections suit knowledge gathered over many interactions. — [LangMem conceptual guide](https://langchain-ai.github.io/langmem/concepts/conceptual_guide/)
- The memory manager extracts new memories, updates or removes outdated ones, and consolidates existing ones. Namespaces are hierarchical, for example `("acme_corp", "{user_id}", "code_assistant")`, with template values filled from `RunnableConfig.configurable`. Store access is by key, semantic search or metadata filter. — [LangMem conceptual guide](https://langchain-ai.github.io/langmem/concepts/conceptual_guide/)
- `ReflectionExecutor(manager).submit(messages, after_seconds=delay)` keeps a pending queue per thread and cancels and reschedules the pending task when new messages arrive (debounce). The demo uses 0.5 s, but "In practice would choose longer (30-60 min)". "Local threads terminate between serverless function invocations", so serverless deployments should use the LangGraph Platform remote executor. `create_memory_store_manager(model, namespace=("memories",))` is the extractor. — [LangMem delayed processing](https://langchain-ai.github.io/langmem/guides/delayed_processing/)

### Inferences
- For a LangGraph agent with Postgres checkpoints, the canonical stack is: keep the full checkpointed history; build the model input from a summary plus the last N messages (either SummarizationMiddleware with an explicit `trigger`, or LangMem `SummarizationNode` writing to a separate key); add tool-result clearing; and run debounced background extraction into a namespaced store keyed by user_id.
- The SummarizationMiddleware default is a trap: with no `trigger`, it never summarises.
- Any trimming must keep each tool call with its result and must start on a user message, or provider calls fail. This lines up with the interrupted-turn repair work already in this codebase.

### Gaps
- The ClearToolUsesEdit defaults and the SummarizationMiddleware `summary_prefix` and pair-protection behaviour were not confirmed because the page was truncated. The current `PostgresStore` vector index configuration (dims and embed) was not fetched.

## OpenAI Agents SDK sessions and the Responses API conversation state and compaction

### Takeaway
The current OpenAI cookbook on session memory compares trimming by turns (a turn is a user message plus everything up to the next user message, so tool calls stay with their results) with summarising older turns into a validated structured schema that is injected temporarily. Its advice: "Start with trimming when recent turns usually contain the information you need." The Responses API offers server-side compaction (`context_management` with `compact_threshold`) and a stateless `/responses/compact`, both of which return an opaque, encrypted compaction item.

### Cited Findings
- In the cookbook, a turn starts at a user message and runs to the next user message, which keeps tool calls with their results. The demo uses `keep=2`. If there are `keep` or fewer user messages, everything is kept. — [OpenAI cookbook: session memory](https://developers.openai.com/cookbook/examples/agents_sdk/session_memory)
- Summarisation in the cookbook: older messages go to a separate run with no session, which fills a structured schema (`Case`: `error_code`, `light`, `restarted`, each nullable). The summary is inserted as a temporary assistant message just before the final model call and is not stored in the transcript. Newer reports override older, contradictory ones. — [OpenAI cookbook](https://developers.openai.com/cookbook/examples/agents_sdk/session_memory)
- Guidance: "Start with trimming when recent turns usually contain the information you need." Compare it with summarisation when users have to repeat older details. Measure recall, stale answers, latency and total tokens. For very long histories, summarise bounded batches and record which messages each summary covers. Keep raw tool output and user text out of privileged instructions. — [OpenAI cookbook](https://developers.openai.com/cookbook/examples/agents_sdk/session_memory)
- Failure handling: if summary validation fails, the callback raises before the question is saved, so the session is unchanged. A timeout later can leave the question in the transcript, so inspect `session.get_items()` before retrying. — [OpenAI cookbook](https://developers.openai.com/cookbook/examples/agents_sdk/session_memory)
- The current cookbook does **not** name `TrimmingSession`/`SummarizingSession` or give `max_turns`/`keep_last_n_turns`/`context_limit` defaults. Earlier versions of the cookbook may have; that could not be verified. — [OpenAI cookbook](https://developers.openai.com/cookbook/examples/agents_sdk/session_memory)
- Server-side compaction: set `context_management` with `compact_threshold` on `/responses`; when the rendered token count passes it, the server compacts in the same response, and "No separate `/responses/compact` call is required in this mode." The compaction item "carries forward key prior state and reasoning", and it is "opaque and not intended to be human-interpretable." — [OpenAI compaction guide](https://developers.openai.com/api/docs/guides/compaction)
- Chaining: with input arrays, append all output items, including the compaction item, and optionally drop items before the latest compaction item. With `previous_response_id`, pass only the new user message and "do not manually prune." `/responses/compact` is "fully stateless and ZDR-friendly", and its output is "the canonical next context window." A `{"type": "compaction_trigger"}` input item forces compaction. — [OpenAI compaction guide](https://developers.openai.com/api/docs/guides/compaction)
- Example config `{"type": "compaction", "compact_threshold": 200000}` with `store: false`. No official minimum or default threshold was found. A community post reports compaction silently skipped when the history contained parallel native shell calls. — [OpenAI compaction (search summary)](https://developers.openai.com/api/docs/guides/compaction); [OpenAI community](https://community.openai.com/t/responses-api-compaction-silently-skipped-by-parallel-native-shell-call-history/1389714)

### Inferences
- OpenAI compaction is opaque, so it cannot be inspected or reused as user-visible memory. For an agent that needs auditable memory, a structured summary you own (as in the cookbook) is better.

### Gaps
- No default or minimum `compact_threshold`, and no Conversations API interaction, appear in OpenAI's docs.

## Anthropic guidance: context engineering, memory tool, context editing and tool-result clearing, compaction

### Takeaway
"Effective context engineering for AI agents" (29 Sep 2025) frames context as a finite attention budget that degrades with length ("context rot"). It recommends three things: compaction (keep decisions and unresolved issues), tool-result clearing as "the safest lightest touch" compaction, and structured note-taking or a memory tool, with just-in-time retrieval and sub-agents. On the API: `clear_tool_uses_20250919` defaults to a trigger at 100k input tokens and keeps 3 tool uses. Threshold compaction `compact_20260112` defaults to 150k with a 50k minimum. There is also newer on-demand/background compaction (`compact-2026-09-04`).

### Cited Findings
- Context engineering is "the set of strategies for curating and maintaining the optimal set of tokens (information) during LLM inference". Recall falls as context grows, and the goal is "the smallest possible set of high-signal tokens". — [Anthropic engineering, 29 Sep 2025](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- Compaction in Claude Code keeps "architectural decisions, unresolved bugs, and implementation details" and discards redundant output. When tuning, maximise recall first, then precision. Tool-result clearing is "the safest lightest touch forms of compaction". — [Anthropic engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- Structured note-taking: the agent writes notes outside the context (to-do lists, NOTES.md) and reloads them later. Sub-agents return condensed summaries of about 1,000–2,000 tokens. Just-in-time retrieval keeps references and loads data through tools. CLAUDE.md loads up front, while glob and grep pull files on demand. — [Anthropic engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- `clear_tool_uses_20250919` (beta `context-management-2025-06-27`) defaults: `trigger` 100,000 input tokens; `keep` 3 tool uses, oldest cleared first; `clear_at_least` none; `exclude_tools` none; `clear_tool_inputs` false. Async tool calls in the `running` state are never cleared. Clearing invalidates the cached prefix, so use `clear_at_least` to make the cache cost worthwhile. — [Claude context editing](https://platform.claude.com/docs/en/build-with-claude/context-editing)
- `clear_thinking_20251015`: `keep` defaults to `{thinking_turns: 1}` when the strategy is listed. It must come first among the edits. — [Claude context editing](https://platform.claude.com/docs/en/build-with-claude/context-editing)
- Memory tool `memory_20250818` can be combined with clearing. On most models the API warns Claude to save important information as context nears the clearing threshold. On Opus 5.6 and Sonnet 5.6 no warning is sent, so use `exclude_tools` for results that must survive. — [Claude context editing](https://platform.claude.com/docs/en/build-with-claude/context-editing)
- Threshold compaction `compact_20260112` (beta `compact-2026-01-12`): `trigger` defaults to 150,000 input tokens, and the value "must be at least 50,000"; `input_tokens` is the only trigger type. `pause_after_compaction` defaults to false (when true, the stop_reason is `"compaction"`). `instructions` defaults to null and "completely replaces the default prompt". The default prompt asks for a summary in `<summary>` tags covering "the state, next steps, learnings etc." — [Claude threshold compaction](https://platform.claude.com/docs/en/build-with-claude/compaction-threshold)
- On-demand compaction (beta `compact-2026-09-04`, top-level `compaction` parameter) is recommended "wherever it is available". It supports keeping recent turns word for word and compacting in the background so the conversation does not pause; threshold compaction runs inside the request that crosses the threshold. — [Claude compaction overview](https://platform.claude.com/docs/en/build-with-claude/compaction)

### Inferences
- All the vendors converge on a ladder: first clear old tool results, then summarise older turns while keeping recent turns verbatim, then retrieve from persistent memory or notes just in time.
- The Wi agent uses OpenAI models (per project memory), so the Claude API parameters are design references rather than drop-in features. LangChain's `ContextEditingMiddleware` and `ClearToolUsesEdit` copy the same semantics provider-neutrally.

### Gaps
- Exact parameters of the on-demand compaction request (such as a keep-recent-turns count) were not fetched.

## Patterns: rolling vs recursive summary, tool-result clearing, retrieval over full history, consolidation, conflict resolution, forgetting and decay

### Takeaway
Across the systems: keep the full raw log durably and build a bounded prompt from it. The usual order is pinned profile or blocks, then a running or recursive summary, then the last N turns verbatim, then retrieved memories. Extract long-term facts off the hot path, with debounce. Resolve conflicts with an LLM choosing an operation against the top-k existing memories (Mem0), or by temporal invalidation (Zep, Mem0g). Forget by invalidating, not hard-deleting.

### Cited Findings
- Recursive summary: the new summary is built from the old summary plus the evicted messages (MemGPT). — [MemGPT](https://ar5iv.labs.arxiv.org/html/2310.08560). LangMem's `RunningSummary` likewise avoids re-summarising the same messages. — [LangMem](https://langchain-ai.github.io/langmem/guides/summarization/)
- Retrieval over full history: Letta and MemGPT keep every message searchable after eviction. — [Letta](https://docs.letta.com/guides/agents/context-engineering)
- Session summaries alone scored 78.6% on DMR versus 94.8% for Zep (gpt-4-turbo). — [Zep](https://arxiv.org/html/2501.13956)
- Consolidation and conflict resolution: Mem0 ADD/UPDATE/DELETE/NOOP over the top-10 similar memories [Mem0](https://arxiv.org/html/2504.19413); the LangMem manager "consolidates" [LangMem](https://langchain-ai.github.io/langmem/concepts/conceptual_guide/); A-MEM (NeurIPS 2025) builds Zettelkasten-style notes with "contextual descriptions, keywords, and tags", links them to related memories, and evolves existing notes when new ones arrive. — [A-MEM](https://arxiv.org/abs/2502.12110)
- Forgetting: Zep sets t_invalid on contradicted edges [Zep](https://arxiv.org/html/2501.13956), and Mem0g marks relations invalid instead of deleting them. — [Mem0](https://arxiv.org/html/2504.19413)

### Inferences
- Recommended defaults for a LangGraph/Postgres agent, built from the findings above and not taken from any single source:
  - Model input = profile block + running summary + last about 10–20 messages, cut on turn boundaries.
  - Summarise when the input passes a set token budget.
  - Clear old tool results while keeping the last about 3.
  - Retrieve the top about 10 memories.
  - Run extraction in the background after inactivity (LangMem suggests 30–60 min) or every N turns.

### Gaps
- No source fetched gave a principled, time-based decay function (for example exponential recency weighting) as a default. Generative Agents-style recency × importance × relevance scoring was not covered in this session.
