# Long-term conversational memory: benchmarks, quality, cost and latency trade-offs (2023–2026)

Labels used below: **[INDEP]** = academic or third-party benchmark paper; **[VENDOR]** = a memory vendor's claim about itself or a competitor; **[PREPRINT]** = an unreviewed single-team arXiv claim.

## LongMemEval: five abilities, headline results, design recommendations

### Takeaway
LongMemEval (500 questions, histories of about 115k tokens in _S and about 1.5M in _M) shows that stuffing full history into the context costs strong models about 30% accuracy, and weaker models 50–66%. Its three indexing tricks each add measurable gains: round-level values, fact-augmented keys, and time-aware queries. By late 2026, vendor and preprint systems claim 94–97% on LongMemEval-S, but none of these claims has been independently verified, and they use different reader and judge models.

### Cited Findings
- **Five abilities:** information extraction, multi-session reasoning, temporal reasoning, knowledge updates, abstention. It has 500 curated questions in histories that scale freely. [INDEP] — [LongMemEval abstract](https://arxiv.org/abs/2410.10813)
- **Sizes:** LongMemEval_S is about 115k tokens and about 50 sessions per question. LongMemEval_M is 500 sessions, about 1.5M tokens. 30 of the 500 questions are abstention questions, and a question can have up to 6 evidence sessions. [INDEP] — [LongMemEval HTML](https://arxiv.org/html/2410.10813)
- **Long-context accuracy, oracle (evidence sessions only) → full _S history:** GPT-4o 0.870→0.606 (−30.3%); with Chain-of-Note 0.924→0.640. Llama 3.1 70B 0.744→0.334 (−55.1%). Llama 3.1 8B 0.710→0.454. Phi-3 14B 0.702→0.380. Phi-3.5-mini 0.660→0.342. The paper summarises this as "30%–60%" drops. [INDEP] — [LongMemEval HTML](https://arxiv.org/html/2410.10813)
- **Commercial assistants (pilot study):** offline GPT-4o reading scored 0.918. ChatGPT's memory feature (GPT-4o) scored 0.577 (−37%), and Coze (GPT-4o) scored 0.330 (−64%). [INDEP] — [LongMemEval HTML](https://arxiv.org/html/2410.10813)
- **Value granularity (session decomposition):** storing rounds rather than whole sessions improves reading. Replacing raw rounds or sessions with summaries or extracted facts generally *hurts* QA. The exception is multi-session reasoning, where fact decomposition helps. [INDEP] — [LongMemEval HTML](https://arxiv.org/html/2410.10813)
- **Fact-augmented key expansion** (index key = raw value + extracted facts): +9.4% recall@k and +5.4% final accuracy on average. For example, Recall@5 with round values went from 0.582 to 0.644. [INDEP] — [LongMemEval HTML](https://arxiv.org/html/2410.10813)
- **Time-aware query expansion** (the LLM pulls a time range out of the question, which narrows the search): temporal-reasoning recall +11.3% with round values and +6.8% with session values, when GPT-4o does the extraction. Llama 3.1 8B is poor at this step. [INDEP] — [LongMemEval HTML](https://arxiv.org/html/2410.10813)
- **Reading strategy:** Chain-of-Note plus JSON-formatted retrieved items gives up to +10 absolute points of QA accuracy, even with oracle retrieval. [INDEP] — [LongMemEval HTML](https://arxiv.org/html/2410.10813)
- **Zep (Graphiti temporal knowledge graph) on LongMemEval_S** [VENDOR paper]:
  - Accuracy: gpt-4o-mini 55.4% (full context) → 63.8%; gpt-4o 60.2% → 71.2%.
  - Context: about 115k → 1.6k tokens.
  - Mean latency: 31.3 s → 3.20 s (gpt-4o-mini) and 28.9 s → 2.58 s (gpt-4o).
  - Where Zep did worse: single-session-assistant 94.6% → 80.4% (gpt-4o), and knowledge-update 76.9% → 74.4% (gpt-4o-mini).
  - Biggest gains: preference questions 20.0% → 56.7% and temporal questions 45.1% → 62.4% (gpt-4o).
  - Source: [Zep paper](https://arxiv.org/html/2501.13956)
- **Zep on DMR:** 94.8% vs MemGPT 93.4% vs full context 94.4% (gpt-4-turbo). With gpt-4o-mini, session summaries score only 88.0%, against 98.0% for full context. Zep itself calls DMR weak: about 60 messages, single-turn questions. [VENDOR] — [Zep paper](https://arxiv.org/html/2501.13956)
- **Chroma on LongMemEval:** every one of the 18 models tested scored higher with a focused prompt (about 300 tokens of relevant history) than with the full prompt (about 113k tokens). [INDEP-ish, Chroma is a retrieval vendor] — [Chroma Context Rot](https://www.trychroma.com/research/context-rot)
- **2026 claims (all self-reported):**
  - Mem0: 94.4% on LongMemEval. By category: single-session-user 98.6, single-session-assistant 98.2, knowledge-update 93.6, multi-session 88.0.
  - ByteRover: 92.8% on LongMemEval-S.
  - EverMemOS: 82% (LongMemEval-S).
  - Zep: still cited at 71.2%.
  - Source: [Mem0 benchmarks page](https://mem0.ai/library/agent-memory/ai-memory-benchmarks-in-2026)
- **Other claims:** Supermemory reports about 97% on LongMemEval-S with a GPT-4o reader [VENDOR]. Preprints report Agent Zero Memory 95.60% vs Mastra "observational memory" 94.87% [PREPRINT/VENDOR]. Source: [web search summary, Supermemory](https://supermemory.ai/research/longmembench/) and [Agent Zero Memory](https://arxiv.org/pdf/2608.29606). I did not read these directly, so verify them before quoting.

### Inferences
- The 2024 paper's own advice is that raw rounds should be the stored *value* and extracted facts should be the *key*. Storing only summaries or only facts loses detail on single-session questions.
- Zep's loss on single-session-assistant fits the same pattern: extraction-only memory forgets what the *assistant* said.
- Questions that depend on time ("when did I…", "what's my latest…") need explicit timestamps on memories, plus query-time range extraction by a capable model.
- The jump from about 60–71% (2024–25) to about 94% (2026) mostly comes from vendors tuning for the benchmark. Different readers and judges are used, so rankings cannot be compared across systems.

### Gaps
- I found no independent, same-harness re-run of the 2026 top LongMemEval claims (Mem0 94.4, Supermemory 97, Mastra 94.87).
- I did not find exact per-ability numbers for every long-context model in the 2024 paper; only the overall oracle→S drops were extracted.

## LoCoMo: setup, reported scores, and the Mem0/Zep/Letta disputes

### Takeaway
LoCoMo is short by modern standards: about 9k tokens in the original paper, about 16–26k tokens in the version vendors use. In Mem0's own 2025 paper, the full-context baseline (72.9 J) beat Mem0 (66.9) and came within 0.4 of Mem0g (68.4). Mem0's real case was 91% lower p95 latency and more than 90% fewer tokens. The vendor numbers are disputed, and the scores have drifted from about 66% to "92–95%" through self-reported re-runs.

### Cited Findings
- **Original LoCoMo:** built by LLM agents grounded in personas and temporal event graphs, then edited by humans. Conversations average about 300 turns and about 9K tokens, over up to 35 sessions. Tasks are QA, event summarisation and multimodal generation. Long-context LLMs and RAG improve results but "substantially lag behind human performance". [INDEP] — [LoCoMo](https://arxiv.org/abs/2402.17753)
- **Version used in the Mem0 paper:** 10 conversations, about 600 dialogues and about 26k tokens each, about 200 questions per conversation. The adversarial category was excluded because it has no ground truth. [VENDOR] — [Mem0 paper](https://arxiv.org/html/2504.19413)
- **Mem0 paper, overall LLM-judge J (2025)** [VENDOR]. Mem0 used gpt-4o-mini for the baselines. Source: [Mem0 paper](https://arxiv.org/html/2504.19413)

  | Method | Overall J | Tokens per query | Total latency p50 / p95 |
  |---|---|---|---|
  | Full context | 72.90 | 26,031 | 9.87 / 17.12 s |
  | Mem0g | 68.44 | 3,616 | 1.09 / 2.59 s |
  | Mem0 | 66.88 | 1,764 | 0.71 / 1.44 s (search p95 0.20 s) |
  | Zep (as run by Mem0) | 65.99 | 3,911 | 1.29 / 2.93 s |
  | Best RAG (k=2, 256-token chunks) | 60.97 | — | 0.80 / 1.91 s |
  | LangMem | 58.10 | 127 | 18.5 / 60.4 s (search p95 59.8 s) |
  | OpenAI memory | 52.90 | 4,437 | 0.47 / 0.89 s |
  | A-Mem | 48.38 | 2,520 | 1.41 / 4.37 s |

  Other RAG configurations ranged from 36.8 to 61.0.
- **Memory store size per conversation:** Mem0 about 7k tokens, Mem0g about 14k, Zep more than 600k. [VENDOR, Mem0 measuring Zep] — [Mem0 paper](https://arxiv.org/html/2504.19413)
- **Per category J:**
  - OpenAI memory was weakest on temporal questions (21.7 J), against Mem0g 58.1.
  - LangMem temporal: 23.4.
  - Source: [Mem0 paper](https://arxiv.org/html/2504.19413)
- **Headline framing:** "+26% vs OpenAI memory, 91% lower p95 latency, >90% token savings vs full context". [VENDOR] — [Mem0 abstract](https://arxiv.org/abs/2504.19413)
- **Zep's rebuttal** [VENDOR]:
  - Zep re-ran itself and got 75.14 ± 0.17 J, with search p95 0.632 s.
  - Zep says Mem0 misconfigured it in three ways: both speakers were put in the user role, timestamps were pasted into the message text instead of the created_at field, and searches ran one after another rather than in parallel.
  - Zep's criticisms of LoCoMo itself: conversations of about 16–26k tokens fit in context, so full context beats memory systems; no knowledge-update questions; category 5 is unusable; questions about images whose BLIP captions lack the needed details; misattributed speakers; ambiguous answers.
  - A banner on the post later claims 80% at under 200 ms.
  - The headline says "24%" while the body says about 10% relative.
  - Source: [Zep blog](https://www.getzep.com/blog/lies-damn-lies-statistics-is-mem0-really-sota-in-agent-memory/)
- **Counter-claims** (secondary reports, not read in primary form) [VENDOR]: Mem0 says it re-ran Zep at 58.44 ± 0.20 and raised the issue on Zep's repo (getzep/zep-papers #5). Source: [search summary incl. atlan / towardsai](https://atlan.com/know/zep-vs-mem0/)
- **Letta (Aug 2025)** [VENDOR]: a Letta agent with plain file tools (grep, search_files, open, close) over the raw LoCoMo history scored 74.0% with GPT-4o-mini. That beats Mem0's reported 68.5%. Letta's explanation is that models are heavily post-trained on file and coding tools. Letta also says Mem0 did not answer methodology questions. Source: [Letta blog](https://www.letta.com/blog/benchmarking-ai-agent-memory) (page returned 403; claims taken from search snippets and secondary write-ups, for example [aktagon](https://signals.aktagon.com/articles/2026/02/benchmarking-ai-agent-memory-is-a-filesystem-all-you-need/))
- **2026 self-reported LoCoMo scores** [VENDOR]: Mem0 92.5% (new April 2026 pipeline), Zep 94.7%, ZeroMemory 96.1%, ByteRover 92.2% or 96.1%, EverMemOS 92.3%, Dakera 88.2%. Mem0's own page warns these "used different model stacks, judges, and configurations". Source: [Mem0 benchmarks page](https://mem0.ai/library/agent-memory/ai-memory-benchmarks-in-2026)
- **Mem0's April 2026 algorithm:** single-pass, ADD-only extraction (no overwrite or delete); facts confirmed by the agent are stored at the same weight as the user's; entity linking; parallel semantic + BM25 + entity retrieval fused into one ranking. [VENDOR] — [Mem0 benchmarks page](https://mem0.ai/library/agent-memory/ai-memory-benchmarks-in-2026)
- **BEAM (ICLR 2026):** a newer, harder benchmark. It has 100 conversations of up to 10M tokens and 2,000 questions, testing 10 abilities including contradiction resolution and temporal ordering. Mem0 self-reports 64.1% on BEAM-1M and 48.6% on BEAM-10M. The paper's own LIGHT method claims +3.5–12.7% over the strongest long-context baselines. Source: [Mem0 benchmarks page](https://mem0.ai/library/agent-memory/ai-memory-benchmarks-in-2026)

### Inferences
- The only like-for-like comparison is the 2025 Mem0 table, and it is vendor-run. On a history of about 26k tokens, full context was the *most accurate* option. Memory systems won on cost and latency, not quality.
- LoCoMo cannot separate good memory systems from good full-context prompting, and it never tests knowledge updates. LongMemEval and BEAM are the better quality signals.
- The Letta result suggests that agentic search over raw history (grep or keyword search) is a strong, cheap baseline that any extraction pipeline should beat before it is adopted.
- The "ADD-only" design is a known risk for knowledge updates, because stale facts stay alongside new ones. Mem0 still self-reports 93.6 on knowledge-update questions.

### Gaps
- I did not read Mem0's primary rebuttal post or the zep-papers #5 issue. The 58.44 figure comes from a secondary source.
- I found no independent, same-harness, same-judge comparison of Mem0, Zep, Letta and LangMem from 2026.

## Long-context degradation: lost in the middle, context rot, effective vs advertised length

### Takeaway
Advertised windows overstate usable windows by roughly 2–4x. Most 128k models are reliable only to 32–64k on RULER, and 11 of 13 models fell below half their short-context score by 32k on NoLiMa. Accuracy also drops as the input grows even when the relevant fact is present. Stuffing full multi-session history therefore costs quality as well as money.

### Cited Findings
- **Lost in the Middle (Liu et al. 2023):** accuracy is U-shaped by position. It is highest when the relevant information is at the start or end and "significantly degrades" in the middle, "even for explicitly long-context models". [INDEP] — [arXiv 2307.03172](https://arxiv.org/abs/2307.03172)
- **RULER, claimed → effective length** [INDEP]:
  - GPT-4-1106: 128K → 64K
  - Llama 3.1 70B: 128K → 64K
  - Llama 3.1 8B: 128K → 32K
  - Qwen2-72B: 128K → 32K
  - Mistral-Large-2407: 128K → 32K
  - Command-R+: 128K → 32K
  - GLM4-9B: 1M → 64K
  - Gemini 1.5 Pro: 1M → >128K
  - Qwen3-235B: 128K → >128K

  "Effective" means scoring above Llama-2-7B's 85.6% at 4K. "Almost all models fall below the threshold before reaching the claimed context lengths", and models do this despite near-perfect vanilla needle-in-a-haystack scores. Source: [RULER](https://github.com/NVIDIA/RULER)
- **NoLiMa** (needles with little literal word overlap with the question): 13 models that claim at least 128K. 11 of them fall below 50% of their short-context baseline at 32K. GPT-4o, one of the best, drops from 99.3% to 69.7%. [INDEP] — [NoLiMa](https://arxiv.org/abs/2502.05167)
- **Chroma "Context Rot" (Hong, Troynikov, Huber, 14 Jul 2025):** 18 models, about 194k calls, task difficulty held constant.
  - Performance degrades as input length grows, faster when the needle and question are less similar, and further with distractors.
  - Logically coherent haystacks did *worse* than shuffled ones.
  - LongMemEval focused (about 300 tokens) beat full (about 113k tokens) for every model.
  - Claude models hallucinated least under distractors, but abstained more, which lowered their full-prompt scores. GPT models gave the most confident wrong answers.
  - Conclusion: "presence alone is insufficient". Context must be built deliberately.
  - Source: [Chroma](https://www.trychroma.com/research/context-rot)
- **LongMemEval:** the oracle → full-history drop is 30% for GPT-4o and 55% for Llama 3.1 70B. [INDEP] — [LongMemEval HTML](https://arxiv.org/html/2410.10813)

### Inferences
- Chat history is the worst case for context rot. It is coherent prose, full of near-duplicate distractors (earlier versions of the same fact), and the relevant turns usually sit in the middle.
- A realistic usable budget for history is well below the advertised window: tens of thousands of tokens, not hundreds of thousands, unless measured on your own model.
- Placing retrieved memories and recent turns at the end of the prompt, next to the user message, fits the U-curve.

### Gaps
- I could not extract Lost-in-the-Middle's exact numbers; the PDF was not parseable. The often-quoted figure is that GPT-3.5's mid-position 20-document accuracy falls below its closed-book score of about 56%; I could not verify it, so treat it as unverified.
- RULER and NoLiMa figures for 2026 frontier models (Claude 5 / GPT-6 generation) were not found in this pass.

## Cost and latency: tokens per turn, memory vs full history, prompt caching

### Takeaway
Full history costs O(history) input tokens every turn: about 26k on LoCoMo and about 115k on LongMemEval_S. Memory layers inject about 1.6–7k tokens, a 75–98% reduction. In the 2025 tests this meant about 7–12x lower p95 latency. Prompt caching cuts the price of a stable, growing prefix to 2.5–10% of the base input price on Anthropic and by up to 90% on OpenAI. That narrows the cost gap, but it does not fix the quality loss from long contexts.

### Cited Findings
- **Tokens per query:** full context 26,031; Mem0 1,764; Mem0g 3,616; Zep 3,911; OpenAI 4,437; LangMem 127. Total p95 latency: full context 17.1 s vs Mem0 1.44 s. LangMem's search p95 was 59.8 s, which makes it unusable for live chat in that setup. [VENDOR] — [Mem0 paper](https://arxiv.org/html/2504.19413)
- **Mem0 2026:** about 6.7–7.0K tokens per retrieval and p50 0.88–1.09 s across LoCoMo, LongMemEval and BEAM, vs "25,000+" tokens for full context (3–4x). Retrieval context grew about 4x between the 2025 and 2026 pipelines, from 1.8k to 7k. [VENDOR] — [Mem0 benchmarks page](https://mem0.ai/library/agent-memory/ai-memory-benchmarks-in-2026)
- **Zep on LongMemEval_S:** 115k → 1.6k tokens (−98.6%). Mean latency 31.3 s → 3.2 s, even though Zep's figure includes laptop-to-AWS network time. [VENDOR] — [Zep paper](https://arxiv.org/html/2501.13956)
- **Anthropic prompt caching:**
  - Writes: 1.25x base input (5-minute TTL) or 2x (1-hour TTL). Reads: 0.1x for most models, 0.05x for Opus 5.5/5.6 and Sonnet 5.5/5.6, 0.025x for Fable 5.x.
  - The TTL refreshes each time the cache is used.
  - Minimum cacheable prefix: 512 tokens on 5.x models.
  - Automatic caching moves the breakpoint forward each turn in multi-turn chats.
  - Any changing content (a timestamp, for example) before the breakpoint breaks the cache.
  - Caching does not change outputs, and cache hits do not count against rate limits.
  - Source: [Anthropic docs](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
- **OpenAI prompt caching:**
  - On by default; exact-prefix matching.
  - Discount: 50% at launch (Oct 2024), now "up to 90%" on cached input. The docs also mention a 1.25x write rate.
  - The cookbook says "up to 80%" lower time-to-first-token and up to 90% lower input cost, with longer inputs gaining more.
  - Source: [OpenAI announcement](https://openai.com/index/api-prompt-caching), [Prompt Caching 201](https://developers.openai.com/cookbook/examples/prompt_caching_201), [docs](https://developers.openai.com/api/docs/guides/prompt-caching)

### Inferences
- **Worked example** (my arithmetic, not sourced): with an append-only 50k-token history and a 0.1x read rate, each turn costs about 5k-token-equivalents plus the new turn's 1.25x write. That is comparable to injecting about 5–7k tokens of retrieved memory uncached.
  - Caching therefore makes "recent window + cached stable prefix" cost-competitive.
  - The cache is lost on idle gaps longer than the TTL (5 min / 1 h), which is the normal pattern for multi-session chat. The first turn of every session pays full price or the write premium.
- Rewriting or summarising older history in place changes the prefix and invalidates the cache. Summaries should therefore be appended or rotated at coarse boundaries (for example, at session start), not every turn.
- Memory extraction has its own cost: an LLM call per turn or session to write memories, which is not counted in the per-query figures above. Mem0g's graph doubles the store (about 14k vs 7k tokens).

### Gaps
- None of the sources reported the cost of memory *writes* (extraction tokens per turn) in a like-for-like way.
- I found no independent measurement of production cache hit rates for multi-session chat.

## Practical guidance: window sizes, when to summarise, summary faithfulness, evaluating memory in production

### Takeaway
There is no well-evidenced "N turns" rule. The evidence supports this layering:
1. a recent raw window, kept well under the model's effective length;
2. retrieval over raw rounds, indexed with extracted facts as keys and with timestamps;
3. small, stable profile facts.

Summaries are the weakest option on their own. They lost to full context on DMR (88% vs 98%), and LongMemEval found summaries and facts as stored values hurt QA. Production evaluation should use golden multi-session tests organised by the LongMemEval ability categories, especially knowledge updates, temporal questions and abstention.

### Cited Findings
- **Summaries as memory underperform:** on DMR with gpt-4o-mini, session summaries scored 88.0% vs 98.0% for the full conversation. [VENDOR paper] — [Zep paper](https://arxiv.org/html/2501.13956)
- Replacing raw sessions or rounds with summaries or facts "generally hurts" QA, except for multi-session reasoning. [INDEP] — [LongMemEval HTML](https://arxiv.org/html/2410.10813)
- **Recursive summarisation** (Wang et al. 2023): each new memory is built from the previous memory plus new dialogue. Its error analysis includes memories that infer wrong causal or referential links: drift errors that compound. [INDEP] — [arXiv 2308.15022](https://arxiv.org/abs/2308.15022)
- **Stale memory:** stale facts left in memory can cause the dialogue model to hallucinate (the "Pink Elephant" effect), so memory needs explicit update and forget operations. [INDEP] — [Keep Me Updated!](https://arxiv.org/pdf/2210.08750)
- **Question types to test:** extraction-based memory systems regress on what the assistant itself said (Zep −14 pts) and on knowledge updates with small models. OpenAI and LangMem memory were weakest on temporal questions (about 22–23 J). Golden tests should cover these specifically. [VENDOR] — [Zep paper](https://arxiv.org/html/2501.13956); [Mem0 paper](https://arxiv.org/html/2504.19413)
- **Abstention:** LongMemEval has 30 abstention questions. Chroma saw models that abstain more (Claude) lose benchmark points while hallucinating less, so pass/fail scoring can reward confident wrong answers. [INDEP] — [LongMemEval HTML](https://arxiv.org/html/2410.10813); [Chroma](https://www.trychroma.com/research/context-rot)
- **Benchmark scores depend on the evaluation harness:** reader model, judge model, dataset variant (_S vs full), how speaker roles and timestamps are passed, and parallel vs sequential search. Mem0 vs Zep differed by up to 17 J points on the same system. [VENDOR] — [Zep blog](https://www.getzep.com/blog/lies-damn-lies-statistics-is-mem0-really-sota-in-agent-memory/); [Mem0 benchmarks page](https://mem0.ai/library/agent-memory/ai-memory-benchmarks-in-2026)
- **Agentic search baseline:** file and grep tools over raw history scored 74% on LoCoMo with GPT-4o-mini. [VENDOR] — [Letta blog](https://www.letta.com/blog/benchmarking-ai-agent-memory)

### Inferences
- **Window size:** keep raw history plus injected memory comfortably inside the measured effective length. RULER's 32–64k for 128k models and NoLiMa's 32k cliff suggest a few thousand to about 20k tokens of history in practice. Also keep the most recent turns verbatim, since they carry the most relevant context and sit at the end of the prompt. This is an inference; no source gives a turn count.
- **Summaries:** summarise at session boundaries rather than mid-session; keep raw rounds retrievable so a summary is never the only copy; record timestamps and the source turn ids on each fact. For drift, never summarise a summary without access to the raw text, and periodically check a summary's facts against the raw turns (an LLM consistency check).
- **Production evaluation:** a fixed golden set of scripted multi-session conversations, each with probe questions for the five LongMemEval abilities. Include an update ("I moved to Pune"), an assistant-said recall question, a time question ("what did I say last week"), and an unanswerable question that must be declined.
  - Score with a fixed judge model and track tokens per turn and p95 latency next to accuracy.
  - Compare against two baselines: full context (for histories that fit) and raw-history search.

### Gaps
- No peer-reviewed study gives an optimal sliding-window size (turns or tokens) for multi-session chat.
- I found no standard benchmark or metric for cumulative summary drift across repeated summarisation. A JumpCloud glossary claims "up to 40% increase in hallucinatory drift", but it cites no study and was excluded.
- I found no published practitioner case study of golden multi-session regression suites with numbers.
