# Open-source long-running, stateful, proactive personal agents (memory + planning) — survey for Wi goal/plan agent

Research date: 2026-12-06. About 20 tool calls. I preferred primary docs and repos. Where a fetched page lacked a detail, I list it under Gaps instead of filling it from memory.

## LangGraph ecosystem: ambient agents (EAIA), cron/background runs, Store + LangMem, Deep Agents. How do they store plans and resume?

### Takeaway
LangChain's pattern has three parts. Plans and todos live in graph state, persisted by the checkpointer per thread. Cross-thread user knowledge lives in a BaseStore (Postgres in production) under namespaces. Proactivity comes from external crons, either platform crons or an ingest script, that start runs on threads. LangChain's flagship ambient agent (EAIA) is now archived. Deep Agents (about 31.8k stars) is the active successor pattern: todo middleware, subagents, a virtual filesystem, and AGENTS.md memory.

### Cited Findings
- **Deep Agents repo:** 31.8k stars, 4.5k forks, 5,016 commits on main. It is "built on LangGraph (streaming, persistence, checkpointing)". Subagents "delegate tasks to agents with isolated context windows", and any `CompiledStateGraph` can be a subagent. It offers "pluggable state and store backends for cross-session recall" — [GitHub langchain-ai/deepagents](https://github.com/langchain-ai/deepagents)
- **Planning tool:** `write_todos` comes from `TodoListMiddleware`, which has been opt-in since v0.7. Todo statuses are `'pending' | 'in_progress' | 'completed'`, and tasks are "persisted in agent state". So the plan is a list inside checkpointed thread state, not a separate table — [Deep Agents overview](https://docs.langchain.com/oss/python/deepagents/overview)
- **Filesystem tools:** `ls, read_file, write_file, edit_file, delete, glob, grep, execute`. Backends are `StateBackend` (in-thread), `StoreBackend` (LangGraph store, cross-thread), `FilesystemBackend`, or composite routing — [Deep Agents overview](https://docs.langchain.com/oss/python/deepagents/overview); [Backends](https://docs.langchain.com/oss/python/deepagents/backends.md)
- **Memory:** Long-term memory is `AGENTS.md` files passed via the `memory` param. "Unlike skills, memory files are always loaded", and the agent can update them so preferences carry across threads — [Deep Agents overview](https://docs.langchain.com/oss/python/deepagents/overview)
- **Subagents:** The built-in `task` tool spawns subagents with isolated context by default; `mode: "fork"` inherits the parent's history. A subagent returns one final report. Async subagents run in parallel and are steered with launch/check/update/cancel tools — [Deep Agents overview](https://docs.langchain.com/oss/python/deepagents/overview); [Async subagents](https://docs.langchain.com/oss/python/deepagents/async-subagents.md)
- **Human-in-the-loop:** `interrupt_on={"edit_file": True}` pauses before a tool call so a person can approve, edit or give guidance — [Deep Agents overview](https://docs.langchain.com/oss/python/deepagents/overview)
- **EAIA, LangChain's reference ambient agent:** It is triggered by a LangGraph Platform cron (`scripts/setup_cron.py --url ...`) or a manual ingest (`scripts/run_ingest.py --minutes-since 120`). Triage has three classes: `triage_no`, `triage_notify` and `triage_email`. Humans review drafts in Agent Inbox, with graph id `main`. Preference learning goes through reflection prompts in `eaia/reflection_graphs.py`. The repo has 2.2k stars and **was archived Jul 27, 2026 (read-only)** — [GitHub langchain-ai/executive-ai-assistant](https://github.com/langchain-ai/executive-ai-assistant)
- **LangGraph Platform crons:** They run in the background and use UTC. A thread-bound cron (`threads/{thread_id}/runs/crons`, SDK `client.crons.create_for_thread`) re-runs the same thread, so it accumulates state. A stateless cron creates a new thread per run, and "keep" means you clean up, with `checkpointer.ttl` in `langgraph.json` recommended. The docs warn to delete unused crons or "unwanted API charges to the LLM can accumulate" — [LangSmith cron jobs](https://docs.langchain.com/langsmith/cron-jobs); [create thread cron API](https://docs.langchain.com/langsmith/agent-server-api/crons/create-thread-cron.md); [CronClient reference](https://reference.langchain.com/python/langgraph-sdk/_async/cron/CronClient/create_for_thread)
- **Reported bug:** A forum user hit "Thread or assistant not found" (404) when creating stateless crons via the SDK — [LangChain forum](https://forum.langchain.com/t/not-able-to-schedule-crons-using-langgraph-sdk/2347)
- **LangMem:** 1.8k stars, 160 commits. It provides "memory management tools that agents can use to record and search information during active conversations" (`create_manage_memory_tool`, `create_search_memory_tool`) and a "background memory manager" that "automatically extracts, consolidates, and updates agent knowledge". It persists via LangGraph `BaseStore`. `InMemoryStore` loses data on restart, and `AsyncPostgresStore` is recommended for production. The README example namespace is `("memories",)` — [GitHub langchain-ai/langmem](https://github.com/langchain-ai/langmem)

### Inferences
- Wi already has create_react_agent plus a Postgres checkpointer, so LangGraph's own primitives map directly. Short-lived per-conversation plan state (todos) can live in checkpointed state. Goals that must last weeks should **not** live only in thread state: threads get compacted or TTL'd, and per-goal querying is impossible. They belong in first-class Postgres tables, or at minimum in a `PostgresStore` namespace such as `("goals", user_id)`.
- Wi rejected Google Cloud Scheduler and runs no cron. LangGraph Platform crons are a managed-platform feature, so they don't apply to Wi self-hosted on Railway. The equivalent is Wi's existing "worker polls and sends" pattern, with a `next_check_at` column per goal or check-in.
- EAIA being archived while Deep Agents grows suggests LangChain moved from bespoke ambient graphs to a general harness: planning, subagents, filesystem, and AGENTS.md memory.

### Gaps
- I couldn't confirm the exact `write_todos` item schema beyond `status`; the content field name is unverified. See the [TodoListMiddleware reference](https://reference.langchain.com/python/langchain/agents/middleware/todo/TodoListMiddleware).
- I didn't verify LangGraph "background runs" (`runs.create` without wait / `multitask_strategy`) docs, or LangMem's `ReflectionExecutor` delayed-processing API, in this session.
- The last commit dates for deepagents and langmem weren't shown on the fetched pages.

## Letta (MemGPT): core/archival/recall memory, sleep-time agents, persistence over months

### Takeaway
Letta stores all agent state in a database: blocks, messages, reasoning and tool calls. In-context "memory blocks" (label/description/value/limit/read_only) are pinned to the system prompt and edited by the agent through tools. Background "sleep-time" consolidation is now marketed as **"dreaming"**, and memory is backed by **MemFS, a git-backed filesystem**.

### Cited Findings
- "All state, includes memories, user messages, reasoning, tool calls, are all persisted in a database, so they are never lost." Even after compaction or eviction, old messages remain retrievable via the API and retrieval tools — [Letta memory guide](https://docs.letta.com/guides/agents/memory)
- **Block fields:** `label` (unique id), `description` ("the main information used by the agent to determine how to read and write to that block"), `value`, `limit` (character cap) and `read_only`. Recommended default blocks are `human` (facts about the user) and `persona` — [Letta memory blocks](https://docs.letta.com/guides/agents/memory-blocks)
- **Shared blocks:** "Multiple agents can access the same block; update once, visible everywhere", attached via `block_ids`. Setting `value` replaces the whole block, and with concurrent writers "the last write wins", so read-only blocks are safer for shared content — [Letta memory blocks](https://docs.letta.com/guides/agents/memory-blocks)
- **Sleep-time / dreaming:** Background subagents "review recent conversations, consolidate useful lessons, and update memory without interrupting your active work". Dreaming triggers after N completed agent steps or on context compaction, configured via `/sleeptime` or Dream settings. An optional "Agent reviews before applying" setting adds a second background pass that revises proposed updates. Memory lives in **MemFS, git-backed**, shared across conversations. Limits are 5 MiB per memory repo on Free and 50 MiB on Pro — [Letta sleeptime/dreaming docs](https://docs.letta.com/guides/agents/architectures/sleeptime)

### Inferences
- Wi already has soul/identity/preferences/memory tables (agent/memory/). Letta's block design suggests two upgrades: give each memory "block" a **description that tells the model when to write to it**, and a **size limit** that forces summarization. A `goals` block could be the compact, always-in-context summary of active goals, while full goal and task rows stay in tables (the equivalent of archival memory).
- Triggering consolidation on step count or compaction, rather than a wall-clock cron, fits Wi's no-cron constraint well.

### Gaps
- The fetched pages didn't detail archival-memory tools (`archival_memory_insert/search`), recall/`conversation_search`, or the older `enable_sleeptime` agent API.
- The Letta repo star count and activity were not fetched.

## mem0, Zep/Graphiti, LangMem: memory models and benchmarks (LoCoMo, LongMemEval)

### Takeaway
Graphiti (about 33.3k stars) is the most relevant model for goals that change over time. It uses bi-temporal facts that are *invalidated, not deleted*, episodes as provenance, and Pydantic custom entity types. Benchmark numbers are vendor-reported, mutually inconsistent and methodologically disputed, so don't choose a memory system on LoCoMo or LongMemEval scores.

### Cited Findings
- **Graphiti:** about 33.3k stars, Apache-2.0. It offers "explicit bi-temporal tracking" with validity windows. Episodes (raw ingested data) are provenance for every derived entity and fact. Edges are Entity→Relationship→Entity triplets with validity windows. "Old facts are invalidated — not deleted." Custom entity and edge types are Pydantic models, and `identity_properties` matches entities by specified fields. Retrieval is hybrid: embeddings, BM25 and graph traversal, plus rerankers. Backends are Neo4j, FalkorDB, Amazon Neptune, and Relate (embedded). There is an MCP server, which the docs say is "not a production deployment and has no authentication". The paper is arXiv 2501.13956 — [GitHub getzep/graphiti](https://github.com/getzep/graphiti)
- **Mem0's self-reported scores:** LoCoMo about 92.5, LongMemEval about 94.4, BEAM 1M 64.1 and BEAM 10M 48.6 for an April 2026 algorithm. Other Mem0 pages give 91.6 and 93.4 — [mem0 benchmarks blog](https://mem0.ai/blog/ai-memory-benchmarks); [mem0 state of memory 2026](https://mem0.ai/blog/state-of-ai-agent-memory-2026)
- **Zep comparisons (on Mem0's site):** LongMemEval about 71.2% (GPT-4o judge) and LoCoMo 80.32% at 189ms. A leaderboard lists Zep's own LoCoMo claim of 94.7%. Third parties report 75.1%. An independent reproduction found gaps between published and observed results, and a LoCoMo audit flagged methodological problems. These figures come from competitor-authored or secondary pages — [mem0 zep-vs-mem0](https://mem0.ai/blog/zep-vs-mem0-which-ai-memory-layer-should-you-choose); [DEV: claimed vs observed](https://dev.to/gaurav_dadhich/the-state-of-ai-memory-in-2026-claimed-vs-observed-1n94)
- **LangMem:** see the LangGraph section. It uses tool-based "hot path" writes plus a background manager over BaseStore — [GitHub langchain-ai/langmem](https://github.com/langchain-ai/langmem)

### Inferences
- Wi already runs Graphiti and has a known name-merge issue (MEMORY.md). Its temporal invalidation is exactly what a goal agent needs. For example, "target weight 70kg" can be superseded by "target 72kg" with the history kept. Still, goal **status and schedule** should be relational rows, not graph facts: deterministic queries like "due check-ins today" shouldn't depend on LLM extraction.
- The benchmarks measure recall of conversational facts. None measures goal or plan tracking over weeks, so they are weak signals for this use case.

### Gaps
- I did not fetch mem0's own docs (docs.mem0.ai) for its memory data model (ADD/UPDATE/DELETE/NONE ops, graph memory) or its current star count.
- I found no primary-source, apples-to-apples benchmark of mem0 versus Zep versus Letta.

## OpenClaw: heartbeat/cron, memory files, recurring check-ins over chat; HEARTBEAT.md

### Takeaway
OpenClaw is the closest analogue to Wi. It has since **retired the HEARTBEAT.md heartbeat**: monitors are now ordinary "automation" jobs. First setup creates a default "Proactive check" job every 30 minutes that runs in the main conversation, waits for idle, delivers to the owner's DM, and returns `NO_REPLY` when there's nothing to say. Memory is plain Markdown (USER.md, MEMORY.md, daily notes). A pre-compaction "memory flush" and background "dreaming" promote facts into long-term memory.

### Cited Findings
- **Heartbeat retirement (docs for openclaw@2026.11.13):** "Heartbeat monitoring is retired. Each monitor is now an ordinary automation job." `openclaw doctor --fix` migrates HEARTBEAT.md content and archives it to `backups/heartbeat-migration/`. Runtime no longer parses `HEARTBEAT.md` or `tasks:` as schedules — [OpenClaw heartbeat docs (unpkg 2026.11.13)](https://app.unpkg.com/openclaw@2026.11.13/files/docs/gateway/heartbeat.md); [docs.openclaw.ai/gateway/heartbeat](https://docs.openclaw.ai/gateway/heartbeat)
- **Default proactive job:** First setup creates one enabled "Proactive check" job every 30 minutes. It "uses the agent's main conversation, waits for idle execution, and delivers to a resolved owner DM". It isn't recreated on restart — [heartbeat docs](https://app.unpkg.com/openclaw@2026.11.13/files/docs/gateway/heartbeat.md)
- **Quiet-run protocol:** Return `NO_REPLY` or `record_result` with `no_change`. Legacy `HEARTBEAT_OK` is stripped from alerts. "A completed check that returns `NO_REPLY` doesn't need an extra final-answer model request" — [heartbeat docs](https://app.unpkg.com/openclaw@2026.11.13/files/docs/gateway/heartbeat.md)
- **Per-job controls:**
  - `activeHours`: a timezone-aware window
  - `idleOnly`: foreground work has priority
  - `delivery.target: "owner"`: the owner DM, not following group chats as `channel: "last"` can
  - `delivery.directPolicy`
  - `payload.skipIfScratchEmpty`: skip when the job's scratchpad is explicitly empty
  - `modelPolicy.allow`: cheaper model overrides

  Source: [heartbeat docs](https://app.unpkg.com/openclaw@2026.11.13/files/docs/gateway/heartbeat.md)
- **Session modes:** "shared-context check uses a named session target", "isolated check starts with a fresh run context", and `current` "runs detached, with bounded context captured when the job was created" — [heartbeat docs](https://app.unpkg.com/openclaw@2026.11.13/files/docs/gateway/heartbeat.md)
- **Older pattern:** HEARTBEAT.md was a small checklist in `~/.openclaw/workspace/` read every 30 minutes, with a `tasks:` block carrying per-task intervals so only due tasks ran on a tick. "If nothing needs attention it should reply HEARTBEAT_OK" — [openclaw-runbook heartbeat example](https://digitalknk.github.io/openclaw-runbook/examples/heartbeat-example/); [DEV: cron vs heartbeat](https://dev.to/hex_agent/openclaw-cron-vs-heartbeat-pick-the-right-automation-loop-1d1f) (secondary)
- **Schedule kinds** (`automations` tool / CLI):
  - `at`: one-shot, e.g. `{"kind":"at","at":"2026-12-06T13:00","tz":"..."}`. "Tool-created local times are saved as UTC instants", and timestamps without a tz are treated as UTC.
  - `every`: e.g. `--every 1h`, no tz.
  - `cron`: expression plus tz; it defaults to the gateway host tz. Top-of-hour jobs are staggered up to 5 minutes, and day-of-month OR day-of-week semantics apply.
  - `on-exit` and `stream`: event triggers.

  An `at` job due outside its active hours stays pending, and recurring jobs skip out-of-window occurrences. **The agent creates jobs itself via the `automations` tool**, and `--delete-after-run` makes a job one-shot — [OpenClaw schedules](https://docs.openclaw.ai/automation/cron-jobs/schedules); [cron-jobs index](https://docs.openclaw.ai/automation/cron-jobs)
- **Memory files:**
  - `USER.md`: stable preferences, style, relationships and active projects, written as directives and edited in place so contradictions don't pile up
  - `MEMORY.md`: durable non-profile facts and decisions, kept compact
  - `memory/YYYY-MM-DD.md`: daily notes; today's and yesterday's load on `/new`
  - `DREAMS.md`: review log

  "The model keeps nothing beyond what is saved to disk." — [OpenClaw memory](https://docs.openclaw.ai/concepts/memory)
- **Memory flush:** "Before compaction summarizes a conversation, OpenClaw runs a silent turn that prompts the agent to save important context to durable memory." It appends to the daily note only — [OpenClaw memory](https://docs.openclaw.ai/concepts/memory)
- **Dreaming:** Background consolidation scores candidates and promotes them to MEMORY.md only if they pass "score, recall-frequency, and query-diversity thresholds". "Untrusted and system-derived candidates are excluded from promotion" — [OpenClaw memory](https://docs.openclaw.ai/concepts/memory)
- **Tools:** `memory_search` (hybrid semantic plus keyword) and `memory_get`. `intent` "creates, lists, or cancels event-conditioned standing intents. Time-based reminders use scheduled tasks instead" — [OpenClaw memory](https://docs.openclaw.ai/concepts/memory)
- **Accountability-coach plugins and tutorials:** Coaches are built on OpenClaw, e.g. the `openclaw-habit-coach` plugin with per-category streaks — [ClawHub Habit Coach](https://clawhub.ai/plugins/openclaw-habit-coach); [Hostinger tutorial](https://www.hostinger.com/tutorials/?p=147531) (secondary)

### Inferences
- OpenClaw replaced a free-text heartbeat checklist parsed by the LLM with **explicit, structured scheduled jobs**. That is a strong signal for Wi: store goal check-ins as rows with schedule kind, tz, `active_hours` and a `next_run_at`, and don't ask the LLM to decide "is anything due?" every N minutes.
- Two patterns are directly reusable in Wi's polling worker: a `NO_REPLY` quiet path that costs no extra LLM call, and `idleOnly` (don't nudge while the user is mid-conversation).
- OpenClaw separates time-based schedules from event-conditioned "standing intents". That matches a goal agent's needs: "check in every Sunday" versus "when I log a run, update my streak".

### Gaps
- I couldn't fetch OpenClaw's payload, delivery and conversational-management subpages, which cover WhatsApp/Telegram delivery specifics, retry and backoff values, and storage location. One secondary source says jobs persist under `~/.openclaw/cron/` ([DEV guide](https://dev.to/zacvibecodez/openclaw-automation-and-scheduler-system-the-complete-1e67)); unverified.
- The OpenClaw GitHub star count and repo activity were not fetched.

## BabyAGI, AutoGPT, Plandex, CrewAI Flows, AutoGen, OpenAI Agents SDK, Google ADK: plan/task representations and what failed

### Takeaway
The early autonomous loops (BabyAGI, AutoGPT) represented plans as an LLM-regenerated list of task-name dicts and ran unbounded. They suffered cost blow-ups, looping and drift. Newer frameworks (CrewAI Flows, LangGraph) moved to **typed, persisted state plus deterministic control flow**, with the LLM inside nodes.

### Cited Findings
- **BabyAGI:**
  - It runs an infinite loop: pop the first task, `execution_agent()`, store the result in Chroma or Weaviate, then `task_creation_agent()` returns new tasks as dicts with a task name and `prioritization_agent()` returns a reordered numbered list.
  - The README warns that continuous running means high API usage.
  - The archive snapshot is from Sep 2024 (112 stars) and points to the new `yoheinakajima/babyagi`.

  Source: [GitHub babyagi_archive](https://github.com/yoheinakajima/babyagi_archive)
- **CrewAI Flows:**
  - State is either an unstructured dict or a structured Pydantic model (`Flow[MyState]`) with an auto `id` UUID.
  - Decorators are `@start`, `@listen`, `@router` (label routing) and `or_`/`and_`.
  - `@persist` uses `SQLiteFlowPersistence` by default, or a custom `FlowPersistence`.
  - `kickoff(inputs={"id": uuid})` resumes the latest snapshot, and `restore_from_state_id` forks.
  - `@human_feedback` (v1.8.0+) has an LLM map a free-form reply to an `emit` outcome.

  Source: [CrewAI Flows docs](https://docs.crewai.com/en/concepts/flows)
- **Loop failures in general:** A 2026 arXiv study of 68 confirmed "infinite agentic loop" failures found every one had a repeated path "not covered by a strong bound" (no retry cap, tool budget, timeout or context guard) — [arXiv 2607.01641](https://arxiv.org/pdf/2607.01641)
- **Drift:** In drift, the agent is pulled into the details of the latest tool output and loses the weight of the original objective. Loops are often "loose orbits" (A, B, C, D in varying order), so exact-duplicate detection misses them. The suggested mitigation is a stuck handler that fires when state hasn't changed in k steps — [AWS builder: agent failure modes](https://builder.aws.com/content/3HJsZwEzpYmgRLuRPNGZxmUtYey/agent-failure-modes-in-long-horizon-tasks) (secondary)
- **AutoGPT anecdote:** One report describes a research loop that made 300+ API calls over about 2 hours with no output. AutoGPT's "continuous mode" could run forever — [DeepWiki awesome-agent-failures](https://deepwiki.com/vectara/awesome-agent-failures/3.2.1-infinite-loop-mechanisms-and-examples) (auto-generated secondary; low confidence)
- **Survey of why autonomous agents fail on tasks:** [arXiv 2508.13143](https://arxiv.org/abs/2508.13143) (not read in full)

### Inferences
- For Wi, goals, milestones and tasks should be typed rows (like CrewAI's Pydantic state) mutated by narrow tools: `create_goal`, `update_task_status`, `schedule_checkin`. The LLM should not regenerate the whole plan each turn, which is the BabyAGI failure mode. Every proactive run needs hard bounds, which fits Wi's existing $5/day LLM budget and recursion limits.

### Gaps
- **Not researched in this session:** AutoGen (Microsoft; now merged into Microsoft Agent Framework per my training data, unverified), OpenAI Agents SDK (Sessions), Google ADK (Session/State/MemoryService) and Plandex (plans with diffs/branches). No sourced findings, so the report writer should not make specific claims about them from these notes.
- I found no primary AutoGPT postmortem.

## Open-source habit/goal-coaching LLM bots on GitHub

### Takeaway
The OSS coaching bots are small, hobby-scale Telegram projects: SQLite, fixed morning/evening schedules (APScheduler or a loop), an LLM for reflection and pattern detection, and goals as simple rows or spreadsheet columns. None offers a sophisticated goal data model worth copying. Their value is in the interaction pattern: morning intent, evening rating, weekly pattern analysis, repeat-goal callouts.

### Cited Findings
- **MSizzle/Goaltender:** 0 stars, 2 commits, ©2026. It is a Python 3.11 Telegram bot with modules `bot, config, db, main, memory, messages, scheduler, sheets`. It reads weekly goals from a Google Sheet, one row per week, treating columns with "goal" in the header as goals and Reflection/Gratitude/Energy/Lessons as other columns. Monday sync runs a pattern analysis. The morning message shows goals and asks today's focus; the evening asks for reflection and a progress rating per goal (`MORNING_HOUR=8`, `EVENING_HOUR=20`, `USER_TIMEZONE`). It flags goals repeated two or more weeks in a row with a direct callout. Claude analyses the full multi-week history. Storage is SQLite (`bot_data.db`), with a pause/resume flag, and Railway deployment is documented — [GitHub MSizzle/Goaltender](https://github.com/MSizzle/Goaltender)
- **JOCKO:** GPT-4o, Telegram, SQLite, APScheduler and Garmin Connect data — [JOCKO write-up](https://mgreenhough.github.io/KHORTECH_Projects/2026/04/04/Jocko_AI_Coach/)
- **Telegram accountability bot:** checks in daily; each user gets an isolated container for memory — [DEV: Telegram accountability bot](https://dev.to/reeddev42/i-built-a-telegram-accountability-bot-that-checks-in-on-you-daily-5gbo); [DEV: AI accountability coach](https://dev.to/kevincoto/building-an-ai-accountability-coach-that-knows-your-habits-28fh)
- **Other repos:** `austinagii/Coach` and `ai-coach/agent` exist; details not verified — [austinagii/Coach](https://github.com/austinagii/Coach); [ai-coach/agent](https://github.com/ai-coach/agent)
- **Verified-progress pattern:** Check external evidence (e.g. GitHub commits via API) and escalate when there's no activity, rather than relying on self-report — [DEV: AI agents as accountability partners](https://dev.to/turtleand/ai-agents-as-accountability-partners-4jn) (secondary)

### Inferences
- The proven loop is: **weekly plan, then daily morning intent, then evening progress rating per goal, then weekly LLM pattern review** with repeat-goal or stall callouts. Wi could pull evidence from its Gmail and Calendar connectors, e.g. a calendar event "gym" happened, to reduce reliance on self-report.

### Gaps
- I found no well-starred (>1k) OSS goal-coaching LLM agent.
- I didn't search for "LLM health coach" separately.

## Concrete data models: goals, milestones, tasks, todos, status, schedules

### Takeaway
No surveyed framework ships a first-class "Goal/Milestone" schema. Each builds the pieces from primitives:
- todo lists in state (`pending/in_progress/completed`)
- memory blocks (label/description/value/limit)
- temporal facts (validity windows, invalidation)
- schedule records (`at`/`every`/`cron` + tz + active hours)
- typed flow state (Pydantic + id)

### Cited Findings
- **Todo item:** status ∈ {pending, in_progress, completed}, held in agent state — [Deep Agents overview](https://docs.langchain.com/oss/python/deepagents/overview)
- **Memory block:** {label, description, value, limit, read_only}; can be shared across agents — [Letta memory blocks](https://docs.letta.com/guides/agents/memory-blocks)
- **Temporal fact:** an edge with a validity window, invalidated rather than deleted, linked to source episodes; Pydantic custom types — [Graphiti](https://github.com/getzep/graphiti)
- **Schedule:** `{"kind":"at"|"every"|"cron"|"on-exit"|"stream", ..., "tz"}`, plus per-job `activeHours`, `idleOnly`, `delivery.target`, `skipIfScratchEmpty`, `--delete-after-run` — [OpenClaw schedules](https://docs.openclaw.ai/automation/cron-jobs/schedules); [OpenClaw heartbeat](https://app.unpkg.com/openclaw@2026.11.13/files/docs/gateway/heartbeat.md)
- **Standing intent:** event-conditioned and distinct from time-based schedules (`intent` tool) — [OpenClaw memory](https://docs.openclaw.ai/concepts/memory)
- **Flow state:** a Pydantic model with an auto UUID `id`, persisted snapshots, resume by id — [CrewAI Flows](https://docs.crewai.com/en/concepts/flows)
- **BabyAGI task:** a dict with a task name, list reordered by an LLM each loop — [babyagi_archive](https://github.com/yoheinakajima/babyagi_archive)
- **Goaltender goals:** columns in a weekly spreadsheet row, with per-goal evening progress ratings — [Goaltender](https://github.com/MSizzle/Goaltender)

### Inferences
These sources suggest a schema for Wi, synthesized by me and not taken from any one project:
- `goals(id, user_id, title, why, target_metric, target_value, unit, deadline, status[active|paused|done|dropped], created_at, superseded_by)`
- `milestones(goal_id, title, due_at, status)`
- `tasks(goal_id, milestone_id, title, status[pending|in_progress|completed|skipped], due_at, recurrence)`
- `checkins(goal_id, schedule_kind[at|every|cron], cron_expr, tz, active_hours, next_run_at, last_run_at, delivery)`, polled by Wi's existing worker
- `progress_logs(goal_id, ts, value, note, source[user|calendar|gmail])`
- A compact "active goals" summary injected into the system prompt, Letta-block style with a char limit
- Changes to goal facts kept as history, Graphiti-style, not overwritten

### Gaps
- I didn't verify the OpenAI Agents SDK, Google ADK or AutoGen state/memory schemas.
- I didn't verify Plandex's plan model (plans, branches, context) in this session.
