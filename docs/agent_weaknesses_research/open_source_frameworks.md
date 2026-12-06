# How agent frameworks handle dialogue management for task-oriented assistants (for Wi)

Scope: pending actions, human-in-the-loop approval, conversation repair, digressions, slot filling and several open questions at once, plus memory write and forget policies. Researched 2026-12-07 from primary docs where they could be reached. Pages that failed to load, or answers that came from the fetch model's own knowledge instead of the page, are marked as unverified or listed under Gaps.

## 1. Rasa CALM: flows, the dialogue stack, conversation repair, the command generator

### Takeaway
Rasa CALM matches Wi's split most closely. An LLM turns each message into a list of typed **commands**, and deterministic code (flows plus a dialogue stack) decides what happens next. Every way a user can leave the happy path is a named, overridable **pattern flow** that is pushed onto the stack. The parts Wi lacks are the explicit stack, a fixed command vocabulary, and a named handler for each repair case.

### Cited Findings
- Rasa's stated split: the LLM works out what the user wants, and deterministic logic decides the next step. Business logic lives in flows, which define the information to collect, the API calls, and the branching. — [Rasa CALM product page](https://rasa.com/calm); [Rasa Learning: Intro to CALM](https://learning.rasa.com/rasa-pro/introduction-to-calm)
- Rasa's blog: "The dialogue understanding and conversation repair components in CALM keep your business logic pure." Repair starts "if the user does something other than providing the information you requested." — [Rasa blog: Put next-gen assistants in production with CALM](https://rasa.com/blog/how-to-put-next-generation-ai-assistants-in-production-today-with-calm)
- The LLM can only "suggest the next steps but not execute them". Each command "can only leverage existing flows and knowledge bases." Conceptual command set: `start flow`, `cancel flow`, `clarify flows`, `set slot`, `correct slot`, `chitchat`, `knowledge answer`, `human handoff`. — [Rasa docs: Dialogue understanding](https://rasa.com/docs/learn/concepts/dialogue-understanding)
- The command generator returns a **sequence of commands, one per line**. The docs' example "yes. Oh what's my balance?" produces a `SetSlot` followed by a `StartFlow`, so one message can carry an answer and a new request. When a flow starts together with slot values, the start-flow line comes first. Current prompt templates also include `disambiguate flows`, `search and reply`, `cancel flow` (only when the user explicitly asks), `repeat message`, and `continue agent` / `restart agent` for templates with agent support. — [Rasa docs: LLM command generators](https://rasa.com/docs/reference/config/components/llm-command-generators/)
- `SetSlot` also covers corrections of earlier values. The GPT-5.x prompt tells the model **not to validate** values ("The system will handle validation errors later"), so extraction and validation are separate steps. — [Rasa docs: LLM command generators](https://rasa.com/docs/reference/config/components/llm-command-generators/)
- A cheap deterministic layer runs first. When the NLUCommandAdapter (intent classifier or button payload) and the LLM conflict, the NLU command wins on `StartFlow` and on `SetSlot` for the same slot. With `minimize_num_calls` (on by default), the LLM call is skipped entirely if the NLU adapter already issued a `StartFlow` or a `SetSlot` for the active collect step. — [Rasa docs: LLM command generators](https://rasa.com/docs/reference/config/components/llm-command-generators/)
- Generator variants: `CompactLLMCommandGenerator` is the general default. `SearchReadyLLMCommandGenerator` favours flows over knowledge questions and small talk. **`SingleStepLLMCommandGenerator` and `MultiStepLLMCommandGenerator` are deprecated and will be removed in Rasa 4.0.0.** — [Rasa docs: LLM command generators](https://rasa.com/docs/reference/config/components/llm-command-generators/)
- Repair patterns, each a flow that is pushed onto the stack and can be overridden by defining a flow with the same name:
  - `pattern_correction`: runs `action_correct_flow_slot`, then `utter_corrected_previous_input`, unless the correction only resets a slot.
  - `pattern_cancel_flow`: "Okay, stopping {{context.canceled_name}}."
  - `pattern_clarification`: `action_clarify_flows` lists the candidate flows.
  - `pattern_chitchat`: by default replies with `utter_cannot_handle`; free-form replies are opt-in.
  - `pattern_cannot_handle`: used when command generation fails.
  - `pattern_skip_question`: asks the user to complete the step anyway.
  - `pattern_human_handoff`
  - `pattern_continue_interrupted`
  - `pattern_internal_error`: covers input that is too long or empty.
  - `pattern_completed`: "can I do something else?"
  - `pattern_collect_information`: validates, then re-asks.
  - `pattern_validate_slot`: runs `action_run_slot_rejections`.
  - `pattern_repeat_bot_messages`: resends the bot messages since the last user turn.
  - `pattern_user_silence` (voice): repeat once, then ask "are you still there", then hang up.
  - `pattern_external_agent_processing`: answers `utter_agent_busy` while a background task runs.
  - `pattern_code_change`: runs `action_clean_stack` after a bot update.

  — [Rasa docs: Patterns reference](https://rasa.com/docs/reference/primitives/patterns/)
- Interruption and resume: patterns "interrupt another flow", so they should stay short. If **one** flow was interrupted, the assistant asks "Would you like to continue with {{context.interrupted_flow_options}}?" If **several** were interrupted, it asks which one to continue, and the user can say "none". Yes runs `action_continue_interrupted_flow`; anything else runs `action_cancel_interrupted_flows`. — [Rasa docs: Patterns reference](https://rasa.com/docs/reference/primitives/patterns/)
- The correction pattern can branch on `context.is_reset_only` and `context.corrected_slots`. The docs show an override that asks the user to confirm a correction before it is applied. — [Rasa patterns docs](https://www.rasa.com/docs/reference/primitives/patterns) (search snippet); [Rasa forum: Confused on pattern_correction](https://forum.rasa.com/t/confused-on-pattern-correction/64298)
- Slot lifetime: slots filled by collect steps are cleared when the flow ends unless they are persisted. The per-step `reset_after_flow_ends` has been **deprecated since 3.11.0** in favour of the flow-level `persisted_slots`, and using both in one flow is a validation error. — [Rasa docs: flows](https://www.rasa.com/docs/reference/primitives/flows) (search snippet)
- Rasa's research paper on this approach: [Task-Oriented Dialogue with In-Context Learning (arXiv 2402.12234)](https://arxiv.org/pdf/2402.12234)

### Inferences
- Wi's reply router already plays the role of a command generator: it maps one message to several answer codes, modify, which-one, ack, rubbish or new request. What CALM adds:
  1. A **closed command vocabulary that is executed in order.** For example, "yes, and also remind me…" becomes [answer(item1, yes), new_request(...)].
  2. **Named repair verbs** that Wi's router does not output today: `cancel` (drop all, or drop one item), `correct` (change a value already given for a finished or in-flight item), `skip`, `repeat`, `handoff` / `cannot_handle`, and `chitchat` handled without dropping the waiting items.
  3. Each verb maps to a **code-owned handler with its own fixed reply** ("Okay, stopping X.").
- Copy CALM's "NLU first, LLM second" short-circuit. A WhatsApp button press (`oi:<ref>:<code>`) or an exact "yes"/"no" while exactly one item is waiting should skip the router LLM call entirely, the same way `minimize_num_calls` does.
- Copy the **continue-interrupted rule**. After a digression, re-offer the interrupted item as a yes/no question if it is the only one, or as a pick-list with "none" if there are several. Wi's "parked" items already resemble this. The difference is that Rasa offers to resume **immediately after** the digression finishes, not at some later point.
- A dialogue stack is the missing state object. Wi's waiting rows are a flat set. The stack adds an order (which item is "current") and a resume target. A cheap version is a `stack_position` / `interrupted_by` column on the waiting rows.
- Separating extraction from validation matches Wi's anti-invention check. The extraction prompt should not reject values; code validates them and re-asks through a dedicated "validate slot" path with a counter.

### Gaps
- Several pages returned 404 (dialogue-understanding reference, flow-steps reference, conversation-repair concept page). So I could not confirm:
  - the exact stack-frame model (flow frames vs pattern frames),
  - how a correction rewinds a flow to the step that collected the corrected slot,
  - how `ask_before_filling` interacts with that rewind,
  - what happens when a correction arrives after a flow has completed,
  - how the command processor cleans invalid commands (for example a slot that is not in any active flow, or starting a flow that is already active).
- Command names such as `ChitChatAnswerCommand`, `SkipQuestionCommand` and `HumanHandoffCommand` appear in older Rasa docs and code, but the current command-generator page only lists the prompt-level verbs above.

## 2. LangGraph and LangChain: interrupts, approve/edit/reject, several interrupts at once, time travel, Agent Inbox

### Takeaway
LangGraph's `interrupt()` and `Command(resume=...)` give durable, checkpointed pauses. They can be resumed by interrupt **id**, which suits several approvals open at once. LangChain's `HumanInTheLoopMiddleware` standardises four decisions per tool call: approve, edit, reject and respond. The main hazards are that a node re-runs from its start on resume, and that resume values are matched to interrupts by position.

### Cited Findings
- Core semantics:
  - `interrupt(value)` saves state through the checkpointer and pauses.
  - The value passed to `Command(resume=...)` becomes the return value of `interrupt()`.
  - Resuming requires the same `thread_id`.
  - On resume, **the whole node restarts from the beginning**, so code before `interrupt()` runs again and must be idempotent. Non-idempotent writes belong after the interrupt or in a separate node.

  — [LangGraph docs: Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- **Several simultaneous interrupts** (parallel branches) can be resumed in one call with a map from interrupt id to answer: `Command(resume={i.id: answer_for(i.value) for i in pending_interrupts})`. Within one node, resume values are matched **by position**. The docs' rules:
  - Do not skip interrupts conditionally.
  - Do not loop over data that can change.
  - Do not wrap `interrupt()` in a bare try/except, because the pause works by raising an exception.
  - Pass only serializable values.

  — [LangGraph docs: Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- The documented pattern for re-asking until the input is valid: do **not** loop `while True` around `interrupt()`. Instead, store `pending_question` in state, interrupt exactly once per node run, and use a conditional edge that routes back to the same node until the value is valid. — [LangGraph docs: Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- Tool-level approval: call `interrupt()` inside the tool. The resume dict can approve, cancel, or override the call's arguments. — [LangGraph docs: Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- `HumanInTheLoopMiddleware` (LangChain v1):
  - `interrupt_on={tool: True | False | InterruptOnConfig}`.
  - `InterruptOnConfig` has `allowed_decisions` (any of approve, edit, reject, respond), a `description` (static string or callable), and a `when` predicate (langchain>=1.3.3) that must be deterministic because it re-runs on resume.
  - **approve** runs the tool with the original arguments. **edit** runs it with `edited_action`. **reject** skips the tool and returns feedback to the model; the default message tells the model not to retry unless the user asks. **respond** returns the human's text as a successful tool result and is meant only for "ask user" tools.
  - Batched mode raises one interrupt per model turn with `action_requests` and `review_configs`, and decisions are matched by position. Per-call mode (`interrupt_mode="per_call"`, langchain>=1.4.6) raises one interrupt per call, resumed by interrupt id.
  - After an edit, the model is told that a reviewer changed the call (`edit_notice`).

  — [LangChain docs: Human-in-the-loop](https://docs.langchain.com/oss/python/langchain/human-in-the-loop)
- Time travel:
  - `get_state_history(config)` lists checkpoints, newest first.
  - `graph.invoke(None, checkpoint.config)` replays from a checkpoint; nodes after it run again.
  - `update_state(old_config, values=...)` **forks** a new checkpoint and does not roll the thread back.
  - **Interrupts are always re-triggered** on replay or fork. Forking between two interrupts keeps the earlier answers and asks only the later question again.

  — [LangGraph docs: Time travel](https://docs.langchain.com/oss/python/langgraph/use-time-travel)
- Agent Inbox:
  - A `HumanInterrupt` has `action_request` (name, args), `config` (`allow_ignore`, `allow_respond`, `allow_edit`, `allow_accept`) and `description` (markdown).
  - A `HumanResponse` has type accept, edit, response or ignore.
  - **The agent-inbox repository is archived and read-only.** Its schema lives on in the middleware's decision types.

  — [GitHub: langchain-ai/agent-inbox](https://github.com/langchain-ai/agent-inbox)

### Inferences
- Wi's drafted write actions, which need an explicit yes and are carried out in code, already follow the middleware model. Three things are worth copying:
  - **(a) Allowed decisions per action.** Set approve, edit, reject or respond on each tool kind, and render WhatsApp buttons from that list.
  - **(b) Reject with a reason that goes back to the agent.** The default "don't retry unless asked" text stops the model from re-drafting the same action.
  - **(c) An "edited by user" notice** in the tool result after a modify.
- Wi keeps waiting items in its own Postgres rows instead of in LangGraph interrupts. That is defensible:
  - Interrupts pin the thread. While one is pending, a new unrelated message must either resume it or be handled outside the graph.
  - Resuming is fragile when matched by position.

  If Wi ever moves to interrupts, it should use per-call, id-keyed resumes, which correspond to Wi's item ids in button payloads.
- Wi's re-ask loops (missing details, validation) should follow the documented `pending_question` in state plus a counter, not loops inside a node.
- Time travel could support "undo that" for state changes made within the conversation. It cannot undo external side effects such as a sent email. Undo for those needs compensating actions.

### Gaps
- I did not fetch LangChain's "ambient agents" course or blog, so its notify / question / review interaction categories are not verified here.

## 3. OpenClaw: approvals, scheduled jobs, standing orders and intents, memory

### Takeaway
OpenClaw is the closest product analogue: a personal agent that delivers through chat. It separates **when** work runs (cron and heartbeat jobs) from **under what authority** it runs (standing orders, with approval gates and escalation rules). Its approvals carry ids, offer allow-once, allow-always or deny, and **deny on timeout**. Memory is plain Markdown on disk, with a flush before compaction and a background "dreaming" step that promotes items into long-term memory.

### Cited Findings
- Exec approvals:
  - Modes: `tools.exec.mode` is one of deny, allowlist, ask, auto or full. The older fields `security` and `ask` (off, on-miss, always) still exist.
  - **Allow always** stores an allowlist entry bound to the exact argv and working directory.
  - On timeout, or when no approval UI is reachable, `askFallback` applies, and it defaults to **deny**.
  - If the turn is closed or cancelled, a late approval cannot restart it.
  - Each approval has an id that appears in outcome messages ("Exec denied (gateway id=...)").
  - Matrix clients get reaction shortcuts (allow once, allow always, deny) with `/approve ...` kept as a text fallback.
  - **Chat channels never receive approvals for cron runs**, and denials for cron and subagent sessions are not posted back.

  — [OpenClaw docs: Exec approvals](https://docs.openclaw.ai/tools/exec-approvals)
- Approvals from cron runs receive a **scoped standing grant** instead of a JSON allowlist entry. Approval state is stored in SQLite. — [OpenClaw CLI: approvals](https://docs.openclaw.ai/cli/approvals.md) (search snippet)
- Standing orders give "permanent operating authority". Each program defines:
  1. Scope: what the agent may do.
  2. Triggers: schedule, event or condition.
  3. Approval gates: what needs human sign-off.
  4. Escalation rules: when to stop and ask.

  They live in `AGENTS.md`, which is injected into every session. Cron prompts point back to them ("Execute daily inbox triage per standing orders"). "Standing orders without triggers become suggestions." Example rules from the docs:
  - "Never retry indefinitely - 3 attempts max, then escalate."
  - "Failed processing after 2 retries: report failure, do not guess."
  - All posts need owner review for the first 30 days, then fall under standing approval.

  — [OpenClaw docs: Standing orders](https://docs.openclaw.ai/automation/standing-orders)
- Automations:
  - The built-in scheduler "persists jobs, wakes the agent at the right time." Jobs can run in the main, current, isolated or a custom session.
  - Output is delivered to a chat channel, a webhook or nowhere.
  - Heartbeat monitoring is being migrated to "ordinary scheduled jobs".
  - Standing intents cover event-triggered work "instead of a schedule".

  — [OpenClaw docs: Cron / automations](https://docs.openclaw.ai/cron)
- Earlier docs describe heartbeat as one batched turn every 30 minutes for inbox, calendar and notification checks, where approximate timing is acceptable. — [OpenClaw automation index (v2026.6.6)](https://app.unpkg.com/openclaw@2026.6.6/files/docs/automation/index.md) (search snippet)
- Memory:
  - Principle: "The model only remembers what gets saved to disk; there is no hidden state."
  - `MEMORY.md` holds curated durable facts and is loaded every session. `memory/YYYY-MM-DD.md` holds daily notes; today's and yesterday's are loaded on `/new`. `USER.md` holds preferences.
  - A **pre-compaction memory flush** (a silent turn, on by default) appends only to the daily note.
  - `memory_search` is hybrid (vector plus keyword).
  - An `intent` tool manages **event-conditioned standing intents**; time-based reminders use scheduled tasks instead.
  - **Dreaming** (on by default) promotes short-term candidates to `MEMORY.md` using score, recall-frequency and query-diversity thresholds. "Untrusted candidates never enter the promotion path." Its summaries go to `DREAMS.md` for human review.

  — [OpenClaw docs: Memory](https://docs.openclaw.ai/concepts/memory)

### Inferences
- Copy for Wi:
  1. **Expire pending approvals to "no" by default.** An expired draft is never executed, and a late "yes" after expiry is refused with a re-offer.
  2. **"Allow always" / standing approval per narrow scope.** Example: "always send reminders to my wife without asking", tied to the exact recipient and action. Prefer graduated trust ("review for the first N, then standing approval") over unscoped auto-approval.
  3. **Retry caps that end in escalation** ("2 tries, then tell me, do not guess"). This is the same idea as Dialogflow and Copilot reprompt limits.
- OpenClaw's split between *standing intents* (event-conditioned) and scheduled reminders (time-based) is useful vocabulary for Wi's goal and nudge work.
- Wi's memory notes say "no daily notes". OpenClaw's design suggests the alternative: a flush to a daily log and gated promotion into long-term memory, without writing long-term memory directly on every turn.

### Gaps
- I could not reach the standing-intents page or the default approval timeout length.
- I found no documentation on how OpenClaw resolves several pending approvals answered by one free-text chat message. Its approvals appear to be id- and button-driven.

## 4. Memory layers: Letta, Mem0, Zep/Graphiti — what to save, edit or forget, and conflicting facts

### Takeaway
The field has moved away from asking the LLM to UPDATE or DELETE memories. **Mem0 (v3, April 2026) switched to ADD-only extraction**, and Graphiti **invalidates** old facts with time ranges instead of deleting them. Letta keeps small always-in-context blocks that the agent edits itself, and consolidates them in the background ("sleep-time" or "dreaming").

### Cited Findings
- Letta blocks:
  - Fields: `label`, `description` (the main signal the agent uses to decide how to read and write the block), `value`, `limit` (characters) and `read_only`.
  - Blocks can be shared across agents; the last write wins.

  — [Letta docs: Memory blocks](https://docs.letta.com/guides/agents/memory-blocks)
- Letta tools:
  - Current tools: `memory_insert`, `memory_replace` (exact match; errors if the text appears more than once) and `memory_rethink` (rewrites the whole block).
  - `core_memory_append` and `core_memory_replace` are **deprecated**.
  - The `memgpt_v2_agent` type is deprecated.

  — [Letta docs: Base tools](https://docs.letta.com/guides/agents/base-tools); [Letta: Memory management](https://docs.letta.com/advanced/memory-management) (search snippets)
- Letta "dreaming" (configured with `/sleeptime`): background subagents review recent conversations and update memory. It runs after N agent steps or on context compaction. An optional "Agent reviews before applying" pass revises proposed edits. Memory is a git-backed MemFS with history and diffs. — [Letta docs: sleep-time / dreaming](https://docs.letta.com/guides/agents/sleep-time-agents)
- Mem0:
  - Memories are added "without overwriting or deleting existing memories"; the Platform is "ADD-only; memories accumulate".
  - `infer=False` stores the input as given and can create duplicates.
  - The `version="v2"` parameter is ignored.

  — [Mem0 docs: Add memory](https://docs.mem0.ai/core-concepts/memory-operations/add)
- Mem0 says the old two-pass reconciliation was slow, "and it was where context got destroyed". After the change, when a fact changes, both facts are kept with temporal context, and retrieval does the ranking. — [Mem0 blog](https://mem0.ai/blog/mem0-the-token-efficient-memory-algorithm); [Mem0 migration guide](https://docs.mem0.ai/migration/); [mem0 issue #4956](https://github.com/mem0ai/mem0/issues/4956) (search snippets; the issue reports that add() no longer emits UPDATE/DELETE after v3)
- Graphiti:
  - Old facts are "invalidated — not deleted" and can still be queried at a point in time ("explicit bi-temporal tracking with automatic fact invalidation").
  - Episodes are the ground-truth stream, and every derived fact traces back to one.
  - Entity and edge types are Pydantic models.
  - **`identity_properties` matches entities by attributes**, for example `entity_types={'Person': Person}` with `identity_properties={'Person': ['email']}` (works on Neo4j and FalkorDB).
  - Node deduplication and edge resolution can be routed to external decision models, with default thresholds of 0.7 (duplicate) and 0.8 (contradiction).

  — [GitHub: getzep/graphiti](https://github.com/getzep/graphiti); [Graphiti overview](https://help.getzep.com/graphiti/getting-started/overview)

### Inferences
- **Directly relevant to Wi's known Graphiti name-merge issue.** Wi's dedup prompt never sees `Person.email`, so different people with the same name get merged. Current Graphiti appears to offer `identity_properties=['email']` for exactly this case. Two things need checking first: the Graphiti version Wi pins, and the graph backend it uses.
- For conflicting facts, the consensus is "keep both, with validity times, and prefer the newest at read time". Destructive LLM-driven edits are the opposite. Wi's preferences and memory tables could add `valid_from` / `superseded_at` columns instead of overwriting rows.
- Letta's per-block `description` and `limit`, together with background consolidation, are a cheap way to keep soul, identity and preferences tidy without paying an extra LLM call on every turn.

### Gaps
- I did not verify Graphiti's exact field names (`valid_at`, `invalid_at`, `expired_at`) or its contradiction-detection prompt, because the pages fetched described them only at a high level.
- I did not verify the Mem0 graph-memory variant.

## 5. Home Assistant Assist: matching commands locally first, then the LLM

### Takeaway
With "Prefer handling commands locally" turned on, the built-in sentence matcher tries each command first, and only commands it does not understand go to the LLM. Safety comes from **exposure** (only exposed entities can be controlled) and from admin-only tool sets, not from spoken confirmation.

### Cited Findings
- With "Prefer handling commands locally" on, "the built-in conversation agent tries each command first". Commands it does not understand go to the AI agent. State questions also go to the AI agent when no matching entities are exposed. Some AI tool sets are admin-only, and voice satellites are not signed in to a user account, so they cannot use them. — [Home Assistant: Voice control](https://www.home-assistant.io/voice_control/); [HA LLM integration](https://www.home-assistant.io/integrations/llm/)
- Entities must be exposed to Assist before they can be controlled by voice. — [HA: Exposing devices](https://www.home-assistant.io/voice_control/voice_remote_expose_devices/)
- `lock.unlock` accepts an optional `code`. "Open" (unlatch) is a separate action from "unlock". — [HA: lock.unlock](https://www.home-assistant.io/actions/lock.unlock/); [HA: lock.open](https://www.home-assistant.io/actions/lock.open/)
- From 2025.10, when every action in a command happened in the same area as the satellite, Assist plays a short confirmation beep instead of a spoken reply. — [HA blog: Voice chapter 11](https://www.home-assistant.io/blog/2025/10/22/voice-chapter-11)

### Inferences
- Wi already applies "deterministic first, LLM fallback" to button payloads. Assist suggests going further: a small local matcher for frequent short replies ("yes", "no", "done", "stop", "snooze 1h") that runs before the router LLM call.
- Assist's "short ack when the outcome is obvious" maps to Wi sending terse confirmations for low-risk completed actions.

### Gaps
- I found no HA documentation of spoken confirmation or PIN gates for risky actions such as unlocking a lock or opening a garage door.
- I could not fetch the HA developer conversation-API page (it redirected to contributors.home-assistant.io and I did not follow it). So `continue_conversation` and time-expression parsing are unverified.

## 6. Classic dialogue platforms: Dialogflow CX, Copilot Studio, Amazon Lex V2 — re-prompts, retry limits, changing intent mid-question

### Takeaway
All three classic platforms share four patterns:
- (a) a per-question re-prompt counter with escalating messages,
- (b) a configured outcome when retries run out (escalate, use a default, leave empty, or redirect),
- (c) a per-question switch for whether a reply may trigger a different intent,
- (d) a stack that returns to the interrupted task when the digression ends.

### Cited Findings
- Dialogflow CX, structure:
  - Handlers are evaluated in three phases: intent routes (page, page route groups, flow, flow route groups), then condition routes, then event handlers (parameter reprompt, page, flow).
  - Flow-level **intent** routes stay in scope on every page, so a user can switch intent while a form parameter is pending.
  - A handler with a transition target ends evaluation.
  - "When an intent requirement is satisfied, the intent is consumed."

  — [Dialogflow CX: State handlers](https://docs.cloud.google.com/dialogflow/cx/docs/concept/handler)
- Dialogflow CX, re-prompts:
  - `sys.no-match-[1-6]` and `sys.no-input-[1-6]` are ordered, numbered handlers that escalate step by step. They can be set per parameter.
  - While a parameter is being filled, "Dialogflow CX checks only the reprompt handlers for that parameter". If none is defined, the initial prompt is repeated.
  - `sys.invalid-parameter` fires when a webhook marks a value INVALID.
  - `PREVIOUS_PAGE` restores the previous page's state. `END_FLOW` returns to the calling page. The flow stack is capped at 25.

  — [Dialogflow CX: State handlers](https://docs.cloud.google.com/dialogflow/cx/docs/concept/handler)
- Copilot Studio Question node:
  - **Skip behavior**: skip the question if the variable already has a value, or ask every time.
  - **Reprompt**: "Repeat up to 2 times" by default; "Repeat once" and "Don't repeat" are the alternatives.
  - **No valid entity found**: Escalate (the default), set a default value, set empty, or redirect to a topic.
  - **Include metadata**: exposes `.Literal`, the user's exact words, and `.ConfidenceScore`.
  - **Allow multiple values**.
  - **Interruptions**: "Allow switching to another topic" when the reply matches another topic's trigger "with high confidence", with an optional "Only selected topics" list. The docs advise turning switching off when answers are being misread as new topics.

  — [Copilot Studio: Ask a question](https://learn.microsoft.com/en-us/microsoft-copilot-studio/authoring-ask-a-question)
- Copilot Studio redirects return to the originating topic by default. "End all topics" makes the next message start a new conversation. Known limitation: topics with confirmation prompts are **not re-entrant** within the same conversation; the reused dialog state can treat earlier confirmations as already done. — [Copilot Studio: Manage topics](https://learn.microsoft.com/en-us/microsoft-copilot-studio/authoring-topic-management)
- Amazon Lex V2 (**unverified**: both doc fetches returned only the title, and the fetch model answered from its own knowledge):
  - Dialog actions `ElicitSlot`, `ConfirmIntent`, `Delegate` and `Close`.
  - An intent confirmation prompt with a separate declination response.
  - `maxRetries` on prompt specifications.
  - `allowInterrupt` on prompts.
  - Multi-valued slots returned in a `values` list.
  - Active contexts with a time-to-live.
  - "Wait and continue" messages.

  — attempted [Lex V2: Intent switching](https://docs.aws.amazon.com/lexv2/latest/dg/intent-switching.html) and [Lex V2: Confirmation prompts](https://docs.aws.amazon.com/lexv2/latest/dg/confirmation-prompts.html). Verify these before quoting.

### Inferences
- Wi asks for a tool's missing details "once". The classic platforms all allow 1–2 re-prompts and then a **configured exit** (drop with a message, use a default, or hand off). Wi could add `retries` and `on_exhausted` fields to each waiting row.
- The Copilot "Skip behavior" maps to: do not ask for details the user already gave earlier in the thread. Wi's narrow filler call could pre-fill from the last turns before asking.
- Copilot's `.Literal` is the same idea as Wi's anti-invention quote check. Storing the user's exact words next to the extracted value is standard practice.
- A per-item `allow_switch` flag is worth considering. Some questions, such as a yes/no on a high-risk draft, should not be treated as a topic switch unless the router is highly confident. Others can switch freely.
- Copilot Studio's re-entrancy bug is a warning for Wi. Item ids must be unique per instance, so that re-offering "the same kind" of draft never reuses an old confirmation.

### Gaps
- The Lex V2 primary pages failed twice. The Dialogflow CX page does not state a default retry cap.

## 7. OpenAI Agents SDK and Anthropic guidance on approvals and guardrails

### Takeaway
The OpenAI Agents SDK uses the same pause, approve or reject, resume model as LangChain. It adds **serializable run state**, **sticky always-approve / always-reject decisions**, and an explicit security note: snapshots are not authenticated, so approvals must be consumed atomically and paired with idempotency keys. Anthropic's guidance is principle-level: checkpoints, ground truth from the environment, stopping conditions, and tools designed so they are hard to misuse ("poka-yoke").

### Cited Findings
- Approval flow:
  - `needs_approval` on a tool is either True or an async callable that receives the context, the parsed arguments and the call id. If the arguments cannot be inspected safely, manual approval is required.
  - Pending calls appear in `RunResult.interruptions` as `ToolApprovalItem`s.
  - Flow: `result.to_state()`, then `state.approve()` / `state.reject(item, rejection_message=...)`, then `Runner.run(agent, state)`.
  - Not every interruption has to be resolved in one pass; unresolved ones pause the run again.
  - Approvals raised inside handoffs or nested agents still surface on the outer run.

  — [OpenAI Agents SDK: Human-in-the-loop](https://openai.github.io/openai-agents-python/human_in_the_loop/)
- Sticky decisions and durability:
  - `always_approve=True` / `always_reject=True` persist for later calls to the same tool and survive serialization.
  - `state.to_string()` / `RunState.from_json()` give durable resume, even in another process.
  - The docs warn that snapshots and reviewers are not authenticated. They advise verifying the reviewer, consuming each pending request **atomically to prevent replays**, and noting that "approval also does not guarantee exactly-once execution" — so use idempotency keys.

  — [OpenAI Agents SDK: Human-in-the-loop](https://openai.github.io/openai-agents-python/human_in_the_loop/)
- Anthropic, direct quotes:
  - "Agents can then pause for human feedback at checkpoints or when encountering blockers."
  - "it's crucial for the agents to gain 'ground truth' from the environment at each step."
  - "stopping conditions (such as a maximum number of iterations)."
  - "Poka-yoke your tools. Change the arguments so that it is harder to make mistakes."

  — [Anthropic: Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)
- Practitioner caution (secondary source): requiring approval for everything leads to rubber-stamping. — [GitLab AI-native playbook](https://about.gitlab.com/ai-native-playbook/topics/working-with-agents/build-human-checkpoints-into-the-workflow/)

### Inferences
- Wi already executes approved drafts in code. It should make sure to:
  1. Atomically mark a draft "consumed" (compare-and-set on status) before executing, so a double tap or duplicate webhook cannot send twice.
  2. Attach an idempotency key to each external write.
  3. Refuse approvals of expired or already-consumed items with a clear message.
- Approval rules that decide per call from the arguments (like `needs_approval` as a callable, or the middleware's `when`) let Wi skip the yes/no step for low-risk cases, such as a reminder to self, while keeping it for emails to third parties. This addresses approval fatigue.

### Gaps
- I did not fetch the OpenAI Agents SDK guardrails page (input, output and tool guardrails). Anthropic's Claude Agent SDK permission-mode docs were also not fetched.
