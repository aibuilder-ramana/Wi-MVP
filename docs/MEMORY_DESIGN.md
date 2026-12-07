# Memory for Wi: design

How Wi should remember each user across conversations: what it keeps, where,
how it finds it again, and how it tidies it up over time. Based on a review
of the main open-source designs (section 3) and on what Wi already has
(section 2). Status: **P0 built** (2026-11-29, `agent/memory/chat/window.py`); **P1 built**
(2026-11-30: soul / identity / preferences / memory in `agent/memory/`,
tables `user_preferences` + `user_memories`, the `remember` / `forget`
tools, `about_me`) except the settings page and the memory-off switch,
which come with the preferences PR; P2–P3 next. No daily notes: the
conversation is already kept (decided 2026-11-30). Section 9 decisions:
the recommended defaults (memories last until deleted, memory on by
default).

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

### 4.1 The files: soul, identity, preferences, memory

Like OpenClaw's files, one place each - all in `wi_super_root/agent/memory/`:

| File | What it holds | Stored in | Sent to the model |
|---|---|---|---|
| **soul** (`system_prompt.py`) | Who Wi is: personality, rules, how to use each tool | Code (the system prompt) | Always |
| **identity** (`user_attributes.py`) | Who the user is: name, phone, email, time zone, area and city, work (LinkedIn) | The `users` table | Always (time zone, city, work); the rest via `about_me` |
| **preferences** (`user_preferences.py`) | How Wi should treat them: "Reply in Hindi", "Keep it short", "Call me Raj", "Vegetarian" | `user_preferences` | **Always**, capped at ~400 tokens |
| **memory** (`user_memories.py`) | Long-term facts about their life: "Daughter Anya is 7", "Anniversary 3 March" | `user_memories` | **Only the ones that match the message**, at most 5 |
| conversation (`chat/window.py`, `chat/checkpoints.py`) | What was said recently | LangGraph checkpoints (30 days, then a summary) | Last 10 turns + the older-turns summary |
| (reminders) | Things to do later | `nudges` | When due |

**Preference or memory?** If it should change how Wi answers *every time*,
it is a preference. If it is a fact about their life that matters
*sometimes*, it is a memory. The `remember` tool decides, per item.

**No daily notes.** The conversation itself is kept (checkpoints), so a
separate per-day digest is not needed. What must outlive the 30-day
conversation window is moved into memory by the nightly job (P3).

### 4.2 Data model: two new tables

```
user_preferences                     (one row per preference; a change overwrites)
  id, user_id (FK, cascade)
  key        "language", "diet", "tone"  - unique per user
  text       "Reply in Hindi"            - as it goes into the prompt
  source     explicit | consolidated
  source_ref where it came from (as on user_memories); a change takes the new one's
  created_at, updated_at

user_memories                        (a change keeps the old version as history)
  id, user_id (FK, cascade)
  text       "Daughter Anya, 7, school in Koramangala"
  key        supersession key, e.g. "person:anya", "anniversary"
  importance 1..10
  triggers   short phrases that should recall it ("school, Anya")
  source     explicit (the user said "remember") | consolidated (nightly)
  source_ref the one thing it came from: the user's chat message id
             ("wi<epoch ms>-...", so it also says when) for explicit; the
             user_profile_imports id for claude/chatgpt; NULL for older
             rows. Not a foreign key - chat messages age out, facts stay.
  valid_from, valid_to     valid_to set when superseded (kept, not deleted)
  superseded_by            id of the newer row
  expires_at short-term facts only ("In Delhi until Fri 11 Dec"): the end
             of their last day in the user's time zone; then recall skips
             them and the retention sweep deletes them. NULL = lasting.
             A short-term memory never supersedes a lasting one.
  search     tsvector (generated) for keyword matching
  created_at, updated_at, last_recalled_at, recall_count
  (P2 adds: embedding vector(1536), text-embedding-3-small)
```
Every change is counted (`wi.agent.memory.writes`: operation and outcome,
never the text). Preferences are the one common place for every
preference: reminder settings move here from `nudge_preferences` (the
preferences PR), so no feature keeps its own.

### 4.3 How it is written

1. **Explicit, during the reply (hot path):**
   - "Remember that…" / "always reply in Hindi" calls `remember(what)`.
     One small model call checks it against the user's own message, refuses
     secrets, location and time zone, and decides preference or memory.
     Saved immediately (`source = explicit`).
   - "Forget…" calls `forget(what)`: Wi shows what matches (preferences
     and memories) and deletes on YES - the same yes/no step as drafts
     (`confirm_pending`). Forgetting a memory deletes its history too.
2. **Nightly consolidation ("dreaming"), P3**, per user who chatted that
   day, at 03:00 in their time zone, inside wi-nudges-worker:
   1. **Candidates:** gpt-4o-mini reads that day's turns (**user and Wi
      messages only; tool results stripped**) and extracts candidate
      preferences and memories.
   2. **Decide:** for each candidate, fetch the most similar saved items.
      The model returns one operation: `ADD`, `UPDATE`, `SUPERSEDE` or
      `NOOP`.
   3. **Gate and safety, borrowed from OpenClaw:**
      - **Owner-said only:** a candidate must quote a user message.
      - The sensitive-data filter runs again on the output.
      - At most 25% of a user's items may change in one night.
      - Each item is at most ~200 characters; preferences capped at
        ~400 tokens, memories at 200 per user (least important, least
        recalled retire first).
      - Explicit items (`source = explicit`) are never rewritten by the
        night job, only superseded when the user contradicts them.
   4. **Log:** counts of added, updated, superseded and rejected (no text).
3. **When turns leave the 30-day window** (the retention sweep): the same
   extraction runs on them first, so nothing lasting is lost, and the
   chat summary is cut down to what is still in progress or promised.
   Preferences and facts live only in their own tables, where the user
   can see, change and delete them.

### 4.4 How it is read

- **Every turn (no model call):** the soul, then identity, then all
  preferences, then at most 5 memories that match the message (keyword
  match on text and triggers; P2 adds vector match), then the last 10
  turns plus the summary. Preferences and memories never go to the
  web-search model.
- **`about_me`** lists identity, every preference and every memory, so
  "what do you know about me" is complete and honest.
- **P2, on demand:** a `memory_search(query)` tool over memories and the
  conversation, for "what did I tell you about…".

### 4.5 Context budget per message

| Part | Today | Proposed |
|---|---|---|
| System prompt + tools | same | same |
| Preferences | — | ≤ ~400 tokens |
| Matched memories | — | ≤ 5 × ~50 = ~250 tokens |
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
| **P0** ✅ | Send the last 10 turns + summary instead of the whole thread; tool results only from the last 2 turns. Every helper (clarify, yes/no, criticality, quick answer) takes its window from the same module, `agent/memory/chat/window.py` | Immediate cost and latency win, no new tables |
| **P1** ✅ | soul / identity / preferences / memory: `user_preferences` + `user_memories`, `remember` / `forget`, `about_me` extended. Still to do: the settings page and memory off (with the preferences PR) | User-visible value, fully user-controlled |
| **P2** | Embeddings on memories (vector match) + `memory_search` over memories and the conversation | Answers "what did I say about…" |
| **P3** | Nightly consolidation with the gates in 4.3. It also takes over the chat summary's job: when turns pass the 30-day window, lasting preferences and facts go to `user_preferences` / `user_memories`, and the summary (`retention.py`) keeps only what is still in progress or promised (decided 2026-11-30) | Learns without being told; one place for each kind of thing |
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
2. ~~Daily notes retention~~ - no daily notes (2026-11-30).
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
