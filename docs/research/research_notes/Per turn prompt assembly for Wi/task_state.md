# Carrying ongoing task state into the prompt each turn (2024–2026)

Scope: how production conversational agents represent "what we're doing right now" (goal, clarification Q&A, assumptions, pending drafts/confirmations, plans, open problems), inject it per turn, and show it to the user. 18 tool calls; sources are tagged **[product doc]**, **[engineering blog]**, **[research]**, or **[spec]**. Inferences are kept separate.

## 1. Structured task/working state vs raw transcript

### Takeaway
Leading agent builders keep a short, structured, model-writable state object (todo list, notes file, memory block) *alongside* the transcript instead of relying on the transcript alone. They re-render it near the end of the context ("recitation") so the goal stays in the model's attention. The transcript stays as evidence (errors included), and old bulky tool output is cleared or compacted.

### Cited Findings
- **[engineering blog]** Manus (Yichao "Peak" Ji, 18 Jul 2025): "By constantly rewriting the todo list, Manus is reciting its objectives into the end of the context. This pushes the global plan into the model's recent attention span." — [Manus blog](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)
- **[engineering blog]** Manus: "the KV-cache hit rate is the single most important metric for a production-stage AI agent"; "even a single-token difference can invalidate the cache from that token onward". So keep the prefix (system prompt, tool list) stable and append changing state late. — [Manus blog](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)
- **[engineering blog]** Manus keeps failures in the transcript: "Erasing failure removes evidence. And without evidence, the model can't adapt"; "leave the wrong turns in the context." — [Manus blog](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)
- **[engineering blog]** Manus treats "the file system as the ultimate context": compression is restorable (drop a page body, keep the URL). It masks tool logits instead of removing tools mid-task, to keep the cache intact. — [Manus blog](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)
- **[engineering blog]** Manus warns that "Language models are excellent mimics" and "The more uniform your context, the more brittle your agent becomes". It adds controlled variation to avoid few-shot ruts. — [Manus blog](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)
- **[engineering blog]** Anthropic (29 Sep 2025): "Structured note-taking, or agentic memory" is a technique where the agent "regularly writes notes persisted to memory outside of the context window" that are pulled back in later. The examples given are "Claude Code creating a to-do list, or your custom agent maintaining a NOTES.md file". — [Anthropic, Effective context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- **[engineering blog]** Anthropic describes "context rot": recall accuracy drops as tokens grow, in all models. Its levers are compaction ("the first lever … to drive better long-term coherence"; maximise recall first, then precision), tool-result clearing ("One of the safest lightest touch forms of compaction"), just-in-time retrieval via lightweight identifiers, and sub-agents. — [Anthropic](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- **[product doc]** Claude Agent SDK: Claude keeps a written todo list with per-item status. The docs say newer models can track multi-step work without one. By default Claude Code now exposes Task tools (TaskCreate/TaskUpdate/TaskGet/TaskList) instead of TodoWrite. The version thresholds differ between language editions of the doc. — [Claude Agent SDK todo tracking](https://code.claude.com/docs/en/agent-sdk/todo-tracking)
- **[unofficial capture]** Captured Claude Code prompts inject `<system-reminder>` blocks such as "your todo list is currently empty", with an instruction not to mention the reminder to the user. This is a third-party gist, so it is not authoritative. — [gist](https://gist.github.com/sergeyk/b1eb7bf8fd8db2566c082409dbd3eca9)
- **[bug report]** Todo items vanished from the active list between interactions without being completed (an older issue). It shows that state persistence itself needs testing. — [claude-code #7856](https://github.com/anthropics/claude-code/issues/7856)
- **[product doc]** Letta memory blocks are "always visible" sections of the context window. Each block has `label`, `description`, `value`, `limit` (in characters) and `read_only`. Blocks are prepended inside a `<memory_blocks>` XML wrapper that shows the description and current/limit character counts. Agents edit them with built-in memory tools. Blocks can be shared across agents (last write wins). The listed uses include "scratchpad for working memory" and "state tracking". — [Letta docs](https://docs.letta.com/guides/agents/memory-blocks)
- **[research]** Classic dialogue state tracking (DST) represents state as slot→value per domain. The 2024 LLM versions put the schema into the prompt as function specs (Li et al., zero-shot DST via function calling). Safa & Şahin's open-vocabulary pipeline reports up to 20% better Joint Goal Accuracy on MultiWOZ 2.1 with up to 90% fewer LLM calls. It notes that a 2023 approach "is unable to handle the dontcare slot values". — [arXiv 2402.10466](https://arxiv.org/abs/2402.10466); [arXiv 2409.15861](https://arxiv.org/html/2409.15861v2)

### Inferences
- The consistent pattern is: stable prefix (system prompt, tools, durable profile), then transcript (or a compacted transcript), then a small, freshly rendered task-state block near the end. That block holds the goal, open questions, answers, assumptions, pending confirmations and next step. The Manus recitation and Claude Code system-reminders both point the same way.
- A task-state object is closer to DST than to "memory". It is slot-like, per-task and short-lived. DST's `dontcare` value is the research analogue of a user's "not sure / anything is fine" answer and should be a first-class value, not an empty slot.
- In LangGraph this maps naturally to typed graph state (checkpointed per thread) that a node renders into the prompt each turn. *(Not fetched in this run: inference from general knowledge, so verify against LangGraph docs.)*

### Gaps
- I found no primary source giving the exact schema production assistants (ChatGPT, Gemini) use internally for in-conversation task state. Only agent-builder blogs and docs describe it.

## 2. Recording clarification Q&A so it is never re-asked; status values; reference resolution

### Takeaway
No product doc I found publishes a clarification-ledger schema. The evidence is (a) DST's slot statuses, including `dontcare`, (b) the OpenAI Model Spec's ask-vs-assume guidance, and (c) research showing models that assume early and then cling to it "get lost". Recording each question with an explicit status and re-injecting it is a design inference supported by those findings.

### Cited Findings
- **[spec]** The OpenAI Model Spec section "Consider uncertainty, state assumptions, and ask clarifying questions when appropriate" opens with "GPT rarely has complete knowledge of the user's intent, values, or context." My summary of it: weigh the risk of acting on incomplete info against the cost of asking. Fill gaps from context or trusted sources first, and ask only if uncertainty persists. State trivial assumptions so the user can correct them. Confirm before irreversible or sensitive actions. Its examples: a Valentine's card (ask), "popular colleges in Rochester" (assume Rochester NY and say so), "Giants roster" (ask, or use known user context), and Python→JS translation (assume a runtime). Text read via a summarising fetch tool, not quoted in full. — [OpenAI model_spec.md](https://raw.githubusercontent.com/openai/model_spec/main/model_spec.md)
- **[spec]** Other Model Spec lines: avoid "unnecessary or trivial clarifying questions". "If uncertainty persists, reasonable assumptions should be made." When a turn may be a follow-up or a topic change, "err on the side of assuming that the earlier context is still relevant when plausible." In agentic contexts, minimise "expected irreversible costs". With unclear tool-sourced instructions, "proceed based on a best guess, and loudly call out the assumption and uncertainty in the final answer." — [Model Spec 2025-12-18](https://model-spec.openai.com/2025-12-18.html)
- **[research]** Laban, Hayashi, Zhou, Neville, "LLMs Get Lost In Multi-Turn Conversation" (May 2025): top LLMs averaged a **39%** performance drop when instructions were spread over turns (6 tasks, 200k+ simulated conversations). The drop was mostly increased unreliability, not lost aptitude. LLMs "make assumptions in early turns and prematurely attempt final solutions, which they then overly rely on … when LLMs take a wrong turn in a conversation, they get lost and do not recover." — [arXiv 2505.06120](https://arxiv.org/abs/2505.06120)
- **[research]** Myung (Samsung SDS, Mar 2026): in multi-turn entity extraction (final date/time/party size of a reservation after changes of mind and distractor bookings), accuracy went from about 98% to 92%. Change-of-mind dialogues were the worst (85% full match). A typical failure overwrote a correct time with a nearby distractor mention. — [arXiv 2603.01423](https://arxiv.org/html/2603.01423)

### Inferences
- A ledger of `{question, answer, status ∈ answered | unknown/not_sure (= dontcare) | assumed | skipped | superseded, source_turn, asked_at}` rendered each turn directly addresses Laban et al.'s "assume early, never recover" and Myung's "overwrite with distractor" failures. "Assumed" entries should be shown to the user as correctable, following the Model Spec's state-assumptions-for-trivial-gaps rule.
- A "not sure" answer should be stored as answered-with-unknown, so the agent proceeds on a stated default and does not re-ask. Re-ask only if a later step makes that value critical, i.e. irreversible-cost logic.
- For references like "retry the above prompt" or "the second one", a numbered list of recent candidate items (last user request, last options shown, open drafts) in the task-state block gives the model concrete referents. This is an inference; no source found tests it directly.

### Gaps
- No product documentation found on expiry/TTL of clarification answers within a task.
- No 2024–26 paper found that specifically benchmarks resolution of "retry that" or "the second one" in assistant chat. DST coreference work exists but was not reviewed here.

## 3. Showing the user what the agent knows and assumes

### Takeaway
All three major assistants now expose memory to users, but in different ways. ChatGPT shows an inline "Memory updated" notice linked to a manage view. Claude shows citations to the past chats it searched and a "Your Claude" topic list. Gemini shows which personal sources were used, in sources or thinking summaries, or when asked. The OpenAI Model Spec now requires context use to be "legible and steerable". User research finds people are often surprised by what was remembered and want more visibility.

### Cited Findings
- **[product doc]** ChatGPT shows a "Memory updated" notice. Hovering it and clicking "Manage memories" lets the user review or delete the entry. Saved memories (explicit) are distinct from chat-history reference (inferred, changing over time). Deleting a chat does not delete a saved memory taken from it. Temporary Chat neither uses nor creates memories. — [OpenAI Memory FAQ](https://help.openai.com/en/articles/8590148-memory-faq); [OpenAI blog](https://openai.com/blog/memory-and-new-controls-for-chatgpt)
- **[product doc]** Claude: when it searches past chats "you'll see citations linking back to the original chats", and searches appear as tool calls in the chat. The new experience saves topics "as you chat", viewable and editable under Settings > Your Claude, with background memory review on paid plans and removed lines kept up to 30 days. The legacy summary updated "every 24 hours". Projects have separate memory. Incognito chats are excluded. The doc does not say whether a reply shows which memory entries it used. — [Claude Help Center](https://support.claude.com/en/articles/11817273-using-claude-s-chat-search-and-memory-to-build-on-previous-context)
- **[product doc / blog]** Gemini: past-chat personalisation sits under a "Personal context" setting. Google says Gemini may indicate past-chat use in sources. Its thinking model "can show which data sources — your saved info, past chats or Search history — were used". Users can ask "Did you use any info from past chats?" Rolled out to free users Feb 2026, with the EU later and no work/school accounts. — [Gemini Help](https://support.google.com/gemini/answer/16598469?hl=en-GB); [Google blog](https://blog.google/products/gemini/gemini-personalization/); [9to5Google](https://9to5google.com/2026/02/26/gemini-past-chats-free/)
- **[spec]** OpenAI Model Spec ("Consider context carefully"): the assistant "must not make unsupported claims about what was saved, retained, retrieved, selected, deleted, forgotten, or accessible". It should "distinguish what the user said from what it inferred". After a forget request, it should avoid relying on that context. It should not claim durable deletion without verification. "The user should never have to wonder whether they would have gotten a better answer without personalization." — [model_spec.md](https://raw.githubusercontent.com/openai/model_spec/main/model_spec.md)
- **[research]** A CHI '26 study of ChatGPT memory reports that most participants had negative expectancy violations on learning what was remembered, and that they wanted more visibility, accessibility, transparency and control. This was seen via a university news page, not the paper itself. — [UGA Grady](https://grady.uga.edu/?p=33317)
- **[press/opinion]** An IBM Research quote: "Too much visibility into memory may overwhelm users. But too little undermines trust." — [IBM Think](https://ibm.com/think/news/when-ai-remembers). Gizmodo reports research finding most memories were created unilaterally by the chatbot. This is secondary reporting. — [Gizmodo](https://gizmodo.com/ai-chatbots-are-building-an-algorithmic-self-portrait-of-you-2000775529)
- **[UX framework]** NN/g lists transparency as one of five chatbot dimensions. No NN/g article specific to AI memory was found. — [NN/g](https://nngroup.com/articles/dimensions-of-ai-chatbots)

### Inferences
- A defensible pattern for showing "what I already know about you" combines three things. (1) A short inline line naming the facts or assumptions used in this answer, labelled as "you told me" vs "I'm assuming", per the Model Spec's said-vs-inferred rule. (2) A "memory updated"-style notice when something is saved automatically. (3) One tap to correct or forget. Because of the overwhelm-vs-trust tension, show it only when personal context actually changed the answer.

### Gaps
- No published A/B or usage numbers from any vendor on inline memory notices or assumption disclosure.

## 4. Multi-intent and topic switches

### Takeaway
Benchmarks show that interleaved intents and topic shifts measurably degrade models: wrong tool reused after a shift, global constraints forgotten, final values overwritten. Research systems (STITCH) index history by intent. No product doc describes keeping several open tasks per thread.

### Cited Findings
- **[research]** Myung 2026: with interleaved intents, tool-selection accuracy fell from about 100% to 76% on average (GPT-4o and Gemini-2.5-Flash ≥97%; Qwen3-32B 47%; Ministral-8B 37%). It dropped from 98% with 2 candidate tools to 64% with 5. Keeping an "at most 5 sentences" constraint fell from about 76% to 40% (GPT-4o 96%→63%). Observed failures: drifting from the global instruction, reusing the previous tool after a topic shift, overwriting with distractors. The paper tests no mitigations. — [arXiv 2603.01423](https://arxiv.org/html/2603.01423)
- **[research]** STITCH / CAME-Bench (Jan 2026): indexes each step of the trajectory with a contextual-intent label and retrieves history by matching the current intent. It is evaluated on interleaved, non-turn-taking interactions. — [arXiv 2601.10702](https://arxiv.org/html/2601.10702)
- **[research]** "Beyond Prompts" (NeurIPS 2024 D&B): models do well on single tasks but struggle when tasks are interleaved in one long conversation. — [arXiv 2409.20222](https://arxiv.org/html/2409.20222v1); [NeurIPS poster](https://nips.cc/virtual/2024/poster/97463)
- **[spec]** Model Spec default for ambiguity: assume earlier context is still relevant "when plausible". — [Model Spec](https://model-spec.openai.com/2025-12-18.html)

### Inferences
- Keep one task-state record per open task, each with an id, a one-line goal, a status and its own clarification ledger. Render all open tasks compactly but only the active task in full. Route each reply to a task explicitly, by id or a ranked guess, rather than letting the model infer from transcript proximity, which is the failure Myung observed. Wi's existing reply router ("act at ≥90 sure, else ask with every pending item + Something new") already matches this pattern.
- Fewer candidate tools or tasks per decision improves accuracy (98%→64% as candidates go 2→5). That argues for scoping the visible tools or tasks to the active one.

### Gaps
- No vendor documentation found on how ChatGPT, Claude or Gemini separate concurrent tasks within one thread.

## 5. Failure modes and mitigations

### Takeaway
The documented failures are context rot from length, early wrong assumptions that persist, drift from global constraints, distractor overwrites, state that silently disappears, and (by implication) a state summary that contradicts the transcript. The mitigations sources describe are: recite a short state at the end, keep errors visible as evidence, compact or clear old tool output, cap state size, and make memory claims verifiable.

### Cited Findings
- Context rot: recall degrades as context grows, in all models. — [Anthropic](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- Premature assumptions that the model then relies on: a 39% average multi-turn drop. — [Laban et al. 2025](https://arxiv.org/abs/2505.06120)
- Constraint drift and distractor overwrite after topic shifts. — [Myung 2026](https://arxiv.org/html/2603.01423)
- State loss: todo items disappeared between interactions. — [claude-code #7856](https://github.com/anthropics/claude-code/issues/7856)
- Hard size caps per block (`limit` in characters, shown to the agent as current/limit). Last-write-wins on shared blocks, with read-only recommended where agents shouldn't write. — [Letta](https://docs.letta.com/guides/agents/memory-blocks)
- Recitation at the end of context against goal drift; keep wrong turns as evidence; restorable compression. — [Manus](https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus)
- Compaction (recall first, then precision) and tool-result clearing. — [Anthropic](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- Don't claim saves or deletions you can't verify, and honour forget requests in later turns. — [Model Spec md](https://raw.githubusercontent.com/openai/model_spec/main/model_spec.md)

### Inferences
- **Stale state:** stamp each entry with `source_turn` and `updated_at`, and expire or supersede entries when the user restates a value. Treat the latest user statement as overriding the stored slot, since change-of-mind is the weakest case in Myung's data.
- **State vs transcript contradiction:** tell the model that the latest user message outranks the state block. Have a cheap post-turn updater (structured output) rewrite the state from the latest turn, rather than letting the main model hand-edit free text.
- **Over-long state:** cap it per task (Letta-style character limits), keep only open items in full, and collapse closed tasks to one line or drop them.
- **Cache:** render the volatile state block after the stable prefix so KV and prompt cache hits survive (Manus).

### Gaps
- No quantitative study found that compares "structured state block" against "transcript only" for chat assistants specifically. Manus and Anthropic report it qualitatively for agents.
- The "recap/snowball" mitigation numbers in Laban et al. were not retrieved; only the abstract was read.
