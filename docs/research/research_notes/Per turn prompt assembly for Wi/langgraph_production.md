# Production-grade LangGraph chat agents (LangGraph 1.x / LangChain 1.x, 2025-2026)

Scope note: about 16 tool calls. Mostly primary docs from docs.langchain.com. Practitioner material is mostly forum and blog posts, so treat it as anecdotal. Two fetches failed (PostgresStore reference page, a DEV postmortem), so a few details below are listed as gaps rather than findings.

## 1. State and per-turn context: state vs runtime context, middleware, prompt assembly

### Takeaway
In LangChain 1.x, `create_agent` plus middleware is the standard way to build each turn's prompt. Per-user, static data (user_id, permissions, tz) goes in a typed **runtime context** (`context_schema`, `context=` on invoke). Conversation data goes in **state**. Cross-thread facts go in the **Store**. A `@dynamic_prompt` or `@wrap_model_call` middleware assembles the system prompt and injected messages on every model call. These edits are *transient* and not written to state. History compaction (summarization, clearing tool results) is *persistent* lifecycle middleware.

### Cited Findings
- The docs name three data sources. **Runtime context** ("static configuration", conversation scope: user ID, API keys, permissions). **State** ("short-term memory", conversation scope: messages, uploaded files, auth status). **Store** ("long-term memory", cross-conversation: preferences, insights, memories). — [LangChain: Context engineering](https://docs.langchain.com/oss/python/langchain/context-engineering)
- The docs also name three context types. **Model context** (system prompt, messages, tools, model, response format per LLM call) is *transient*. **Tool context** and **life-cycle context** (summarization, guardrails, logging) are *persistent*. Transient changes "affect only a single model call", while persistent changes are saved in state. — [Context engineering](https://docs.langchain.com/oss/python/langchain/context-engineering)
- `@dynamic_prompt` receives a `ModelRequest` and returns the system prompt string on **every model call**. The official example reads `request.runtime.context.user_id` and `request.runtime.store.get(("preferences",), user_id)` to put user preferences into the prompt each turn. It uses `create_agent(..., middleware=[prefs_prompt], context_schema=Context, store=...)` and `agent.invoke(..., context=Context(user_id=...))`. — [Context engineering](https://docs.langchain.com/oss/python/langchain/context-engineering)
- `@wrap_model_call` receives `(request, handler)` and can call `request.override(messages=..., tools=..., model=..., response_format=...)` for that call only. For a persistent update it returns an `ExtendedModelResponse` with a `Command`. The guide recommends **appending injected context near the end of the messages**, since models attend most to final messages. `ModelRequest[Context]` generics require `langchain>=1.2.9`. — [Context engineering](https://docs.langchain.com/oss/python/langchain/context-engineering)
- Dynamic tools: filter `request.tools` by auth, permissions or feature flags. Dynamic model: swap the model by conversation length or cost tier, and "initialize models once, outside the middleware". Tools get `ToolRuntime` with access to `runtime.state`, `runtime.store` and `runtime.context`, and can return `Command(update=...)` or call `store.put`. — [Context engineering](https://docs.langchain.com/oss/python/langchain/context-engineering)
- Best practices from the guide: start static; add one dynamic context feature at a time and test it; track model calls, tokens and latency; document what context is passed and why. — [Context engineering](https://docs.langchain.com/oss/python/langchain/context-engineering)
- **API migration, LangGraph prebuilt → LangChain 1.0:**
  - `langgraph.prebuilt.create_react_agent` → `langchain.agents.create_agent`.
  - `prompt=` → `system_prompt=` (a string; SystemMessage should be converted), and dynamic prompts → `@dynamic_prompt`.
  - `pre_model_hook` → middleware `before_model`; `post_model_hook` → `after_model`; `state_modifier` → `@wrap_model_call` / `@wrap_tool_call`.
  - `config["configurable"]` → `context=` + `context_schema=` (the old way still works for backward compatibility).
  - `state_schema` must be a **TypedDict** extending `AgentState`, not Pydantic or dataclass. Defining state in middleware is preferred.
  - `tools=` no longer accepts `ToolNode`. Tool error handling moves from `ToolNode(handle_tool_errors=...)` to `@wrap_tool_call`.
  - Pre-bound models (`bind_tools`) are not accepted.
  - Structured output now runs in the main loop via `ToolStrategy` / `ProviderStrategy`.
  - The streamed node name changes from `"agent"` to `"model"`.
  - Legacy chains move to `langchain-classic`.
  - Python 3.10+ for 1.0, and 3.11+ for langchain 1.5 / langchain-core 1.8.
  — [LangChain v1 migration guide](https://docs.langchain.com/oss/python/migrate/langchain-v1)
- **Built-in history-management middleware:**
  - `SummarizationMiddleware(model, trigger=("tokens", N), keep=("messages", 20), trim_tokens_to_summarize=4000)` has **no default trigger**. If you omit it, the middleware never summarizes.
  - `ContextEditingMiddleware(edits=[ClearToolUsesEdit(trigger=100000, keep=3)], token_count_method="approximate"|"model")` clears older tool outputs and keeps the most recent ones.
  — [Built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in)
- In raw LangGraph, `trim_messages(state["messages"], strategy="last", token_counter=count_tokens_approximately, max_tokens=..., start_on="human", end_on=("human","tool"))` trims only what is sent to the model, so the full history stays in state.
  - `RemoveMessage(id=...)` / `REMOVE_ALL_MESSAGES` deletes from state. This requires the `add_messages` reducer, and the history must stay valid (some providers require a user message first; tool calls need matching tool results).
  - **Deleted messages remain in earlier checkpoints.** Use `checkpointer.delete_thread(thread_id)` to really purge them.
  — [LangGraph: Add memory](https://docs.langchain.com/oss/python/langgraph/add-memory)

### Inferences
- For Wi's per-turn assembly (identity/soul + preferences + top-k memories + recent turns + pending clarifications), the idiomatic 1.x shape is:
  - a `@dynamic_prompt` for the stable system block (persona, preferences, "what Wi already knows");
  - a `@wrap_model_call` that appends volatile, turn-specific context (retrieved memories, pending clarification Q&A, open items) near the end of the messages;
  - `SummarizationMiddleware` (with an explicit trigger) and `ContextEditingMiddleware` for compaction.
- Ordering stable content first and volatile content last also helps provider prompt caching. This is an inference, not stated in the LangChain docs.
- Because deleted or summarized messages survive in old checkpoints, a 30-day chat-clearing policy has to delete checkpoints (`delete_thread` or TTL). Removing messages from state is not enough.

### Gaps
- I found no official guidance on the exact *order* of system-prompt sections beyond "append dynamic context near the end".
- Middleware execution order semantics (before_* hooks run in list order; wrap_* hooks nest) were not verified in this pass.

## 2. Memory: checkpointer vs Store, namespaces, LangMem background extraction

### Takeaway
The checkpointer gives thread-scoped short-term memory and durability (PostgresSaver / AsyncPostgresSaver). The Store (PostgresStore, optionally with an embedding `index`) gives cross-thread long-term memory, keyed by namespace tuples such as `("memories", user_id)`. LangMem's `ReflectionExecutor` adds **debounced background extraction**: it cancels and reschedules pending extraction when new messages arrive. Its default executor runs in-process, which "fails in serverless" deployments.

### Cited Findings
- Checkpointer setup: create it with `PostgresSaver.from_conn_string(DB_URI)` or `AsyncPostgresSaver.from_conn_string(DB_URI)` and pass it to `compile(checkpointer=...)`. Call `.setup()` on first use. — [Add memory](https://docs.langchain.com/oss/python/langgraph/add-memory)
- Store basics:
  - Create it with `PostgresStore.from_conn_string(DB_URI)` and pass it to `compile(store=...)`, then call `store.setup()`.
  - Namespace = tuple, key = string.
  - `store.search(namespace, query=..., limit=3)` returns items with `.value` and `.score`. The doc example filters `score > 0.2`, which is the example's choice, not a recommended default.
  - Semantic indexing is configured with `index={"embed": embeddings, "dims": 1536}` (plus `fields` in some backends).
  — [Add memory](https://docs.langchain.com/oss/python/langgraph/add-memory)
- Checkpoints persist thread state. Stores hold "application-defined key-value data" across threads, separate from checkpoint state. Checkpoint growth is a known concern, and the docs suggest pruning or a retention policy. Subgraphs keep their own checkpoint namespace. — [LangGraph persistence / durable-execution page](https://docs.langchain.com/oss/python/langgraph/durable-execution)
- LangMem's built-in summarization alternative is `SummarizationNode(token_counter, model, max_tokens, max_tokens_before_summary, max_summary_tokens)`, which keeps a `RunningSummary` in a `context` state key. — [Add memory](https://docs.langchain.com/oss/python/langgraph/add-memory)
- **LangMem background extraction:**
  - `create_memory_store_manager(model, namespace=("memories",))` builds a Runnable that extracts memories into the Store. It expects OpenAI-format messages.
  - `ReflectionExecutor(memory_manager)` keeps a per-thread queue. `executor.submit(payload, after_seconds=N)` debounces: new messages cancel and reschedule the pending task. The docs suggest **30-60 minutes** in practice.
  - The local executor's threads "terminate between serverless function invocations". The remote form is `ReflectionExecutor("my_memory_manager", ("memories",), url=...)`, which needs LangGraph Platform.
  — [LangMem: delayed processing](https://langchain-ai.github.io/langmem/guides/delayed_processing/)
- Checkpoint DB growth scales with number of runs × state size × no TTL. Contributing factors:
  - subgraphs with their own checkpointers duplicate storage;
  - large binaries in state bloat checkpoints.
  Mitigations: TTL (applies **only to checkpoints created after it is enabled**), `durability="exit"` (one checkpoint per run), and moving large objects to external storage or the Store. — [LangChain KB: checkpointers, DB, TTL](https://kb.langchain.com/articles/6253531756-understanding-checkpointers-databases-api-memory-and-ttl)

### Inferences
- For "memory must update automatically", the LangMem pattern fits:
  - run extraction after the conversation goes quiet (debounced), not on every message;
  - write to a per-user Store namespace;
  - read back in `@dynamic_prompt` / `@wrap_model_call` next turn.
- Wi runs long-lived Railway services, not serverless, so an in-process debounce works. It is lost on redeploy, though. A durable alternative is a Postgres-backed "pending extraction" row picked up by a worker, which matches Wi's existing worker-polls pattern. This is an inference.
- Wi already has its own memory tables (agent/memory/). LangGraph's Store is optional; the pattern (namespace per user, semantic search with a score threshold, top-k injection) matters more than the specific class.

### Gaps
- I could not fetch the PostgresStore reference page. Unverified from memory: PostgresStore supports a `ttl` config (`default_ttl` in minutes, `refresh_on_read`, `sweep_interval_minutes`) and a sweeper, and needs pgvector for `index`. Confirm in the langgraph-checkpoint-postgres source before relying on it.
- I found no source on LangMem's production maturity or maintenance status in late 2026.

## 3. Reliability: durability, HITL, retries and fallbacks, tool errors, idempotency, concurrency, thread repair

### Takeaway
Use `durability="sync"` when crash-safety matters. Wrap side effects in tasks and make them idempotent, because nodes re-run from the start on resume. Use `HumanInTheLoopMiddleware` for confirmations, and `ModelRetry`/`ModelFallback`/`ToolRetry` middleware for transient failures. In self-hosted OSS, **double-texting is not built in**: you implement reject, enqueue, interrupt or rollback yourself. The most common production breakage is an AIMessage whose tool_calls have no matching ToolMessage (INVALID_CHAT_HISTORY) after an interrupt or crash; repair it by inserting synthetic ToolMessages.

### Cited Findings
- **Durability modes**, set per call (`graph.stream(..., durability="sync")`):
  - `"exit"` persists only when the run exits (success, error or HITL interrupt);
  - `"async"` persists in the background during the next step, with a "small risk that LangGraph does not write checkpoints if the process crashes";
  - `"sync"` persists before the next step, giving the highest durability.
  The docs advise designing workflows to be "deterministic and idempotent" and to "wrap any side effects or non-deterministic operations inside tasks". — [LangGraph durable execution (search excerpt)](https://docs.langchain.com/oss/python/langgraph/durable-execution); [Durability type reference](https://reference.langchain.com/python/langgraph/types/Durability)
- A third-party article says `"async"` is the effective default; the official page does not state one. `checkpoint_during` is the pre-0.6 equivalent. — [Search summary of levelup article](https://levelup.gitconnected.com/your-langgraph-node-runs-twice-after-interrupt-thats-by-design-99ad00fc48ef); [LangChain KB](https://kb.langchain.com/articles/6253531756-understanding-checkpointers-databases-api-memory-and-ttl)
- Nodes re-run after an interrupt "by design" (article title). A DEV post reports task-caching behaving differently under the LangGraph API server for HITL. — [levelup.gitconnected](https://levelup.gitconnected.com/your-langgraph-node-runs-twice-after-interrupt-thats-by-design-99ad00fc48ef); [DEV: HITL task caching gotcha](https://dev.to/rigby_/langgraph-hitl-the-task-caching-gotcha-that-cost-me-3-days-1g0j)
- `HumanInTheLoopMiddleware(interrupt_on={"send_email": {"allowed_decisions": ["approve","edit","reject"]}})` requires a checkpointer. Set a tool to `False` to skip it. `interrupt_mode` defaults to one pause per model turn, and `"per_call"` pauses per tool call. — [Built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in)
- `ModelRetryMiddleware` defaults: `max_retries=2`, `backoff_factor=2.0`, `initial_delay=1.0`, `max_delay=60`, `jitter=True`. Its `on_failure="continue"` returns an AIMessage with the error; the alternatives are `"error"` or a callable. — [Built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in)
- `ModelFallbackMiddleware(first_model, *additional_models, fallback_on=(Exception,))` needs `langchain>=1.6.0` for `fallback_on`. — [Built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in)
- `ToolRetryMiddleware` has the same defaults and an optional `tools=` subset. — [Built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in)
- Loop and cost guards:
  - `ToolCallLimitMiddleware(tool_name, thread_limit, run_limit, exit_behavior="continue"|"error"|"end")`; `thread_limit` needs a checkpointer.
  - `ModelCallLimitMiddleware(thread_limit, run_limit, exit_behavior="end")`.
  — [Built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in)
- **Double-texting** strategies on Agent Server:
  - **enqueue** (default): the current run finishes, then the new input runs;
  - **reject**: new input is refused while a run is in progress;
  - **interrupt**: stop and start a new run from the latest checkpoint; the graph "must handle edge cases such as a tool call that was started but not completed";
  - **rollback**: stop and revert everything, including the original input.
  "Double texting is not available in the LangGraph open-source framework." — [LangSmith: double-texting](https://docs.langchain.com/langsmith/double-texting)
- **INVALID_CHAT_HISTORY** is raised when an AIMessage has tool_calls without matching ToolMessages. Typical causes:
  - the graph was interrupted before the tools node returned;
  - the graph was re-invoked with a HumanMessage while tool calls were still pending.
  The official fix is to supply matching ToolMessages, or to update state and resume. — [LangGraph errors: INVALID_CHAT_HISTORY](https://docs.langchain.com/oss/python/langgraph/errors/INVALID_CHAT_HISTORY)
- Community reports on missing ToolMessages:
  - a cancelled async tool call wrote no ToolMessage, and PR #6737 adds a cancellation ToolMessage;
  - an issue reports a raised tool exception leaving an unanswered call that breaks later turns.
  — [langgraph PR 6737 mirror](https://gh.r-mj.com/langchain-ai/langgraph/pull/6737); [issue 42646 summary](https://www.testmuai.com/open-source/bugs/langchain-42646/)

### Inferences
- Wi already has interrupted-turn repair (#184) and a reply router. These map directly onto the docs' advice: synthetic ToolMessages for orphaned tool_calls, plus app-level "enqueue" semantics for double texts (WhatsApp users send bursts). Enqueue, or debounce-then-merge, is the right default for chat. Interrupt/rollback risk half-done side effects.
- Every side-effecting tool (send WhatsApp, create calendar event, book) should carry an idempotency key derived from (thread_id, tool_call_id), because nodes re-run on resume.

### Gaps
- I could not retrieve the exact wording of the official durable-execution guidance (the fetch returned the persistence page). The durability-mode quotes come from the search-result excerpt of that page.

## 4. Structure: single agent vs supervisor or subgraphs, deterministic routing, tool count

### Takeaway
Official guidance: start with **one agent** with dynamic tools and prompt, and move to multi-agent only for context isolation, distributed development, or "too many tools". Stateful patterns (handoffs, skills) save 40-50% of model calls on repeat turns. Subagents isolate context and use about 67% fewer tokens than skills on multi-domain tasks. Deterministic routing before the LLM is an explicit pattern (router, custom workflow).

### Cited Findings
- "A single agent with the right (sometimes dynamic) tools and prompt can often achieve similar results." Multi-agent is "particularly valuable" when "a single agent has too many tools and makes poor decisions about which to use", or to "enforce sequential constraints". — [LangChain: Multi-agent](https://docs.langchain.com/oss/python/langchain/multi-agent)
- The four patterns are **subagents-as-tools**, **handoffs**, **skills** and **router**, plus a custom workflow that mixes deterministic and agentic steps. The docs' worked numbers:
  - one-shot task: subagents 4 calls, others 3;
  - repeat request: subagents 8 calls total, handoffs/skills 5, router 6;
  - multi-domain task: subagents and router about 9K tokens; handoffs 14K+; skills about 15K tokens because loaded docs are reprocessed.
  — [Multi-agent](https://docs.langchain.com/oss/python/langchain/multi-agent)
- The docs give **no numeric tool-count threshold**. — [Multi-agent](https://docs.langchain.com/oss/python/langchain/multi-agent)
- `LLMToolSelectorMiddleware(model, max_tools, always_include=[...])` uses a cheap LLM to narrow tools before the main call. — [Built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in)
- LinkedIn's AI recruiter is described as a "hierarchical agent system powered by LangGraph". Klarna's assistant routed requests with LangGraph, which the vendor says reduced latency and cost. Klarna figures (2.5M conversations, the work of about 700 FTEs, 80% faster resolution) are **vendor-reported** by LangChain. — [LangChain: Klarna](https://blog.langchain.com/customers-klarna); [LangChain case studies](https://docs.langchain.com/oss/python/langgraph/case-studies)
- A forum thread compares a fixed graph with an LLM supervisor for a 7-step workflow (practitioner discussion). — [LangChain forum](https://forum.langchain.com/t/fixed-graph-vs-llm-supervisor-lessons-from-building-a-7-step-paper-writer-in-langgraph/4582)

### Inferences
- For Wi (one chat assistant, about 20-30 tools across user, answers, google, reminders, food, approvals), the docs support:
  - a single `create_agent` with deterministic pre-routing in code (Wi already does clarify-first and reply-router);
  - dynamic tool filtering per turn instead of a supervisor;
  - subagents only for isolated heavy work (Exa research, expert generation).

### Gaps
- No primary source found for Uber or LinkedIn quantitative outcomes. The claim that LinkedIn evaluated 89 frameworks comes only from a ZenML summary and is unverified.

## 5. Operations: tracing, evals, cost, latency, deployment

### Takeaway
Tracing can go fully over OpenTelemetry (`LANGSMITH_OTEL_ENABLED`, `LANGSMITH_OTEL_ONLY`) into an existing collector, so LangSmith is not required. Online LLM-judge evaluators run on sampled production traces, including thread-level multi-turn evaluators, with spend caps. Cost and loop control comes from call-limit middleware. Practitioners flag checkpoint write overhead, connection-pool exhaustion and PII in traces as the top operational issues.

### Cited Findings
- OTel tracing:
  - `LANGSMITH_OTEL_ENABLED=true` and `LANGSMITH_TRACING=true`;
  - `LANGSMITH_OTEL_ONLY=true` sends only to your OTel endpoint (langsmith ≥0.4.1, ≥0.4.25 recommended);
  - set a global `TracerProvider` with an `OTLPSpanExporter` to target any backend;
  - fan out through an OTel Collector with one `otlphttp` exporter per destination.
  — [LangSmith: trace with OpenTelemetry](https://docs.langchain.com/langsmith/trace-with-opentelemetry)
- Online evaluators can trigger on **Threads** (multi-turn), **Traces** or **Runs**, with filters (metadata, tool calls, feedback), a sampling rate (for example 0.1 = 10%) and backfill at creation. Each evaluator has a weekly spend limit and pauses when the limit is hit. — [LangSmith: online evaluations](https://docs.langchain.com/langsmith/online-evaluations)
- Klarna used LangSmith to test critical use cases and refine performance through LLM evaluations and prompt iteration (vendor-reported). — [LangChain: Klarna](https://blog.langchain.com/customers-klarna)
- Direct PostgresSaver holds one connection for the whole run by default, which can time out on long runs. The KB recommends `ConnectionPool` (`max_size`, `max_idle`) with `autocommit=True` and `row_factory` connection kwargs. — [LangChain KB](https://kb.langchain.com/articles/6253531756-understanding-checkpointers-databases-api-memory-and-ttl)
- Practitioner pitfalls:
  - pool errors after fewer than 10 runs;
  - `setup()` not run as a migration;
  - user_id used as thread_id;
  - MemorySaver losing in-flight graphs on restart;
  - full tracing exposing user data;
  - checkpointing after every node being "mostly wasteful".
  — [LangChain forum: connection pooling](https://forum.langchain.com/t/langgraph-production-connection-pooling-inquiry/1730); [Forum: PostgresSaver retention](https://forum.langchain.com/t/production-use-of-postgressaver-service-owned-migrations-and-checkpoint-retention-in-node-js/4481); [Towards AI: checkpointing is not free](https://pub.towardsai.net/langgraph-checkpointing-is-not-free-a-production-postmortem-398bc86861f4); [Diagrid 12-point checklist](https://www.diagrid.io/blog/langgraph-agent-production-checklist)
- PIIMiddleware (`strategy` = redact, block, mask or hash; `apply_to_input`, `apply_to_output`, `apply_to_tool_results`) can scrub before model calls. — [Built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in)
- Temporal provides a LangGraph plugin, and Azure provides a Durable Task integration, for stronger durability guarantees. — [Temporal blog](https://temporal.io/blog/temporal-langgraph-plugin-durable-execution); [Microsoft Tech Community](https://techcommunity.microsoft.com/blog/appsonazureblog/introducing-azure-durable-task-for-langgraph-agents/4574019)

### Inferences
- Wi already runs OTel → collector → Tempo/Loki. `LANGSMITH_OTEL_ONLY` lets LangGraph spans join that pipeline with no new vendor.
- Wi's $5/day budget gate pairs naturally with `ModelCallLimitMiddleware` and `ToolCallLimitMiddleware` as per-run loop guards.
- Thread-level evaluators match Wi's need to judge multi-turn quality, for example "did it re-ask something it already knew". Per Wi's policy, these would be hand-run or sampled, not run on every PR.

### Gaps
- No primary-source latency benchmarks were found for parallel tool calls or streaming on LangGraph 1.x.
- No official numbers were found on checkpoint write overhead per durability mode.
- The practitioner postmortem with concrete numbers (DEV, elenarevicheva) returned 404.
