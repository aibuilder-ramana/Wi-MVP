# Research Papers: Planning, Long-Horizon Execution, Memory, Proactivity, Personalization and Coaching for a Long-Running Personal Goal Agent

Note on sourcing: figures marked (abstract) come from the paper's own arXiv abstract or summary as known/verified; figures marked (search-verified) were confirmed in this session's searches. Where only secondary or vendor sources were available, that is stated.

## 1. Goal decomposition and planning: what works, how reliable are LLM plans, what verifies them?

### Takeaway
Up-front decomposition helps (Least-to-Most, Plan-and-Solve, Tree of Thoughts), but LLM-generated plans are unreliable on their own: only a small share are executable/correct without an external checker. The strongest results come from (a) decomposing *as needed* when execution fails (ADaPT), (b) interleaving acting with reasoning (ReAct), (c) reflecting on failures (Reflexion), and (d) pairing the LLM with an external verifier/critic (LLM+P, LLM-Modulo). For a personal goal agent, "verifier" means checkable criteria, user confirmation and real-world progress signals, not the LLM grading its own plan.

### Cited Findings
- **Least-to-Most prompting (Zhou et al., ICLR 2023):** decompose a problem into simpler subproblems, solve sequentially. code-davinci-002 solves SCAN (incl. length split) at >=99% with 14 exemplars vs 16% with chain-of-thought (abstract) — [arXiv 2205.10625](https://arxiv.org/abs/2205.10625)
- **Plan-and-Solve prompting (Wang et al., ACL 2023):** zero-shot "first devise a plan, then carry it out" (PS+ adds detailed instructions); outperforms Zero-shot-CoT by a large margin across math/commonsense/symbolic datasets and is comparable to 8-shot CoT on math; targets missing-step and calculation errors (abstract) — [arXiv 2305.04091](https://arxiv.org/abs/2305.04091)
- **Tree of Thoughts (Yao et al., NeurIPS 2023):** search over multiple reasoning paths with self-evaluation and backtracking; Game of 24 with GPT-4: 4% (CoT) vs 74% (ToT) (abstract) — [arXiv 2305.10601](https://arxiv.org/abs/2305.10601)
- **ReAct (Yao et al., ICLR 2023):** interleaving reasoning traces with actions/observations; on ALFWorld and WebShop beats imitation/RL baselines by +34 and +10 absolute success-rate points with only 1-2 in-context examples (abstract) — [arXiv 2210.03629](https://arxiv.org/abs/2210.03629)
- **Reflexion (Shinn et al., NeurIPS 2023):** agent writes verbal self-reflections after failures into an episodic memory buffer and retries; 91% pass@1 on HumanEval vs 80% for GPT-4 baseline (abstract) — [arXiv 2303.11366](https://arxiv.org/abs/2303.11366)
- **ADaPT, As-Needed Decomposition and Planning (Prasad et al., Findings NAACL 2024):** recursively decomposes a sub-task only when the executor fails at it. With GPT-3.5: +28.3 points over ReAct on ALFWorld, +27 on WebShop, +33 on TextCraft; beats Plan-and-Execute by 28.3 pts and Reflexion by 14.1 (ALFWorld) / 9 (WebShop) / 20 (TextCraft) points; beats LATS on WebShop by 6 points (search-verified). Caveat: TextCraft is the authors' own dataset; GPT-3.5 only. — [arXiv 2311.05772](https://arxiv.org/abs/2311.05772); [ACL Anthology](https://aclanthology.org/2024.findings-naacl.264)
- **Voyager (Wang et al., 2023):** LLM agent in Minecraft with automatic curriculum, an ever-growing *skill library* of reusable code, and iterative prompting with environment feedback + self-verification. 3.3x more unique items, 2.3x longer distances, tech-tree milestones up to 15.3x faster than prior SOTA; skills transfer to new worlds (abstract) — [arXiv 2305.16291](https://arxiv.org/abs/2305.16291)
- **LLM+P (Liu et al., 2023):** LLM translates the natural-language problem into PDDL, a classical planner solves it, the LLM translates back. Paper reports LLM+P produces optimal solutions for most problems while LLMs alone fail to produce even feasible plans for most (abstract) — [arXiv 2304.11477](https://arxiv.org/abs/2304.11477)
- **"LLMs Can't Plan, But Can Help Planning in LLM-Modulo Frameworks" (Kambhampati et al., ICML 2024 position):** on average only ~12% of GPT-4-generated plans were executable without errors and goal-reaching; recommends generate-test loops with external model-based verifiers/critics and humans in the loop (search-verified) — [arXiv 2402.01817](https://arxiv.org/abs/2402.01817)
- **PlanBench numbers:** GPT-4 on Blocksworld ~34% (206/600 one-shot; 210/600 zero-shot), collapses to 4.3% one-shot / ~0.2% zero-shot on obfuscated "Mystery Blocksworld" — evidence of pattern matching rather than planning (search-verified via ICML slides) — [ICML 2024 slides](https://icml.cc/media/icml-2024/Slides/33965.pdf). Follow-up "LLMs Still Can't Plan; Can LRMs?" (2024): best non-reasoning LLM (LLaMA 3.1 405B) 62.6% on Blocksworld; reasoning models (o1) improve substantially but are not guaranteed correct — [arXiv 2409.13373](https://arxiv.org/abs/2409.13373)
- **Survey, "Understanding the planning of LLM agents" (Huang et al., 2024):** taxonomy of agent planning into five families: task decomposition, multi-plan selection, external-module-aided planning, reflection and refinement, memory-augmented planning; notes hallucination, plan feasibility and efficiency as open challenges — [arXiv 2402.02716](https://arxiv.org/abs/2402.02716)

### Inferences
- For "prepare for system design interviews" style goals, do coarse decomposition up front (milestones), but only decompose a milestone into daily/weekly tasks when it becomes current or when the user fails/stalls on it (ADaPT pattern). Deep up-front plans for months ahead are wasted effort and drift.
- The plan generator should not be its own verifier. Use structured checks (deadline feasibility vs user's stated available hours, dependency order, measurable criteria) plus user confirmation as the "Modulo" critic.
- Reflexion-style stored lessons ("user skips Monday sessions"; "too-long tasks get dropped") is a cheap, well-supported adaptation mechanism.
- Voyager's skill library maps to reusable plan templates per goal type (job search, fitness, interview prep) that improve over users.

### Gaps
- Almost all planning benchmarks are puzzles, household sims, web shopping or code. I found no benchmark of LLM plan quality for open-ended personal life goals with real-world outcome measurement.
- Plan-and-Solve exact per-dataset numbers not re-verified in this session.

## 2. Long-horizon agents: how long can they go, and how do they fail?

### Takeaway
Agent reliability decays with task length. METR finds the 50%-success time horizon doubling roughly every 7 months, but the 80% horizon is ~5x shorter. Long runs fail by compounding errors, self-conditioning on their own past mistakes, and "meltdown" loops, not just memory overflow. Checkpoints, fresh context, and replanning are the mitigations the evidence supports.

### Cited Findings
- **METR, "Measuring AI Ability to Complete Long Tasks" (Kwa et al., Mar 2025):** defines the 50% time horizon as the human time-to-complete of tasks a model succeeds on with 50% probability. The 50% horizon has grown exponentially 2019-2025 with doubling time ~7 months (possibly ~4 months in 2024); 80% horizons are ~5x shorter. Tasks are software/research only; METR warns about external validity of extrapolation (search-verified) — [arXiv 2503.14499](https://arxiv.org/abs/2503.14499); [METR page](https://metr.org/blog/2025-03-19-measuring-ai-ability-to-complete-long-tasks/)
- In the original METR paper, Claude 3.7 Sonnet had a 50% horizon of roughly 50 minutes (from paper; newer models have since been measured higher on METR's live page, not re-checked here) — [arXiv 2503.14499](https://arxiv.org/abs/2503.14499)
- **"The Illusion of Diminishing Returns: Measuring Long Horizon Execution in LLMs" (Sinha et al., ICLR 2026):** small per-step accuracy gains compound into exponentially longer completable tasks. Identifies *self-conditioning*: errors present in context make later errors more likely; this is not fixed by scaling model size, but "thinking"/reasoning mitigates it. v1 reported GPT-5 thinking executing 2,100+ steps vs Claude-4 Sonnet 432 (check later versions) (search-verified) — [arXiv 2509.09677](https://arxiv.org/abs/2509.09677)
- **Vending-Bench (Backlund & Petersson, Andon Labs, Feb 2025):** simulated vending business; each subtask simple, but runs exceed 20M tokens. Agents misinterpret delivery schedules, forget orders, or descend into tangential "meltdown" loops they rarely recover from; high variance across runs even for top models; breakdowns not clearly tied to context-window fill (search-verified) — [arXiv 2502.15840](https://arxiv.org/abs/2502.15840). Vending-Bench 2 extends to a simulated year with adversarial suppliers — [Epoch AI](https://epoch.ai/benchmarks/vending-bench-2)
- **LoCoMo (Maharana et al., ACL 2024):** even with long-context LLMs and RAG, models "substantially lag behind human performance" on tracking long-range temporal and causal dynamics across up to 35 sessions (see section 3) — [arXiv 2402.17753](https://arxiv.org/abs/2402.17753)

### Inferences
- A weeks/months goal agent should NOT be one continuous agent loop. Each check-in should be a short, fresh episode that loads a compact, structured goal state (plan, progress log, open commitments) rather than replaying the raw history; this avoids self-conditioning on earlier mistakes.
- Persist state in a database (the plan is the source of truth), and treat each LLM turn as a short task well inside the reliable (80%) horizon.
- Scheduled replanning checkpoints (e.g., weekly review) are the long-horizon analogue of ADaPT/Reflexion: compare plan vs actual, then revise.
- Guard against "meltdown" loops: cap retries, detect repeated identical outputs, and escalate to the user.

### Gaps
- No found study measures drift for agents managing a human's goal over weeks; METR tasks are software-only.
- Exact current METR frontier horizon (late 2026) not checked.

## 3. Long-term memory for personal agents

### Takeaway
Raw long context is not enough: commercial assistants and long-context LLMs lose ~30%+ accuracy on facts spread across sessions, with temporal reasoning and knowledge updates the weakest areas. Structured memory (extracted facts, timestamps, knowledge-update handling, reflection summaries, graph links) beats full-context on cost and latency and often accuracy. Most headline numbers come from the memory vendors themselves.

### Cited Findings
- **Generative Agents (Park et al., UIST 2023):** memory stream of observations; retrieval scored by recency (exponential decay), importance (LLM-rated 1-10), and relevance (embedding similarity); periodic *reflection* synthesizes higher-level insights; *planning* creates day plans recursively decomposed. Ablation: each of observation, planning and reflection contributes to believability; full architecture vs no-memory/planning/reflection gave Cohen's d = 8.16; TrueSkill μ: no-reflection 26.88, no reflection+planning 25.64, crowdworker 22.95, no memory/planning/reflection 21.21 (search-verified). Known failure: agents retrieve wrong memories or embellish — [arXiv 2304.03442](https://arxiv.org/abs/2304.03442)
- **MemGPT (Packer et al., 2023):** OS-style virtual context management: a small main context plus external archival/recall storage, with the LLM paging info in/out via function calls; evaluated on document analysis and multi-session chat (abstract) — [arXiv 2310.08560](https://arxiv.org/abs/2310.08560)
- **MemoryBank (Zhong et al., AAAI 2024):** long-term memory for companion chatbots with forgetting/reinforcement inspired by the Ebbinghaus forgetting curve, plus a user-portrait summary; demonstrated in "SiliconFriend" (abstract) — [arXiv 2305.10250](https://arxiv.org/abs/2305.10250)
- **LoCoMo (Maharana et al., ACL 2024):** very long-term conversations averaging 300 turns and ~9K tokens over up to 35 sessions; tasks: QA, event summarization, multimodal dialogue. LLMs struggle with long-range temporal and causal dynamics; long-context and RAG help but remain well below humans (fetched abstract) — [arXiv 2402.17753](https://arxiv.org/abs/2402.17753)
- **LongMemEval (Wu et al., ICLR 2025):** 500 questions testing five abilities: information extraction, multi-session reasoning, temporal reasoning, knowledge updates, abstention. Commercial assistants and long-context LLMs show ~30% accuracy drop; pilot: ChatGPT and Coze (GPT-4o) dropped 37% and 64% vs reading evidence directly; long-context LLMs drop 30-60%. Proposed design: session decomposition into rounds, fact-augmented key expansion for indexing, time-aware query expansion (search-verified). Critique: ConvoMem (Salesforce, Nov 2025) argues LongMemEval's heterogeneous categories can be gamed stylistically — [arXiv 2410.10813](https://arxiv.org/abs/2410.10813)
- **A-MEM (Xu et al., 2025):** Zettelkasten-style agentic memory: each new note gets LLM-generated keywords/tags/context, links to related notes, and triggers "memory evolution" (updates of older notes). Reports gains over LoCoMo baseline, ReadAgent, MemGPT, MemoryBank across six foundation models on LoCoMo (exact per-category numbers not verified here) — [arXiv 2502.12110](https://arxiv.org/abs/2502.12110)
- **Mem0 (Chhikara et al., Apr 2025, vendor paper):** extract-then-update pipeline (LLM decides ADD/UPDATE/DELETE/NOOP per candidate fact) plus a graph variant (Mem0g). On LoCoMo: 26% relative improvement in LLM-as-judge score over OpenAI's memory; 91% lower p95 latency and >90% token-cost savings vs full-context (search-verified). Vendor-authored — [arXiv 2504.19413](https://arxiv.org/abs/2504.19413)
- **Zep / Graphiti (Rasmussen et al., Jan 2025, vendor paper):** temporal knowledge graph with a bi-temporal model (event time vs ingestion time), edge invalidation on contradicting facts. DMR: 94.8% vs MemGPT 93.4%; LongMemEval: up to 18.5% accuracy improvement with ~90% lower latency vs full-context baseline (median ~2.58s vs 28.9s with GPT-4o, per Zep blog). Vendor-authored — [arXiv 2501.13956](https://arxiv.org/abs/2501.13956); [Zep blog](https://blog.getzep.com/state-of-the-art-agent-memory/)

### Inferences
- Goal agent memory should be split: (a) *semantic/structured*: the goal, plan, milestones, preferences, constraints (hours/week, deadlines), stored as typed records with valid-from/valid-to timestamps; (b) *episodic*: check-in log ("did 2 of 3 sessions week 3, cited travel"), compressed into periodic reflections (weekly summary) à la Generative Agents.
- Knowledge updates and temporal reasoning are the weakest areas in every benchmark; explicit supersession (Zep's edge invalidation, Mem0's UPDATE/DELETE) is the direct fix for "user changed target weight" or "interview date moved".
- Do not trust vendor numbers (Mem0 vs Zep have publicly disputed each other's LoCoMo results); evaluate on your own data.
- Abstention ("I don't know your current weight") is a tested ability and should be designed for, rather than hallucinating stale values.

### Gaps
- No independent head-to-head of Mem0, Zep, A-MEM under identical settings was verified in this session.
- I found no benchmark specifically for goal-progress memory (tracking commitments and adherence over weeks).

## 4. Proactive agents: when to speak up, and annoyance

### Takeaway
Proactivity is learnable but current models are mediocre at deciding *when* to help: on ProactiveBench, fine-tuned 7-8B models reach only ~66% F1 at predicting whether and how to intervene. HCI work consistently finds timing matters more than content quality, and repeated or frequent unprompted suggestions cause annoyance and loss of agency.

### Cited Findings
- **"Proactive Agent: Shifting LLM Agents from Reactive Responses to Active Assistance" (Lu et al., ICLR 2025):** builds ProactiveBench from real human activity data (6,790 training events, 233 test events); a reward model simulating human accept/reject judgment reaches up to 91.80% F1 agreement with humans. Fine-tuned Qwen2-7B-Instruct reaches 66.47% F1 at proactively offering assistance; fine-tuned LLaMA-3.1-8B 66.25% (v3), vs untuned LLaMA-3.1-8B 55.06% (v3; v1 reported 44.78%). Version numbers differ across arXiv versions (search-verified) — [arXiv 2410.12361](https://arxiv.org/abs/2410.12361); [ICLR 2025 PDF](https://proceedings.iclr.cc/paper_files/paper/2025/file/75c37811e830bf029584b1c6fac17726-Paper-Conference.pdf)
- **"Sensing What Surveys Miss" (2026):** cites prior work finding "timing matters more than content quality" and that too-frequent suggestions hurt users; argues proactive support must be personalized via user modeling to balance help vs agency (search snippet; not read in full) — [arXiv 2602.00880](https://arxiv.org/abs/2602.00880)
- **GIDEA generative-agent platform (2025):** in simulated studies, users initially appreciated interventions, but repeated suggestions sometimes provoked annoyance (search snippet) — [arXiv 2505.09938](https://arxiv.org/abs/2505.09938)
- **LlamaPIE (2025):** proactive in-ear assistant; users found it much less disruptive than a reactive system, attributed to deciding when to speak and keeping interventions short (search snippet) — [arXiv 2505.04066](https://arxiv.org/abs/2505.04066)
- **"Substance over Style: Evaluating Proactive Conversational Coaching Agents" (2025):** evaluates coaching agents with SMART-based items (helped define specific goal, set progress criteria, guided toward realistic goal); title reflects finding that substance of coaching matters more than conversational style (search snippet; details not verified) — [arXiv 2503.19328](https://arxiv.org/abs/2503.19328)
- **Survey of proactive dialogue systems (Deng et al., IJCAI 2023):** frames proactivity as clarification, target-guided conversation, and non-collaborative dialogue — [arXiv 2305.02750](https://arxiv.org/abs/2305.02750)

### Inferences
- A ~66% F1 ceiling means an LLM alone should not decide freely when to ping. Use deterministic triggers (scheduled check-in time chosen with the user, missed milestone, approaching deadline, calendar gap) and let the LLM decide only content and whether the trigger is worth acting on.
- Rate-limit nudges per user, back off after ignored messages, and let users set cadence: annoyance comes from repetition/frequency.
- Track accept/ignore/reject of each nudge as the training/feedback signal (ProactiveBench's reward-model approach is essentially this).

### Gaps
- I found no longitudinal field study quantifying optimal check-in frequency for LLM goal agents (e.g., daily vs weekly) with dropout/annoyance metrics.
- Several 2026 proactive-timing papers were seen only as snippets.

## 5. Personalization and user modeling

### Takeaway
Frontier models remember stated facts reasonably but are poor at applying a user's *current* situation and evolving preferences: ~50% overall on PersonaMem, 30-50% on incorporating the latest user state, and 37-48% on implicit personalization in PersonaMem-v2.

### Cited Findings
- **PersonaMem, "Know Me, Respond to Me" (Jiang et al., COLM 2025):** 180+ simulated user-LLM histories with up to 60 sessions across 15 scenarios. GPT-4.1, GPT-4.5, o4-mini, o1, Gemini-2.0-Flash reach only ~50% overall accuracy; Llama-4-Maverick ~43%. Models get 60-70% on recalling facts and tracking preference changes, but only 30-50% on incorporating users' latest situation into responses (search-verified) — [arXiv 2504.14225](https://arxiv.org/abs/2504.14225)
- **PersonaMem-v2 (Dec 2025):** frontier LLMs reach only 37-48% on implicit personalization; an RL-fine-tuned Qwen3-4B reaches 53%, reported to beat GPT-5 (search-verified, authors' claim) — [arXiv 2512.06688](https://arxiv.org/abs/2512.06688)
- LongMemEval's "knowledge updates" category (section 3) independently shows updating beliefs about the user is a weak point — [arXiv 2410.10813](https://arxiv.org/abs/2410.10813)

### Inferences
- Keep an explicit, structured, timestamped user profile (current constraints, latest status, preferences) injected into every check-in, rather than relying on the model to infer the latest state from history.
- Ask, don't infer, for high-stakes changes (new deadline, changed availability); confirm inferred preference changes.

### Gaps
- No benchmark found that tests personalization of *plans* (e.g., adapting a study plan to schedule changes).

## 6. LLM goal-setting, coaching and behavior change

### Takeaway
LLM coaches reliably improve the *form* of goals (more SMART, better action plans) and can raise readiness/confidence in short-term MI studies, but evidence for durable behavior change is thin and mixed. A 2026 RCT found improved goal quality without improved commitment, and a 2026 paper warns AI-authored goals can be "optimized but unowned", weakening motivation.

### Cited Findings
- **Schimpf et al., CHI 2026 RCT (goal-setting chatbots):** LLM chatbots grounded in goal-setting theory and implementation intentions; *feedback* on the user's goal improved goal quality more than guidance alone; adaptive suggestions were less effective; chatbots raised goal and action-plan quality but did NOT increase goal commitment or intention to act (search-verified, abstract level) — [arXiv 2602.08636](https://arxiv.org/abs/2602.08636)
- **"Optimized but Unowned: How AI-Authored Goals Undermine the Motivation They Are Meant to Drive" (2026):** LLM-authored goals score markedly higher on SMART criteria than self-authored goals, but may be held more weakly; SMART is a checklist of form, not a model of why goals work (search snippet) — [arXiv 2605.12344](https://arxiv.org/abs/2605.12344)
- **Bloom (2025):** 4-week randomized field study (N=54) of an LLM physical-activity coach using MI strategies and a validated health-coaching program vs no-LLM control; LLM group showed stronger beliefs that activity was beneficial and greater enjoyment (search snippet; activity outcome not verified) — [arXiv 2510.05449](https://arxiv.org/abs/2510.05449)
- **Fully generative MI chatbot for smoking cessation (Mahmood et al., Findings ACL 2025):** GPT-4-class MI counsellor, 106 participants; confidence to quit rose an average 1.7 points on a 0-10 scale one week later (search snippet; check paper) — [arXiv 2505.17362](https://arxiv.org/abs/2505.17362); [ACL Anthology](https://aclanthology.org/2025.findings-acl.1283). Earlier partially generative work found much of the effect came simply from asking questions — [JMIR Mental Health 2023](https://mental.jmir.org/2023/1/e49132)
- **GPTCoach (Jörke et al., CHI 2025):** LLM physical-activity coach implementing a motivational-interviewing-based onboarding with tool access to wearable data — [arXiv 2405.06061](https://arxiv.org/abs/2405.06061)
- **Reviews:** 2025 JMIR mHealth systematic review of RCTs of NLP chatbots for diet, physical activity, smoking — [JMIR mHealth 2025](https://mhealth.jmir.org/2025/1/e66403); 2026 JMIR scoping review of LLM agents in cardiometabolic care: "instruction on how to perform behavior" found in 30/38 (79%) studies, but scoping only, no effectiveness pooling — [JMIR 2026](https://www.jmir.org/2026/1/e89190); pre-LLM 2021 review: chatbots *may* improve physical activity but no definitive efficacy conclusions for PA/diet/weight loss — [PMC8665320](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC8665320/)

### Inferences
- Let the user author the goal; the agent should give feedback to make it specific/measurable and propose an implementation intention ("if it's 7am Tuesday, then I do one system-design problem"), not hand over a finished AI-written plan. This protects ownership/commitment.
- MI-style open questions and reflections are cheap and well-supported for the intake/clarification step and for re-engagement after lapses.
- Measure actual behavior (sessions done, applications sent, weigh-ins), not only goal quality or user satisfaction; the literature mostly shows the latter improving.

### Gaps
- I found no RCT showing an LLM agent producing sustained (multi-month) goal attainment for job search or interview prep; evidence is concentrated in health behaviors and short (1-4 week) follow-ups.
- Effect sizes for Bloom and Schimpf et al. not verified beyond abstracts.
