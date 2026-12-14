# Academic literature relevant to Wi's reply router, clarification, slot filling, confirmation and proactivity

Scope note: notes come from roughly 17 searches and fetches (abstracts, HTML versions and search snippets). Only RIFTS and ToolSandbox were read in depth. Numbers that came only from snippets are marked "(snippet)". Vendor-authored work is flagged: ToolSandbox is from Apple, tau-bench from Sierra, and "Lost in Conversation" from Microsoft and Salesforce.

## 1. LLM dialogue state tracking (DST): how reliable is it, and which representations work?

### Takeaway
LLM DST has improved a lot, but the best published zero-shot numbers on MultiWOZ are still about 40-55% joint goal accuracy (JGA). That means roughly every second multi-slot turn has at least one slot wrong. Structured representations, such as function or tool schemas and slot descriptions, and self-correction loops help most. Wi's router tracks several waiting items at once, which is the hard case, so its output should be checked by code and kept small.

### Cited Findings
- FnCTOD frames DST as function calling, one function per domain with slots as arguments. It reports a +5.6% average JGA gain over ChatGPT and shows this can be added to chat-tuned LLMs without losing their response ability (snippet) — [FnCTOD, arXiv 2402.10466](https://www.arxiv.org/pdf/2402.10466)
- A 2026 preprint (ReacTOD) reports 52.71% JGA on MultiWOZ 2.1 with gpt-oss-20B in a bounded ReAct self-correction loop. It cites the previous zero-shot best as FnCTOD with GPT-4 at 38.71% JGA. Numbers vary by MultiWOZ version, backbone and open-vocabulary constraints (snippet) — [arXiv 2605.19077](https://arxiv.org/html/2605.19077v1)
- LDST (an instruction-tuned open LLM with domain-slot prompts) raises cross-domain "zero-shot" JGA from 65.3% to 82.2%. Here "zero-shot" means trained on other MultiWOZ domains, which is much looser than true zero-shot (snippet) — [LDST, arXiv 2310.14970](https://arxiv.org/pdf/2310.14970)
- DST-as-SRP (structured prompting of a black-box LLM) reports +20 / +3 / +2 points of strict JGA on MultiWOZ 2.1, MultiWOZ 2.4 and SGD. The authors say the gains do not come only from a larger model (snippet) — [arXiv 2409.15861](https://arxiv.org/html/2409.15861v2)
- A 2025 paper evaluates LLM DST when several users talk in one dialogue and finds it degrades. The setting is analogous to several interleaved threads (snippet) — [arXiv 2506.10504](https://arxiv.org/pdf/2506.10504)
- In ToolSandbox (Apple), "State Dependency" tasks show models issuing parallel calls to dependent tools and losing track of pending fixes. Claude-3-Sonnet scores 84.5 and GPT-4-0125 scores 69.2 on this category, so bigger models are not always better here — [ToolSandbox, arXiv 2408.04682](https://arxiv.org/html/2408.04682v1)

### Inferences
- Wi's design is close to function-calling DST: one structured call, a typed decision and item codes. That is the best-supported representation in the literature. Two things should help further. Each waiting item could be presented as a typed "slot" with a short description, the expected answer type and allowed values, rather than free text. Code could also check the output, for example rejecting an answer code that does not exist or a yes/no given to a non-binary item, before one bounded retry, which is the ReacTOD-style self-correction idea.
- JGA around 40-55% is per turn across many slots. Wi's router usually has few waiting items, so it should do better, but errors grow with the number of open items. Capping how many waiting items the router sees (most recent or most relevant N) is a supported mitigation.

### Gaps
- I found no published accuracy for "router over a list of pending questions" as such. The closest benchmarks are DST and multi-intent. Wi's own eval set is the only direct measure.
- I did not verify FnCTOD's absolute JGA table directly. The 38.71% figure comes from the ReacTOD citation.

## 2. Multi-intent detection and segmentation in one utterance

### Takeaway
Even supervised specialist models get the whole utterance right (all intents and all slots) only 51-59% of the time on MixATIS and about 85-86% on MixSNIPS. LLMs with SFT reach or slightly exceed this, but only with entity-level reformulation. Multi-intent remains a major error source, so Wi's "answer several items + leftover new request" output is the riskiest field.

### Cited Findings
- MISCA (RoBERTa-base, supervised) gets 59.1% overall accuracy on MixATIS and 86.2% on MixSNIPS. Overall accuracy is the share of sentences with every intent and slot correct (snippet) — [MISCA, arXiv 2312.05741](https://arxiv.org/pdf/2312.05741)
- A supervised contrastive model gets 81.5% intent accuracy but only 51.5% sentence-level frame accuracy on MixATIS, and 97.8% intent / 85.4% frame accuracy on MixSNIPS (snippet). The gap shows that detecting the intents is easier than attaching each slot to the right intent — [arXiv 2308.14654](https://arxiv.org/pdf/2308.14654)
- ECLM (an LLM reformulating slot filling as entity detection) beats Uni-MIS by about 3.7 points (MixATIS) and 3.1 points (MixSNIPS) on overall accuracy, and beats plain LLM SFT by 8.5% and 21.2%. The authors say LLMs "may match or even surpass" the best multi-intent SLU models. All of this involves fine-tuning, not zero-shot (snippet) — [ECLM, arXiv 2403.04481](https://arxiv.org/html/2403.04481v2)
- A 2026 paper argues that LLMs getting lost in multi-turn conversation comes from a pragmatic mismatch between what the user expressed and what the model interpreted. It reports that adaptively rewriting the input recovers much of the lost performance (snippet) — [arXiv 2602.07338](https://arxiv.org/pdf/2602.07338)

### Inferences
- Wi's "rewritten complete request" plus "leftover new request" is a decompose-then-route strategy. The 2602.07338 rewriting result supports it. The frame-accuracy gap suggests the error to test for is mis-assignment, meaning the right content attached to the wrong waiting item, not missed intents.
- A cheap safeguard: when the router assigns answers to 2 or more items and any of them is a write action, echo the mapping back in the confirmation ("Booking: yes. Reminder: 5 pm"). That turns a silent mis-assignment into a visible one.

### Gaps
- I found no zero-shot GPT-4-class numbers on MixATIS/MixSNIPS in the sources I read.
- I found no work on multi-intent detection where the intents answer previously asked questions (answer-to-pending-question linking). This seems understudied.

## 3. Clarifying questions: when to ask vs assume, question quality, options

### Takeaway
The main failure in the literature is under-asking. LLMs clarify far less than humans and presume common ground. Preference tuning makes this worse. Benchmarks also report over-asking about low-impact details, and newer work frames the choice as value of information. Wi's "score each missing fact by changes_answer x cost_if_wrong, ask 1-3, assume and state the rest" closely matches the value-of-information framing that recent work converges on. The "never a second round" rule fits the evidence that multi-turn underspecification compounds errors.

### Cited Findings
- On RIFTS (about 1,740 tasks from real WildChat/Bing/MultiWOZ logs), frontier models score about 24-27%: GPT-4o 25.26%, Claude 3.5 Sonnet 26.95%, Llama 3.1 70B 23.88%. All are below a 33% random baseline. They score 96% on tasks needing no grounding but about 2% on tasks that need clarification or follow-up. Failure is under-initiation — [RIFTS, arXiv 2503.13975](https://arxiv.org/html/2503.13975v2)
- In real logs, LLMs clarify in 2% of turns vs 6% for people. Users ask about 15.6x more follow-ups than assistants (about 1.7x in human-human MultiWOZ). Assistants "over-respond" in 45% of turns. After one repair turn, the chance of another rises from 0.12 to 0.30, so failures compound — [RIFTS, arXiv 2503.13975](https://arxiv.org/html/2503.13975v2)
- A simple forecaster that decides whether to add a clarify or follow-up prompt ("+GROUND") raised Llama 3.1 8B from about 24% to 54.48% on RIFTS. The authors call it "far from perfect" — [RIFTS](https://arxiv.org/html/2503.13975v2)
- Off-the-shelf LLM generations are 77.5% less likely than humans to contain grounding acts (clarification, acknowledgement), and training on preference data reduces them — [Grounding Gaps, NAACL 2024, arXiv 2311.09144](https://arxiv.org/abs/2311.09144)
- CLAMBER (about 12K ambiguous queries, ACL 2024): chain-of-thought and few-shot prompting yield only marginal gains in identifying ambiguity and can increase overconfidence. LLMs ask low-quality clarifying questions because they cannot assess their knowledge boundaries — [CLAMBER, arXiv 2405.12063](https://arxiv.org/abs/2405.12063)
- "Clarify When Necessary" (Zhang and Choi) splits the problem into deciding when to clarify, what to ask, and how to use the answer. It proposes INTENT-SIM, which simulates possible user intents and uses their spread as an uncertainty signal for whether to ask. The user's "intent-sim" comes from this paper. I read only the title and abstract-level description — [arXiv 2311.09469](https://arxiv.org/pdf/2311.09469)
- STaR-GATE (Stanford): a Questioner is fine-tuned on questions that raise the likelihood of a good final answer, playing against simulated users with hidden preferences. After 2 iterations, its responses are preferred over the initial model's on 72% of tasks. The paper notes RLHF is negatively correlated with asking follow-up questions — [STaR-GATE, arXiv 2403.19154](https://arxiv.org/abs/2403.19154)
- "Modeling Future Conversation Turns" (ICLR 2025) labels preferences by simulating the outcome of future turns rather than judging only the current response. It reports about +5% F1 against the set of answers for the different interpretations — [arXiv 2410.13788](https://arxiv.org/abs/2410.13788v2)
- ClarifyBench (Nov 2025, multi-turn tool calling): existing approaches "often produce unnecessary clarifications and assumption of inappropriate default arguments". It frames question selection as Bayesian value of information (snippet) — [arXiv 2511.08798](https://www.arxiv.org/pdf/2511.08798)
- LHAW (Feb 2026, controlled underspecification in long-horizon tasks): GPT-5.2 over-clarifies and Gemini models under-clarify. It proposes a Gain/Q metric, the gain per question asked (snippet) — [LHAW, arXiv 2602.10525](https://arxiv.org/html/2602.10525v1)
- InteractComp: search agents on ambiguous queries that need interaction reach only about 6-14% (snippet) — [arXiv 2510.24668](https://arxiv.org/html/2510.24668v1)
- In e-commerce customer care (EACL 2026 industry), fine-tuned small open models ask clarifying questions at about 8x lower inference cost than proprietary LLMs (snippet). This supports using a fast tier for clarification — [2026.eacl-industry.14](https://aclanthology.org/2026.eacl-industry.14.pdf)
- Rahmani et al. study which clarifying-question features predict user satisfaction, such as length and sentiment. Poorly formed questions frustrate users (snippet) — [arXiv 2402.01934](https://arxiv.org/pdf/2402.01934)

### Inferences
- Support: Wi's scored-ask approach is the value-of-information policy that ClarifyBench and LHAW recommend. "Assume and state the rest" is the right remedy for the 45% over-response / presumed-common-ground pattern, because the stated assumption works as an implicit grounding act the user can correct.
- Challenge: CLAMBER and RIFTS show LLMs are poor at deciding whether something is ambiguous. Wi relies on one LLM call to list missing facts and score them, and that call likely under-lists. INTENT-SIM suggests an improvement: sample 2-3 interpretations of the request and treat disagreement between them as a missing fact. This costs one extra fast call and only makes sense for high-stakes questions.
- Option-based questions ("likely options") are well-motivated by the satisfaction work and lower the user's effort. Measure Gain/Q (LHAW) on Wi's evals: how often the answer changed because of the question.
- "Never a second round" is supported by "Lost in Conversation" (section 5) and RIFTS compounding (0.12 to 0.30). The risk is when the user's answer is itself unclear. In that case "assume, state and allow correction" beats asking again.

### Gaps
- The "Is That Clear?" user study on the effects of clarifying questions on trust and satisfaction (arXiv 2611.01087) was found but not read.
- I found no WhatsApp- or messaging-specific study of clarification fatigue.

## 4. Grounding, confirmation, conversation repair and user corrections

### Takeaway
LLMs rarely produce grounding acts, and repairs compound. The literature supports making grounding explicit and cheap. ToolSandbox shows that premature disambiguation (picking the first match) and hallucinated arguments are the common tool-level failures, so explicit confirmation of write actions and quoting the user's words are well-supported.

### Cited Findings
- Grounding acts are 77.5% less frequent in LLM output than in human turns — [arXiv 2311.09144](https://arxiv.org/abs/2311.09144)
- Early grounding failures predict later breakdowns, and the probability of another repair turn rises from 0.12 to 0.30 after a prior one — [RIFTS](https://arxiv.org/html/2503.13975v2)
- ToolSandbox: when a tool returned several matching locations, GPT-4o picked the first instead of asking. When information was missing, models invented arguments. GPT-4 made up a current timestamp, and GPT-3.5 called a nonexistent tool — [ToolSandbox](https://arxiv.org/html/2408.04682v1)
- On ToolSandbox "Insufficient Information", scores are inversely related to general capability: GPT-4o 42.0, GPT-4-0125 33.6, GPT-3.5 22.3, Claude-3-Opus 57.3, Gemini-1.5-Pro 76.2. Stronger tool callers are more eager to act on missing information — [ToolSandbox](https://arxiv.org/html/2408.04682v1)
- tau2-bench (Sierra): success drops by about 20 points pass^1 when the agent must guide a user who also acts (dual control) instead of acting alone. Communication and coordination are the bottleneck (snippet) — [tau2-bench, arXiv 2506.07982](https://arxiv.org/pdf/2506.07982)
- A SIGDIAL 2026 survey on conversational grounding in LLM task-oriented dialogue exists. Only its abstract and introduction were seen — [2026.sigdial-1.11](https://aclanthology.org/2026.sigdial-1.11.pdf)

### Inferences
- Wi's "write actions always need an explicit yes" plus "quote from the user's words" directly targets the two ToolSandbox failure modes. The capability-inverse result is a strong argument to keep the code-level gate rather than trust a better model.
- Confirmation fatigue: classic spoken-dialogue practice uses explicit confirmation for irreversible or high-cost actions and implicit confirmation (echo the value in the next turn) for the rest. Wi already does this split with explicit yes for writes and "assume and state" for answers. No 2023-2026 quantitative study of confirmation fatigue in LLM assistants was found.
- For user corrections ("no, I meant..."), the router's "modify" decision is the repair path. RIFTS compounding suggests a repair turn should reuse the earlier draft and change only the corrected field, not regenerate. Corrections should also enter the router's 2-turn window with priority.

### Gaps
- I found no recent quantitative implicit-vs-explicit confirmation study for LLM agents. The classic SDS literature (pre-2015) was not fetched.

## 5. Multi-turn degradation (bears on the 2-turn window, rewritten requests and "never a second round")

### Takeaway
Underspecified multi-turn conversations cause large reliability drops in every model. Consolidating context into one rewritten complete request is the documented fix, and that is what Wi's router does.

### Cited Findings
- "Lost in Conversation" (Microsoft/Salesforce, ICLR 2026): across top open and closed LLMs and 6 generation tasks, performance drops an average of 39% when the same instruction is revealed in shards over turns. Models assume early, attempt final answers prematurely and over-rely on them. Any underspecified conversation of 2 or more turns triggers the effect. The authors admit the sharding is somewhat adversarial (snippet) — [arXiv 2505.06120](https://arxiv.org/pdf/2505.06120)
- Adaptive input rewriting substantially recovers multi-turn performance (snippet) — [arXiv 2602.07338](https://arxiv.org/pdf/2602.07338)
- Training on the model's own single-turn behaviour raised Llama-3.1-8B sharded accuracy from 44.7% to about 70% (limited eval suite; snippet) — [arXiv 2605.24432](https://arxiv.org/pdf/2605.24432)

### Inferences
- This strongly supports Wi's "rewritten complete request" output. Downstream tools should receive only the consolidated request, never the raw multi-turn history, which is the recap or "concat" fix the paper recommends.

### Gaps
- Not verified whether a 2-turn window loses needed context in practice. Wi's waiting-items list partly substitutes for it.

## 6. Calibration and uncertainty for routing: can self-reported confidence gate actions?

### Takeaway
Verbalized confidence is systematically overconfident, especially in instruction-tuned and RLHF models, and is weak at predicting failures. Wi's "confirm when the model reports it is unsure" will catch only some errors. Code-side structural checks and consistency across samples are more reliable gates.

### Cited Findings
- Xiong et al. 2023: vanilla verbalized confidence is markedly overconfident and weak at predicting failures. Calibration improves with scale. Combining sampling consistency with verbalized confidence works better — [arXiv 2306.13063](https://arxiv.org/pdf/2306.13063)
- Verbalized confidence is systematically overestimated, especially in instruction-tuned models (snippet) — [arXiv 2510.20460](https://arxiv.org/pdf/2510.20460v1)
- RLHF can amplify verbal overconfidence, and models may fail to turn verbal confidence into risk-sensitive answer-or-abstain decisions. Risk-controlled abstention maps confidence to coverage and error (snippet) — [I-CALM, arXiv 2604.03904](https://arxiv.org/pdf/2604.03904)
- Reasoning models reduce high-confidence overconfidence, judged by selective classification on MMLU-Pro (snippet) — [arXiv 2505.23854](https://arxiv.org/pdf/2505.23854v1)
- Verbalized and token-level confidence are not interchangeable (2026 position paper; snippet) — [arXiv 2609.26489](https://arxiv.org/pdf/2609.26489)
- CLAMBER: chain-of-thought and few-shot prompting can increase overconfidence about ambiguity — [arXiv 2405.12063](https://arxiv.org/abs/2405.12063)
- Surveys — [arXiv 2311.08298](https://arxiv.org/html/2311.08298v2), [arXiv 2504.18346](https://arxiv.org/html/2504.18346v1)

### Inferences
- Replace or supplement the "unsure" flag with signals that are not self-reported:
  - (a) Code-detected conditions that force confirmation: time in the past, far future, ambiguous AM/PM, day-of-week vs date conflict, the router picking an item the message never names.
  - (b) For high-cost decisions only, two samples or a second cheap call, confirming when they disagree.
  - (c) Ask for categorical fields ("explicit_in_text: true/false", "assumption_made: ...") instead of a confidence score. These are easier for models to report honestly.
- Calibrate thresholds on Wi's own labelled eval data (risk-controlled abstention), not on intuition.

### Gaps
- I found no study of verbalized-confidence calibration specifically for routing or classification inside dialogue systems.

## 7. Temporal expression normalisation with LLMs

### Takeaway
LLMs are unreliable at date arithmetic and anchoring ("next Friday", durations, leap years, time zones). They hallucinate timestamps instead of deriving them from "now". Wi's split, where the LLM reads typed fields and code places them on the calendar, is the approach the evidence favours.

### Cited Findings
- ToolSandbox: time-related arguments are the hardest canonicalization case. GPT-4 shifted a timestamp by an arbitrary amount when resolving "next Friday 5PM" and hallucinated a current timestamp instead of calling the time tool. Canonicalization scores range from 51.6 to 76.6 — [ToolSandbox](https://arxiv.org/html/2408.04682v1)
- Test of Time (Google): duration questions are hardest. The most common wrong answer is off by exactly one day, with frequent errors counting months and leap-year days — [arXiv 2406.09170](https://arxiv.org/pdf/2406.09170)
- Bethard et al. 2025 (semantic parsing to code for time normalization): LLMs such as Claude 3.7 average about 0.62 accuracy/F1. Boundary mismatch is a top error. ISO-TimeML struggles with compositional and event-relative expressions (snippet) — [arXiv 2507.06450](https://arxiv.org/pdf/2507.06450)
- In-context learning with retrieved similar examples is competitive with dedicated normalizers without training (snippet) — [arXiv 2404.07775](https://arxiv.org/html/2404.07775v1)
- MultiTempBench evaluates 20 LLMs on date arithmetic and time zone conversion across languages, and links arithmetic failures partly to how tokenizers split dates (snippet) — [arXiv 2603.19017](https://arxiv.org/pdf/2603.19017)
- TRAM: models struggle with implicit temporal cues across categories — [arXiv 2310.00835](https://arxiv.org/html/2310.00835v3)

### Inferences
- Keep the LLM output relative and typed (anchor = today/weekday/date, offset, time-of-day, am/pm explicit?) and let code compute. Bethard et al.'s "parse to executable form" approach matches this.
- Add few-shot examples retrieved by similarity to the phrase, which the ICL result supports, and include Hinglish phrases ("kal", "parso", "agle hafte").
- Off-by-one-day is the dominant error, so confirm whenever the weekday and the date both appear and disagree, and for "next <weekday>" when today is near that weekday. Code can detect both cases.

### Gaps
- I found no specific error rate for "next Friday"-style phrases, and no LLM study of time zone errors in assistants. MultiTempBench may have time zone numbers but was not read.

## 8. Proactive assistants: interrupting, follow-ups, reminders

### Takeaway
Proactivity benchmarks are new and models do poorly at predicting when help is wanted. False alarms are the main concern. Evidence is thin but supports conservative, high-precision proactive triggers.

### Cited Findings
- Proactive Agent / ProactiveBench (Lu et al. 2024): 6,790 events across coding, writing and daily life. A reward model trained from human labels is used as the evaluator. Even recent open-source models "struggle to effectively predict proactive tasks" — [arXiv 2410.12361](https://arxiv.org/html/2410.12361v3)
- ProactBench (2026): 198 dialogues with 624 trigger points across 24 communication styles. It measures whether models notice and act on implied but unstated needs (snippet) — [arXiv 2605.09228](https://arxiv.org/html/2605.09228)
- ProAgentBench: proactive assistance evaluated on real user workflow logs (snippet) — [arXiv 2602.04482](https://arxiv.org/html/2602.04482v1)
- Note the name collision: several unrelated benchmarks are called "ProactiveBench", including a video-LLM one ([arXiv 2507.09313](https://arxiv.org/html/2507.09313v1)).
- RIFTS: assistants follow up 15.6x less than users do. Under-initiation is the default — [RIFTS](https://arxiv.org/html/2503.13975v2)

### Inferences
- Wi's "plan offer" and reminder questions are proactive acts. Track acceptance rate per trigger type and suppress trigger types with low acceptance, which is how ProactiveBench's reward model is framed: was the proposal accepted.

### Gaps
- I did not retrieve exact precision/recall/F1 numbers for Proactive Agent or ProactBench, and found no proactive-dialogue survey in the searches. I found no 2023-2026 interruptibility or notification-timing study (CHI/CSCW).

## 9. Hinglish / code-mixed task-oriented dialogue and intent detection

### Takeaway
There is no strong modern benchmark for Hinglish intent detection or DST with LLMs. Resources are older, translation-based or cover other tasks. Wi will need its own Hinglish eval set.

### Cited Findings
- 2018 intent detection on code-mixed utterances compares representations on Hinglish datasets (pre-LLM) — [arXiv 1812.02914](https://arxiv.org/pdf/1812.02914)
- Code-mixed TOD resources such as DSTC2 translated into 4 Indic code-mixed pairs (Banerjee et al. 2018) depend on translation and are narrow (snippet) — [IndicTalk, arXiv 2607.23242](https://arxiv.org/pdf/2607.23242)
- COMI-LINGUA (2025): 100,970 expert-annotated Hinglish instances for language ID, POS, NER and translation, but no intent task. The authors say standardized Hinglish LLM benchmarks remain limited (snippet) — [arXiv 2503.21670](https://arxiv.org/html/2503.21670v3)
- MultiTempBench links date-arithmetic failures partly to tokenization in non-English languages (snippet) — [arXiv 2603.19017](https://arxiv.org/pdf/2603.19017)

### Inferences
- Romanised Hindi time words and yes/no forms ("haan", "ha", "theek hai", "nahi", "rehne do") should be explicit few-shot examples in the router and time parser. These are exactly where a narrow model can misroute a "yes".

### Gaps
- I found no LLM accuracy numbers for Hinglish intent or yes/no detection.

## 10. Tool-using agent benchmarks with user simulators: what they show about state and confirmation failures

### Takeaway
Agents are inconsistent across repeated runs: pass^k falls sharply. They act on insufficient information, pick candidates prematurely and lose state across dependent calls. User simulators themselves are noisy, so Wi's evals need several runs per case and should read the transcripts.

### Cited Findings
- tau-bench (Sierra, 2024): gpt-4o succeeds on less than 50% of tasks (about 61% retail, about 35% airline) and pass^8 is below 25%, so it is unreliable across repeated runs — [arXiv 2406.12045](https://arxiv.org/pdf/2406.12045)
- tau2-bench: about a 20-point pass^1 drop moving from no-user mode to dual-control mode. A "no-user mode" separates reasoning failures from communication failures (snippet) — [arXiv 2506.07982](https://arxiv.org/pdf/2506.07982)
- User simulators are unreliable. Agent success varies by up to 9 points depending on the user LLM. In tau-bench-Airline, 11 of 50 (22%) simulated users deviated from their instructions. A tau2 failure taxonomy lists 16 failure modes across agent, simulator and environment (snippet) — [arXiv 2601.17087](https://arxiv.org/pdf/2601.17087v2.pdf); [arXiv 2603.15483](https://arxiv.org/pdf/2603.15483)
- ToolSandbox: Multiple-User-Turn scores fall faster than single-turn as models get smaller (Gemini-1.5-Pro 37.3). Failure modes include state dependency, canonicalization and insufficient information — [ToolSandbox](https://arxiv.org/html/2408.04682v1)
- AgentAbstain (2026) asks whether agents know when not to act (snippet only) — [arXiv 2607.10059](https://arxiv.org/pdf/2607.10059)

### Inferences
- Report pass^k (for example k=3) on Wi's router and slot-filling evals, not single-run accuracy, because consistency is where agents fail. (Per the user's rule, these are offline evals run by hand. No live-model eval runs in CI.)
- The capability-inverse "Insufficient Information" result means stronger models may need stronger code gates against acting on missing slots.

### Gaps
- I did not retrieve current tau2-bench leaderboard numbers for 2025-2026 frontier models.

