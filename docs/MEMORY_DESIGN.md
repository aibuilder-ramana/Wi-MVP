# Memory for Wi: design

How Wi should remember each user across conversations: what it keeps, where,
how it finds it again, and how it tidies it up over time. Based on a review
of the main open-source designs (section 3) and on what Wi already has
(section 2). Status: **P0 built** (2026-11-29, `agent/memory/context.py`); **P1 built**
(2026-11-29: `user_memories`, `agent/memory/store.py` + `shape.py`, the
`remember` / `forget` tools, `about_me`) except the settings page and the
memory-off switch, which wait for the common user-preferences table; P2–P3
next. Section 9 decisions: the recommended defaults (memories last
until deleted, daily notes 90 days, memory on by default).

## 1. Goals and hard rules

**Goals**
- Wi remembers what the user tells it about themselves (preferences, people,
  plans) without being told twice, across weeks and months.
- Every message stays fast (WhatsApp) and cheap (the $5/day budget).
- The user can always see, correct and delete what Wi remembers.

**Hard rules** (these decide most of the design)
1. **Memory comes from the chat only, never from Gmail or Calendar content.**
   What the user *says* to Wi can become memory; what Wi *reads* in their
   email or calendar cannot. This keeps us inside Google's Limited Use
   rules and our CASA answers (email content is not stored). Technically:
   tool results are never a memory source (OpenClaw's "untrusted
   provenance" rule, section 3).
2. **Never store secrets or sensitive numbers:** codes, passwords, card or
   account numbers, amounts, full addresses, other people's phone numbers or
   emails. Same rules as today's chat summary prompt.
3. **No new outside provider.** Postgres (with `pgvector`, already enabled
   in production) and OpenAI under the existing budget.
4. **The user is in control:** "what do you remember about me", "forget
   that", a settings page, and account deletion removes everything.

## 2. What Wi has today

| Piece | What it does | Gap |
|---|---|---|
| LangGraph `checkpoints` (per user thread) | Every message and tool result | **The whole thread (up to 30 days) is sent to the model on every turn.** Cost and latency grow with each conversation; tool results (email text) are re-sent too |
| Chat retention (`retention.py`) | Turns older than 30 days become one short summary (`wi-chat-summary`) | Summary is per thread, unsearchable, lossy |
| `users` row | Name, time zone, LinkedIn profile, settings | Fixed fields only; no learned preferences |
| `about_me` tool | Answers "what do you know about me" from the `users` row | Knows nothing Wi learned in chat |
| Reminders (`nudges`) | Things the user asked to be reminded of | Already the "prospective memory" tier, see 3.1 |
| Knowledge graph (Neo4j / Graphiti) | Built from email by the RAG consumer | Switched off; and email-derived, so excluded by rule 1 |

## 3. What the open-source designs do

### 3.1 OpenClaw: files plus nightly "dreaming"
- **Tiers.**
  - *Instructions* (`AGENTS.md`, persona): always loaded.
  - *Curated core* (`MEMORY.md` facts, `USER.md` preferences): loaded at
    start within a size budget.
  - *Episodic* (`memory/YYYY-MM-DD.md` daily notes, transcripts): never
    auto-loaded, only searched.
  - *Prospective* (standing intents, scheduled jobs): injected only when a
    trigger fires.
  - *Review* (`DREAMS.md`): for humans only.
- **`USER.md` is kept separate from facts.** Preferences are written as
  directives ("Always…", "Never…", "Prefer…") and *superseded in place*.
  The docs cite research that an append-only preference history makes
  models answer from the stale value.
- **Provenance on every entry:** owner, agent, untrusted (web pages, tool
  output) or system.
  - Untrusted and system entries are removed before consolidation: "a
    precondition, not a score penalty".
  - Recalled memory is marked so it is never re-extracted ("a fact recalled
    one hundred times stays one fact").
- **Recall, lane 1 (no model calls):**
  - Ranked search scores entries as hybrid relevance × recency decay
    (30-day half-life) × importance (1–10).
  - Trigger phrases on core entries are matched against each message; at
    most 3 hits (score ≥ 0.65) are injected per turn.
- **Recall, lane 2:** a recall sub-agent runs only when the message shows
  intent to recall something *and* lane 1 found nothing strong.
- **Dreaming** (daily, 03:00): three phases.
  - **Light:** dedupes recent signals and stages candidates.
  - **REM:** builds themes.
  - **Deep:** the only phase that writes. It ranks candidates (relevance
    0.30, frequency 0.24, query diversity 0.15, recency 0.15, multi-day
    recurrence 0.10, richness 0.06) and passes a gate. A model then picks
    add / merge / supersede.
  - **Safety rules for Deep:**
    - It rejects any rewrite that loses more than 25% of prior entries.
    - Every entry keeps its source reference.
    - A file edited during the sweep aborts the rewrite.
    - Pre-images are kept.
    - Each promoted snippet is capped at 160 tokens.
- **Forgetting:** `memory forget` removes entries derived from chosen
  sessions and stops future ingestion of them.

### 3.2 Letta (formerly MemGPT): memory blocks the agent edits
- **Core memory blocks** (`persona`, `human`): always in the prompt, with a
  character limit (examples use 5,000).
- **Recall memory:** the full message history, searchable.
- **Archival memory:** a vector store queried by tool
  (`archival_memory_insert` / `archival_memory_search`). The docs say it is
  not for "frequently changing state".
- **Dreaming:** background sub-agents review recent conversations and
  update memory, triggered every N steps or when the context is compacted.
- **Compaction:** summarises the oldest ~30% of the window when it
  overflows; old messages remain retrievable.
- **Takeaway:** a small, always-visible block about the user works; letting
  the main agent edit memory on every turn costs tokens and tool calls.

### 3.3 Mem0: extract facts, then decide add / update / delete
- **Extraction** (paper): per new exchange, the model sees a rolling
  summary, the last 10 messages and the new pair, and outputs candidate
  facts.
- **Update** (paper): for each candidate, the 10 most similar existing
  memories are retrieved, and the model picks **ADD / UPDATE / DELETE /
  NOOP**.
- **The current docs are simpler:** automatic extraction is ADD-only, and
  corrections need explicit update or delete calls.
- **Search** fuses semantic, keyword (BM25), entity and time signals,
  scoped by `user_id` with metadata filters and expiry dates.
- **Reported results (LOCOMO, gpt-4o-mini):**
  - 91% lower p95 latency and over 90% token savings versus sending the
    full conversation.
  - **But full context still scored higher on accuracy** (about 73 vs
    67–68 in the paper's table).
  - Memory trades a little accuracy for a large cost and latency win.

### 3.4 Zep / Graphiti: a temporal knowledge graph
- **Three layers:** raw episodes, entities and facts (edges), and
  communities.
- **Every fact has two timelines:** when it was true (`valid` / `invalid`)
  and when the system learned or retired it.
- **A contradicted fact is invalidated, not deleted,** so the current state
  and the history are both kept.
- **Retrieval:** cosine plus BM25 plus graph walk, fused with reciprocal
  rank fusion (RRF).
- **Reported results (LongMemEval):** 71.2% vs 60.2% for full context on
  gpt-4o, about 90% lower latency, and ~1.6k tokens of context instead of
  115k. It was weaker on recalling what the *assistant* said.
- **Takeaway:** "supersede, don't delete" plus valid-from / valid-to
  handles changing facts ("I moved to Pune") well. The full graph is heavy;
  Wi already has Graphiti and has switched it off.

### 3.5 LangMem (LangChain): profiles vs collections, hot path vs background
- **Profile:** one document holding the *current* state; new information
  updates it. Good for quick access and for showing to the user to edit.
- **Collection:** many small records; good for recall without losing
  information, but needs merge and invalidation.
- **Memory types:** semantic (facts), episodic (past experiences),
  procedural (prompt rules).
- **Conscious (hot path) formation:**
  - Memory is written during the reply.
  - It is immediate, but it adds latency.
- **Subconscious (background) formation:**
  - Memory is written after the conversation.
  - It adds no latency, and recall is higher.

### 3.6 Others
- **Cognee:**
  - Stores: relational, vector and graph.
  - Operations: `remember`, `recall`, `improve` (consolidate and bridge
    session memory into the graph) and `forget` (by item, dataset or user).
  - Superseded facts stay in the graph, with conflict review on by default.
  - Many search modes; by default it returns the top 15.
- **A-MEM (Zettelkasten notes):**
  - Each note carries keywords, tags, a context line, an embedding and
    links. A new note links to its top-10 neighbours, and an LLM may
    update those older notes ("memory evolution").
  - About 1.2k tokens per question vs ~17k for full-history baselines.
  - No forgetting at all.
- **MemoryOS:**
  - Short-term memory is the last 7 exchanges (FIFO). Mid-term memory is
    topic segments with a "heat" score (visits + interaction + recency).
    Long-term persona memory holds a profile, traits and a 100-item
    knowledge list.
  - Hot segments (heat > 5) are promoted to persona memory; cold segments
    are evicted.
  - Removing the mid-term layer hurt most in its tests.
- **ChatGPT** (product, not open source):
  - Two sources: *saved memories*, explicit and always considered, and
    *chat history* insights, a synthesized summary.
  - Forgetting removes a memory from future use. Deleting a chat does not
    delete saved memories.
  - "Temporary chats" neither use nor create memory.

### 3.7 What they agree on

| Pattern | Who | Use in Wi? |
|---|---|---|
| A small **always-loaded** user profile, size-capped | OpenClaw `USER.md`, Letta `human` block, MemoryOS persona, LangMem profile | **Yes** |
| **Preferences as directives, superseded in place**, separate from facts | OpenClaw | **Yes** |
| **Facts as small records** with importance, decided ADD / UPDATE / SUPERSEDE / NOOP against similar ones | Mem0, LangMem collections | **Yes** |
| **Supersede, don't delete** (keep valid-from / valid-to) | Zep, Mem0 graph, Cognee | **Yes**, lightweight (two dates on a row, no graph) |
| **Episodic log searched on demand, never auto-loaded** | OpenClaw daily notes, Letta recall, MemoryOS mid-term | **Yes** |
| **Hybrid search** (keyword + vector, fused, recency-decayed) | OpenClaw, Zep, Mem0, Cognee | **Yes** (Postgres full-text + pgvector) |
| **Background consolidation** ("dreaming", "sleep-time") | OpenClaw, Letta, LangMem | **Yes**, nightly |
| **Explicit remember / forget** in the hot path | ChatGPT, Letta `/remember`, OpenClaw | **Yes** |
| **Provenance:** tool / web content never becomes memory | OpenClaw | **Yes**: this *is* hard rule 1 |
| Recent window + summary instead of the full history | Letta compaction, Mem0, MemoryOS | **Yes**, first step |
| Full temporal knowledge graph | Zep, Cognee | **Not now** (heavy; graph is off) |
| Main agent edits memory every turn | Letta | **No** (cost, latency) |

## 4. Proposed design

### 4.1 Five layers

| # | Layer | Like | Stored in | Loaded |
|---|---|---|---|---|
| 0 | **Who Wi is**: persona, rules | `SOUL.md` / `AGENTS.md` | Code (system prompt) | Always |
| 1 | **About you**: profile + directives | `USER.md` | `user_memories` (kind `profile` / `directive`) | **Always**, capped at ~400 tokens |
| 2 | **Facts Wi learned** | `MEMORY.md` | `user_memories` (kind `fact`) | **Only matching ones**, at most 5 per turn (lane 1) |
| 3 | **Recent conversation** | working memory | LangGraph checkpoints | **Last 10 turns** + the older-turns summary |
| 4 | **Daily notes**: what you talked about each day | `memory/YYYY-MM-DD.md` | `memory_daily_notes` | **Never**; searched by tool (lane 2) |
| (5) | **Things to do later** | standing intents | `nudges` (exists) | When due |

### 4.2 Data model: two new tables

```
user_memories
  id, user_id (FK, cascade)
  kind            profile | directive | fact
  text            "Prefers replies in Hindi", "Daughter Anya, 7, school in Koramangala"
  key             supersession key, e.g. "language", "home_city", "person:anya"
  importance      1..10
  triggers        short phrases that should recall it ("school", "Anya")
  source          explicit (user said "remember") | consolidated (nightly) | profile_import
  source_turns    message ids it came from (never message text)
  valid_from, valid_to     valid_to set when superseded (kept, not deleted)
  superseded_by   id of the newer row
  embedding       vector(1536), text-embedding-3-small
  search          tsvector (generated) for keyword search
  created_at, updated_at, last_recalled_at, recall_count

memory_daily_notes
  user_id, day (unique together), note (short digest of that day's chats),
  embedding, search tsvector, created_at
```
Plus one row per change in an existing-style audit trail (ids and
operation only, never the text), so "what changed and why" is answerable.

### 4.3 How memory is written

1. **Explicit, during the reply (hot path):**
   - "Remember that…" calls `remember(text)` and saves immediately, as
     `source = explicit`, importance 8.
   - "Forget…" calls `forget(query)`: Wi shows what matches and deletes on
     YES, using the existing confirmation pattern.
2. **Nightly consolidation ("dreaming")**, per user who chatted that day, at
   03:00 in the user's time zone, inside wi-nudges-worker (it already polls
   and is per-user aware).
   1. **Daily note:** the day's turns (**user and Wi messages only; tool
      results stripped**) become one short digest in `memory_daily_notes`,
      using the same privacy rules as today's summary prompt.
   2. **Candidates:** gpt-4o-mini extracts candidate profile updates,
      directives and facts from that day.
   3. **Decide:** for each candidate, fetch the 10 most similar active
      memories (hybrid search). The model returns one operation:
      `ADD`, `UPDATE` (rewrite in place), `SUPERSEDE` (end the old one,
      add the new one) or `NOOP`.
   4. **Gate and safety, borrowed from OpenClaw:**
      - **Owner-said only:** a candidate must quote a user message.
      - The sensitive-data filter runs again on the output.
      - At most 25% of a user's memories may change in one night.
      - Each memory is at most ~200 characters.
      - The profile is capped at ~400 tokens; facts at 200 per user (the
        lowest-importance, least-recalled are retired first).
      - Explicit memories (`source = explicit`) are never rewritten by the
        night job, only superseded when the user contradicts them.
   5. **Log:** counts of added, updated, superseded and rejected go to
      metrics and logs (no text).

### 4.4 How memory is read

- **Every turn (lane 1, no model call):**
  - Load the profile and directives (always).
  - Then a fast hybrid prefilter of the incoming message against facts
    (trigger phrases plus vector), injecting **at most 5** matches.
  - Then the last 10 turns plus the older-turns summary.
  - Injected memories are marked, so the nightly job never re-learns them.
- **On demand (lane 2):** a `memory_search(query, from, to)` tool over facts
  and daily notes, for "what did I tell you about…", "when did we talk
  about…".
  - **Ranking:** Postgres full-text + pgvector cosine, fused with RRF, ×
    recency (30-day half-life) × importance.
  - Results are framed as "from your past conversations" with their dates.
- **`about_me`** is extended to list layer 1 and the facts, so "what do you
  know about me" is complete and honest.

### 4.5 Context budget per message

| Part | Today | Proposed |
|---|---|---|
| System prompt + tools | same | same |
| Profile + directives | — | ≤ ~400 tokens |
| Matched facts | — | ≤ 5 × ~50 = ~250 tokens |
| Conversation | **entire thread, up to 30 days, incl. old tool results** | last 10 turns + summary |
| Search results | — | only when the tool is called |

Most of the saving comes from the conversation line. It cuts cost on every
message even before any memory exists, so it ships first.

### 4.6 Cost

- **Nightly job:** one small gpt-4o-mini pass per active user per day
  (a few thousand tokens), roughly $0.001 per user per day. At 200 active
  users that is about $0.20/day, inside the $5 budget.
- **Embeddings:** text-embedding-3-small, negligible.
- **Budget:** metered as feature `agent.memory` (it exists for the chat
  summary).

## 5. Privacy, control and compliance

- **Sources:**
  - Only user and Wi messages; never tool results, email or calendar
    content, web pages, or reminders' source emails.
  - Enforced in code (messages are filtered by type before the prompt),
    not by prompt wording.
- **What is never stored:** the sensitive-data filter on both the input
  and the output of every write.
- **User control:**
  - WhatsApp: "what do you remember about me", "forget X".
  - Settings: a **What Wi remembers** page (list, edit, delete one, delete
    all, turn memory off).
  - "Memory off" works like ChatGPT's temporary chat: memory is neither
    used nor created.
- **Deletion:**
  - Rows cascade with the user.
  - Superseded rows are kept only while the user keeps memory on, then
    removed by the retention sweep (decision 1).
- **Docs to update when built:** `GMAIL_DATA_HANDLING.md` (memory never
  uses Gmail data), `POLICIES.md` retention, the privacy policy, and
  `DATABASE_TABLES.md`.

## 6. How we know it works

- **A golden set of ~50 scripted conversations,** covering the categories
  that long-memory benchmarks (LongMemEval, LOCOMO) test:
  - stated preference;
  - a fact updated later ("moved to Pune");
  - a date or time question;
  - something said weeks ago;
  - something never said (Wi must say it doesn't know).
- **Metrics:**
  - recall of the right memory;
  - wrong or stale answers;
  - tokens per message;
  - p95 latency;
  - nightly job cost;
  - memories deleted by users (a signal of bad memories).
- **Grafana:** counters for memories injected per turn, searches, nightly
  operations and rejections.

## 7. Rollout, in phases

| Phase | What ships | Why first |
|---|---|---|
| **P0** ✅ | Send the last 10 turns + summary instead of the whole thread; tool results only from the last 2 turns. Every helper (clarify, yes/no, criticality, quick answer) takes its window from the same module, `agent/memory/context.py` | Immediate cost and latency win, no new tables |
| **P1** ✅ | `user_memories` (profile, directives, explicit facts), `remember` / `forget`, `about_me` extended. Facts are matched by keyword (Postgres full-text + trigger phrases); the embedding column and vector match come with P2. Still to do: the settings page and memory off | User-visible value, fully user-controlled |
| **P2** | Daily notes + `memory_search` (hybrid) | Answers "what did I say about…" |
| **P3** | Nightly consolidation with the gates in 4.3 | Learns without being told |
| **P4** (optional) | Trigger-phrase injection tuning; graph only if relationship questions demand it | Only with evidence |

## 8. What we deliberately don't copy

- **Full temporal knowledge graph** (Zep / Cognee) is heavy and Wi's graph is
  switched off. Two dates on a row give the "supersede, don't delete"
  benefit.
- **Agent editing memory on every turn** (Letta) costs tokens and latency.
  Wi writes in the background, except for explicit requests.
- **Memory from email** (Wi's own old knowledge graph) is ruled out by hard
  rule 1.
- **ADD-only accumulation** (current Mem0 default) piles up stale facts. Wi
  supersedes.

## 9. Decisions needed

1. **How long memories last:** until the user deletes them (recommended,
   like ChatGPT), or a fixed period (for example one year without use).
2. **Daily notes retention:** 90 days (recommended) or match chats (30 days).
3. **Memory on by default** for everyone (recommended, with the settings
   page and a one-time WhatsApp note), or opt-in.
4. **Start with P0 now?** It is independent of the rest and saves cost
   immediately.

## Sources

- OpenClaw: [memory architecture](https://docs.openclaw.ai/concepts/memory-architecture), [dreaming](https://docs.openclaw.ai/concepts/dreaming)
- Letta: [memory blocks](https://docs.letta.com/guides/agents/memory-blocks), [archival memory](https://docs.letta.com/v1-sdk/memory/archival-memory/), [memory & dreaming](https://docs.letta.com/configuration/memory), [compaction](https://docs.letta.com/v1-sdk/messages/compaction/)
- Mem0: [paper (arXiv 2504.19413)](https://arxiv.org/abs/2504.19413), [memory operations](https://docs.mem0.ai/core-concepts/memory-operations), [how Mem0 works](https://docs.mem0.ai/core-concepts/memory-types), [graph memory](https://docs.mem0.ai/open-source/features/graph-memory)
- Zep / Graphiti: [paper (arXiv 2501.13956)](https://arxiv.org/abs/2501.13956), [Graphiti overview](https://help.getzep.com/graphiti/getting-started/overview)
- LangMem: [core concepts](https://langchain-ai.github.io/langmem/concepts/conceptual_guide/)
- Cognee: [core concepts](https://docs.cognee.ai/core-concepts/overview)
- A-MEM: [arXiv 2502.12110](https://arxiv.org/abs/2502.12110)
- MemoryOS: [arXiv 2506.06326](https://arxiv.org/abs/2506.06326)
- ChatGPT: [memory FAQ](https://help.openai.com/en/articles/8590148-memory-faq), [memory and new controls](https://openai.com/blog/memory-and-new-controls-for-chatgpt)
