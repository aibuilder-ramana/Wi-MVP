# Durable, Scheduled, Long-Running Agent Workflows and Proactive WhatsApp Messaging (for Wi)

Context: Wi runs on Python, FastAPI, LangGraph `create_react_agent` with a Postgres checkpointer, Postgres, and Redpanda (Kafka), on a single Railway replica. It already has a "nudges" worker that polls Postgres. Cloud Tasks and Cloud Scheduler were rejected, and the LLM budget is $5/day. Research date: 2026-12-06. About 18 tool calls; several vendor claims come only from secondary sources, and these are flagged.

## Q1. LangGraph persistence, interrupts/HITL, Command resume, durability modes, Platform crons and double texting: what works self-hosted and what is platform-only?

### Takeaway
Everything needed to *pause and resume* a goal conversation works self-hosted in open-source LangGraph: Postgres checkpointer, `interrupt()`, `Command(resume=...)`, and the `durability` modes. Nothing in OSS LangGraph *wakes a thread up at a time*. Cron jobs and double-texting strategies (reject/enqueue/interrupt/rollback) are LangSmith Deployment (Agent Server) features, so Wi has to build both itself: the existing poller covers scheduling, and a per-thread lock or queue covers double texting.

### Cited Findings
- Checkpointers store a thread's graph state as checkpoints and are meant for "short-term, thread-scoped memory". They support conversation continuity, human-in-the-loop, time travel and fault tolerance. Stores hold cross-thread long-term memory, such as preferences. — [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/durable-execution)
- With PostgresSaver, "Keep `thread_id` values under 255 characters". Checkpoints build up over long conversations, so the docs suggest pruning old ones. InMemorySaver loses state on restart. — [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/durable-execution)
- `interrupt(value)` suspends the graph, the checkpointer saves state, and "the graph then waits indefinitely". You resume by invoking again with `Command(resume=...)` and the same `thread_id`; the resume value becomes the return value of `interrupt()`. — [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- On resume, the node **restarts from its beginning**, so code before `interrupt()` runs again. Side effects before an interrupt must be idempotent or moved after it. Don't wrap `interrupt()` in a bare try/except, because it works by raising. Resume values match interrupts by position, so the order must be stable. For validation retries, call interrupt once per node and loop with a conditional edge. A checkpointer and a `thread_id` are required. `langgraph>=1.2.12` adds `response_schema` on `interrupt()`. — [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- The `durability` modes are `sync` (checkpoint written before the next step), `async` (the write overlaps the next step, with a small risk of losing a checkpoint on crash) and `exit` (saved only when the graph finishes, errors or interrupts). They replaced `checkpoint_during` in v0.6.0. — [LangGraph durable execution docs](https://docs.langchain.com/oss/python/langgraph/durable-execution.md); [Durability reference](https://reference.langchain.com/python/langgraph/types/Durability). Sources disagree on which mode is the default (some third-party guides say sync, forum posts say async). A forum report says that under `async` an interrupt can lose the last write. — search summary of [LangChain forum](https://forum.langchain.com/t/migrating-from-asyncshallowpostgressaver/1634.md)
- Double texting has four strategies. **Reject** refuses new runs while one is active. **Enqueue** is the default in Agent Server and queues new input. **Interrupt** halts the first run, and partial tool calls may need cleanup. **Rollback** undoes the first run and restarts with the new input. Double texting is a LangSmith Deployment feature, "not available in the LangGraph open source framework." — [LangSmith double texting](https://docs.langchain.com/langsmith/double-texting); [rollback](https://docs.langchain.com/langsmith/rollback-concurrent.md); [reject](https://docs.langchain.com/langsmith/reject-concurrent.md)
- A user forum report (Aug 2025) says double texting with interrupt did not behave as documented. — [LangChain forum](https://forum.langchain.com/t/double-texting-with-interrupt/1404.md)
- Platform cron jobs run in the background, and **all schedules are interpreted in UTC**. Stateless crons create a new thread on every run. The docs warn to delete unneeded crons because they keep incurring LLM charges. — [LangGraph Platform cron jobs](https://docs.langchain.com/langgraph-platform/cron-jobs)

### Inferences
- For Wi, the "wait weeks for a user reply" primitive is already present: an `interrupt()` in the goal graph plus the Postgres checkpointer. A reply that arrives on WhatsApp resumes the thread with `Command(resume=reply)`. The wait costs nothing because no process is held open.
- `create_react_agent` is a prebuilt loop. A deterministic goal state machine (intake → plan → scheduled check-in → wait → evaluate) is cleaner as a small custom StateGraph or plain code, with the ReAct agent reserved for free-form replies.
- Because UTC-only crons are platform-only and timezone handling matters for user-local check-ins, a home-grown `next_run_at` table is the better choice anyway.
- Self-hosted double texting: hold a per-user advisory lock (`pg_try_advisory_xact_lock(hash(user_id))`) or claim a row in a per-thread inbox table. New WhatsApp messages that arrive during an active run go into an "enqueue" table and are folded into the next turn, which mimics the platform's Enqueue default.
- For durability, use `sync` (or at least explicit checkpointing) on turns that send WhatsApp messages. Otherwise a crash after a send but before the checkpoint replays the send, so the send needs an idempotency key anyway (see Q3).

### Gaps
- The default durability mode in the current langgraph release could not be confirmed from the primary doc.
- I did not verify whether Platform crons respect double-texting strategies.

## Q2. Temporal, Inngest, Restate, DBOS, Hatchet, Trigger.dev compared with a home-grown Postgres scheduler

### Takeaway
DBOS is the only option that matches Wi's constraints: an in-process Python library that keeps workflow state in Wi's existing Postgres, with durable sleep, `recv` with timeout (wait for a reply), scheduled workflows, queues, and workflow IDs as idempotency keys, and no new service. Temporal is the most mature, and its OpenAI Agents SDK integration has been GA since March 2026, but it adds a server cluster. Inngest, Trigger.dev and Restate add an external engine or SaaS. A home-grown `next_run_at` poller stays the cheapest option for daily check-ins and can be extended rather than replaced.

### Cited Findings
- **DBOS:** `DBOS.sleep()` is durable: "DBOS saves the wakeup time in the database." `DBOS.recv(topic, timeout_seconds=...)` waits for a message or a timeout. Workflow IDs set through `SetWorkflowID` "act as an idempotency key", and `workflow_id_reuse_policy="reject"` raises on reuse. After a crash, DBOS "resumes the workflow from the last completed step". Steps run at least once and never re-run after completing. Workflows must be deterministic, with time, randomness, API calls and DB access inside steps; a mismatch raises `DBOSStepNondeterminismError`. An uncaught exception sets status `ERROR` and the workflow is not recovered. Long sleeps with `suspend=True` need the Enterprise Extensions. Queues give concurrency and flow control. — [DBOS workflow tutorial](https://docs.dbos.dev/python/tutorials/workflow-tutorial)
- DBOS is an embedded library that stores state in your Postgres with no separate server. DBOS's own comparison claims it is "2-10x less expensive than running Temporal" (vendor claim). — [DBOS vs Temporal](https://docs.dbos.dev/explanations/comparing-temporal); [dbos.dev compare](https://dbos.dev/compare/dbos-vs-temporal)
- **Temporal:** The OpenAI Agents SDK integration for Python became GA on March 23, 2026. The agent loop runs in the Workflow, and each model call becomes an Activity because the plugin redirects `Runner.run`. It requires Python 3.10+ and Temporal Python SDK ≥1.33.0. MCP servers are outside Temporal's durability. — [Temporal docs: OpenAI Agents SDK](https://docs.temporal.io/develop/python/integrations/openai-agents); [Temporal blog](https://temporal.io/blog/announcing-openai-agents-sdk-integration); [sandboxes blog](https://temporal.io/blog/introducing-temporal-and-agentic-sandboxes-openai-agents-sdk)
- Self-hosting Temporal means running Temporal Server plus a persistence DB (Postgres, MySQL or Cassandra), optionally Elasticsearch, and typically Kubernetes for production. — secondary: [Render comparison](https://render.com/articles/best-durable-workflow-platforms-for-ai-agents-and-llm-workloads)
- **Inngest:** `step.waitForEvent()` pauses until a matching event arrives (matched with `match` or a CEL `if`) or until the timeout, and returns `null` on timeout. Timeouts accept durations like "7d", absolute dates, or Temporal.ZonedDateTime. A losing `waitForEvent` inside `group.parallel()` keeps the run "Running" until its timeout. — [Inngest waitForEvent reference](https://www.inngest.com/docs/reference/functions/step-wait-for-event)
- **Hatchet:** a Postgres-based engine with a self-hosted control plane and Python/TS SDKs. It can run with "only the Hatchet engine and Postgres", and its README positions durable tasks as a replacement for Temporal or DBOS workflows. — [Hatchet README](https://cdn.jsdelivr.net/gh/hatchet-dev/hatchet@main/README.md); [Hatchet intro](https://www.mintlify.com/hatchet-dev/hatchet/introduction)
- **Restate:** search results had little detail on its storage backend or self-hosting. — [ZenML Temporal alternatives](https://www.zenml.io/blog/temporal-alternatives.md) (secondary)

### Inferences
- Comparison for Wi, single replica on Railway:
  - **Home-grown poller (current):** no new dependencies and fits the team's "worker polls and sends" decision. You must build retries, idempotency and a wait-for-reply state machine yourself, but these are small.
  - **DBOS:** a library inside the existing worker, with state in the same Postgres. It gives durable sleep/recv, scheduled workflows and retries for free. The cost is determinism discipline, plus mixing two persistence models (LangGraph checkpoints and DBOS workflow tables). Workflow code changes during a weeks-long sleep need versioning care.
  - **Temporal:** the most robust option, but it adds a server and a DB on Railway. That is overkill for one replica and a $5/day product.
  - **Inngest and Trigger.dev:** event and step model; need the SaaS or a self-hosted server. Inngest's Python SDK support was not verified here.
  - **Hatchet:** a separate engine service, although it is Postgres-only.
- Weeks-long sleeping workflows are a poor fit for a goal coach whose schedule changes often (user says "move my check-in to 8pm", pauses, changes timezone). A *data-driven* schedule row (`next_run_at`) that is re-computed and updated is easier to change than a workflow parked in `sleep(14d)`, which must be cancelled and restarted. That favors keeping the poller and storing goal state as rows.

### Gaps
- I did not fetch Inngest's maximum sleep duration, its Python SDK and self-hosting status, Trigger.dev specifics, Restate's storage, or DBOS scheduled-workflow syntax (the tutorial links to a separate scheduling page that I did not fetch).

## Q3. Postgres-native scheduling patterns: next_run_at with SKIP LOCKED, pg_cron, procrastinate, pgmq, timezones/DST, idempotency, at-least-once

### Takeaway
A `next_run_at` table claimed with `SELECT ... FOR UPDATE SKIP LOCKED` is the standard pattern and fits the existing nudges worker. Store the user's IANA timezone and the *local* wall-clock time, and compute `next_run_at` in UTC from those each time. Make every send idempotent with a deterministic key such as `(user_id, goal_id, local_date, slot)`. Delivery is at least once, so dedupe at send time.

### Cited Findings
- Procrastinate (a Python Postgres task queue) uses `SELECT ... FOR UPDATE` row locking and Postgres `LISTEN/NOTIFY` to learn about new tasks. — [Procrastinate discussions](https://procrastinate.readthedocs.io/en/main/discussions.html). A third-party table lists its periodic tasks as built-in. — [pq comparison](https://ricwo.github.io/pq/comparison)
- pgmq is an SQS-like queue on Postgres. `pgmq.read(queue, vt, qty)` sets a visibility timeout, so unacked messages reappear, and it supports competing consumers. — [pgmq GitHub](https://github.com/tembo-io/pgmq/)
- PgQue uses pg_cron "or your own scheduler" for ticking, which means pg_cron is a scheduler and not a queue. — [Percona on PgQ/PgQue](https://www.percona.com/blog/pgq-and-pgque-workflow-engines-you-might-need-in-postgresql/)
- DBOS treats a workflow ID as an idempotency key, and the same idea applies to a custom scheduler. — [DBOS](https://docs.dbos.dev/python/tutorials/workflow-tutorial)

### Inferences (standard engineering practice, not sourced in this pass)
- Schema sketch: `checkin_schedule(id, user_id, goal_id, rrule_or_local_time, tz TEXT /*IANA*/, next_run_at TIMESTAMPTZ, status, attempts, last_error, locked_until)`, indexed on `(status, next_run_at)`.
- Worker loop: `BEGIN; SELECT ... WHERE status='active' AND next_run_at <= now() ORDER BY next_run_at LIMIT 50 FOR UPDATE SKIP LOCKED;` → insert an `outbound_message` row with `UNIQUE(idempotency_key)` (`ON CONFLICT DO NOTHING`) → advance `next_run_at` → `COMMIT`. A separate sender delivers rows from the outbox and records the WhatsApp `wamid`. This is a transactional outbox, and it survives deploys and restarts because all state lives in Postgres.
- Timezones and DST: compute the next local occurrence with `zoneinfo` (for example `datetime.combine(local_date, time(9,0), tzinfo=ZoneInfo(tz))`, then convert to UTC). Re-derive after each fire rather than adding 24h, or check-ins drift by an hour across DST. A local time that doesn't exist during spring-forward needs a policy (shift forward). An ambiguous fall-back time needs `fold=0`. Wi already asks users for their time zone (memory: user location), so the IANA tz is available.
- Missed runs after downtime: a catch-up policy should skip stale check-ins older than N hours rather than burst-send (similar to Wi's existing 3-day catch-up idea for sync).
- Waiting for replies: add an `awaiting_reply_until` column. When the user replies, the inbound handler resumes the LangGraph thread (`Command(resume=...)`). If no reply comes, the poller fires a "no-reply" transition at the deadline. Wi's existing `waiting/` and open_items modules already sketch this.
- Retries: use exponential backoff via `next_run_at = now() + 2^attempts * base`, with a dead-letter status after N attempts. On WhatsApp error 131049, wait ≥24h (see Q5).
- pg_cron would need the extension on Railway Postgres (not verified). Procrastinate or pgmq add little over the existing poller at Wi's scale.

### Gaps
- No primary source fetched on SKIP LOCKED semantics or Railway Postgres extension availability (pg_cron, pgmq).

## Q4. Anthropic and OpenAI guidance relevant to a long-running goal coach

### Takeaway
The guidance points the same way: use the simplest system that works. Make scheduled check-ins a deterministic *workflow* (routing and prompt chaining) and use an *agent* only where the user's reply is open-ended. For runs that span weeks, keep durable structured progress state that each fresh session reads first (a progress file or feature list in the Anthropic harness). Don't rely on ever-growing chat history or compaction. Use a separate evaluator for judging progress, and escalate to humans after failure thresholds or for high-risk actions.

### Cited Findings
- "Workflows are systems where LLMs and tools are orchestrated through predefined code paths"; agents "dynamically direct their own processes and tool usage." "Find the simplest solution possible, and only increase complexity when needed." "Agentic systems often trade latency and cost for better task performance." Patterns covered: prompt chaining, routing (small models for easy cases), parallelization, orchestrator-workers, and evaluator-optimizer (best with clear criteria). Tool design advice: "poka-yoke your tools", and the authors "spent more time optimizing our tools than the overall prompt." — [Anthropic, Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
- Long-running harness: each session starts with no memory, and compaction alone was not enough. An initializer agent sets up the environment and creates a progress file plus a JSON feature list (JSON because the model is "less likely to inappropriately overwrite it" than Markdown). Each session works one item at a time and leaves a clean state. A fresh session gets its bearings by reading the progress file, the git log and the feature list, then runs a smoke test. Failure modes: declaring victory early, leaving state broken, and marking items done without verification. — [Anthropic, Effective harnesses for long-running agents](https://anthropic.com/engineering/effective-harnesses-for-long-running-agents)
- The follow-up describes a planner/generator/evaluator split. It distinguishes context resets with structured handoff from compaction, which does not give a clean slate. Agents tend to praise their own output, and a separate skeptical evaluator with explicit criteria is "far more tractable". — [Anthropic, Harness design for long-running apps](https://anthropic.com/engineering/harness-design-long-running-apps) (via search summary, not fetched in full)
- OpenAI guidance: escalate to humans when failure thresholds are exceeded (retry/action limits) and for high-risk or irreversible actions. Guardrails handle automatic checks, human review handles approval decisions, and together they "define when a run should continue, pause, or stop." — [OpenAI guardrails & approvals](https://developers.openai.com/api/docs/guides/agents/guardrails-approvals); [A practical guide to building agents (PDF)](https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf) (guide text not fetched; failure-threshold point is from secondary summaries)

### Inferences
- Goal coach mapping:
  - **Goal record = feature list.** Store a structured JSON or row state per goal (milestones, status, last check-in, streak, the user's own words). The coach may update only specific fields.
  - **Fresh-session bearings.** Each check-in builds context from that record plus the last N exchanges, not the whole multi-week thread. This keeps tokens flat over months.
  - **Routing.** A cheap classifier on the user's reply (done / partial / skip / reschedule / chat) sends 80%+ of replies to deterministic handlers. Only "chat" goes to the ReAct agent.
  - **Evaluator.** Weekly progress review uses a separate grading prompt with explicit criteria.
- Context resets fit LangGraph threads: start a new thread per week or per check-in, seeded with a structured summary. Don't keep one thread growing for months, since checkpoint growth is a known issue (Q1).

### Gaps
- Did not fetch Anthropic's context-engineering post or the OpenAI PDF in full.

## Q5. WhatsApp Business Platform rules for proactive check-ins

### Takeaway
Pricing is per *delivered* message (since July 1, 2025), by category and recipient country. Free-form messages (including interactive buttons and lists) are allowed only inside the 24h customer service window, which resets on each user message. Outside the window a check-in must be an approved template. A non-promotional check-in about the user's own goal or account can plausibly be **utility**, but any persuasive or engagement-driving wording makes it **marketing**. Marketing is subject to adaptive per-user caps (error 131049) and is not delivered to US (+1) numbers. Since **October 1, 2026**, service messages (free-form replies) are charged beyond 1,000 free per number per month, which ended the "free inside the window" assumption.

### Cited Findings
- Per-message pricing took effect July 1, 2025, replacing conversation pricing. Only delivered business-to-user messages are charged, and user-to-business messages are free. Rates vary by category and by recipient country code. — [Meta WhatsApp pricing](https://developers.facebook.com/docs/whatsapp/pricing)
- Template categories are Marketing, Utility and Authentication, and templates can be sent anytime. Non-template categories are Service, plus Meta Business Agent (added July 1, 2026, billed per token at $2.00 per million tokens, "roughly 4–5 cents per message"). Non-template messages can only be sent in an open CSW. — [Meta pricing](https://developers.facebook.com/docs/whatsapp/pricing)
- The CSW is 24h, opens when a user messages or calls, and resets with each new user message. Outside it, only templates are allowed. — [Meta pricing](https://developers.facebook.com/docs/whatsapp/pricing)
- Service messages were free from Nov 1, 2024. **Charging resumed Oct 1, 2026.** Each business phone number gets 1,000 free service messages/month with no rollover. Without a payment method, service messages beyond the free tier aren't delivered. The page also says "AI Providers are excluded from the October 2026 service pricing update". — [Meta pricing](https://developers.facebook.com/docs/whatsapp/pricing)
- Utility messages sent inside an open CSW were free but **become charged Oct 1, 2026** (per the fetch summary of the pricing page; verify against the live rate card). — [Meta pricing](https://developers.facebook.com/docs/whatsapp/pricing)
- The free entry point window opens from Click-to-WhatsApp ads and lasts up to 7 days, with all template categories free during it. — [Meta pricing](https://developers.facebook.com/docs/whatsapp/pricing)
- Volume tiers apply to utility and authentication only, per market, and reset monthly. Pricing changes happen only on Jan 1, Apr 1, Jul 1 or Oct 1, with ≥1 month notice. Jan 1, 2026 brought rate updates for India marketing and North America utility/auth. Jan 1, 2027 brings USD, INR and IDR rate card updates. A max-price feature exists for the Marketing Messages API (2026). — [Meta pricing](https://developers.facebook.com/docs/whatsapp/pricing)
- A utility template must be **non-promotional** ("not containing any promotional or persuasive intent") and either specific to or requested by the user (their order, account, services or transactions) or essential, such as safety. Utility templates are "typically triggered by a user action or request." A utility example is "Daily update for account ending in {{four_digit_number}}: Your available balance is {{amount}}." Mixed utility and marketing content is classified as marketing, as is vague content (only a placeholder, or "Congratulations!"). — [Meta template categorization](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/template-categorization)
- Meta auto-recategorizes miscategorized templates monthly (since June 2024), with stricter enforcement from March to April 2025. Letting WhatsApp change the category to marketing is now default behavior. Sources disagree on the appeal window (60 vs 45 days). — [Twilio changelog](https://www.twilio.com/en-us/changelog/whatsapp-reclassifications); [Wati](https://support.wati.io/en/articles/15932488-best-practices-to-reduce-whatsapp-utility-to-marketing-template-reclassification); [Qiscus](https://support.qiscus.com/hc/en-us/articles/1747210550039-How-to-Appeal-a-WhatsApp-Template-Category)
- Per-user marketing limits: every delivered marketing template counts. The limit is adaptive, based on the user's marketing read rate and how much they hear from friends, family and businesses. Marketing sent *inside* a CSW opened by the user's reply does not count. If capped, the webhook reports `failed` with error **131049**. Wait ≥24h before resending, because repeated retries can block attempts to that user for up to 24h. Marketing templates are **not delivered to US +1 numbers**. — [Meta per-user marketing limits](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/marketing-templates/per-user-limits/)
- Third parties disagree on whether the cap counts marketing from all businesses or only yours. Meta describes it as adaptive and based on the user's overall messaging. — [Wati on 131049](https://www.wati.io/en/blog/whatsapp-error-131049/); [Meta](https://developers.facebook.com/documentation/business-messaging/whatsapp/templates/marketing-templates/per-user-limits/)

### Inferences
- **Daily check-in design within these rules:**
  1. If the user messaged within the last 24h, send a free-form interactive message (reply buttons such as Done / Partly / Skip / Move time). It is billed as a service message, which is free under 1,000/month per number and paid after that since Oct 2026.
  2. Otherwise send a **utility** template phrased as a factual account update the user asked for, for example "Your daily check-in for goal '{{goal}}' (set by you on {{date}}). Did you do {{task}} today?", with quick-reply buttons. No motivational or promotional language, no "come back" or "you're missing out", because that risks reclassification to marketing, per-user caps, and no delivery to US numbers.
  3. When the user taps a button, a 24h window opens, and the follow-up conversation that day is service or free-form.
- "Check-ins the user explicitly scheduled" fits the "requested by the user / tied to their service" utility criterion best. Store explicit opt-in (time, frequency, channel) in Postgres as evidence, and offer "stop" and "pause" buttons.
- Handle failure webhooks (131049 for marketing; also expired-window errors) in the outbox. On 131049, set `next_attempt >= now()+24h` or skip that day.
- Cost per user: at most 1 template per day outside the window. Prefer to time the check-in while a window is open, for example by anchoring it shortly after the user's last organic message. Coalesce reminders, check-ins and nudges into one message per day.
- The "Meta Business Agent" category (per-token pricing) applies only if Wi used Meta's own AI agent product. It does not apply to Wi's own LLM replies, which are normal service messages.

### Gaps
- Exact per-country rate numbers (e.g. India utility vs marketing in USD/INR) were not fetched. Check the rate card linked from the pricing page.
- Interactive message types (reply buttons max 3, list messages max 10 rows), template quick-reply button limits, and WhatsApp Flows specifics were not verified in this pass.
- Explicit opt-in policy wording (WhatsApp Business Messaging Policy) was not fetched.
- I found no sources describing how specific competitor bots implement daily check-ins.
- The "utility within CSW charged from Oct 1, 2026" claim comes from a model summary of the pricing page. Confirm it on the live page.

## Q6. Cost control for per-user daily check-ins

### Takeaway
Most daily check-ins need **zero** LLM calls. Use deterministic templates, button replies parsed in code, and schedule math in Python. Spend the LLM budget only on free-text replies (with a fast-tier classifier first) and on a weekly per-goal evaluation, which fits a $5/day cap.

### Cited Findings
- Routing lets smaller models handle easy queries and larger ones hard cases. Workflows ("predefined code paths") are preferred unless flexibility is needed, and agentic systems trade cost and latency for performance. — [Anthropic, Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
- LangGraph Platform docs warn that crons "can keep incurring LLM charges" if not deleted, so scheduled LLM runs need lifecycle management. — [LangGraph cron jobs](https://docs.langchain.com/langgraph-platform/cron-jobs)
- WhatsApp charges only delivered business-to-user messages, so inbound replies are free. — [Meta pricing](https://developers.facebook.com/docs/whatsapp/pricing)

### Inferences
- Cost ladder per check-in:
  1. **Send:** template or interactive message with static text and goal fields filled from the DB (no LLM).
  2. **Reply via button:** button id → deterministic state update (no LLM). Wi's open-items button-ID convention (`oi:<ref>:<code>`) can be reused, for example `ck:<goal_id>:<date>:done`.
  3. **Free-text reply:** one fast-tier structured-output classification call (the user's rule is no regex, so use a narrow LLM call). Only escalate to the full ReAct agent for real conversation.
  4. **Weekly review:** one call per active goal, which can be batched off-peak (provider batch APIs typically discount; not verified here).
- Budget math (illustrative): with a few hundred tokens per fast-tier classification, thousands of check-in replies per day stay within a few dollars. The main risk is runaway ReAct loops, so cap steps and route through the existing `llm_gateway/budget.py` with `LLMUsage(feature="goal_checkin", user_id)`.
- Keep per-goal context small with a structured goal record plus the last few turns, which follows the harness guidance in Q4. This stops token cost from growing linearly with weeks of history.
- WhatsApp cost likely exceeds LLM cost per check-in: one utility template per user per day outside the CSW, at country rates. Prefer in-window interactive messages and merge all daily pings into one.

### Gaps
- Current model per-token prices and batch discounts were not researched in this pass.
- No measured per-check-in token counts for Wi.
