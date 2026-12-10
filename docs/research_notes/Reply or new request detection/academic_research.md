# Academic research: is a new message an answer to a pending question, or a new request?

Scope: what the literature says about routing a user's new chat message either to one of several pending assistant questions (clarifying questions, "what should the email say?", Yes/No confirmations, reminder questions, offers) or to a new request. Notes compiled 2026-12-10.

Verification legend: **[V]** = I read the number in the primary paper (full text or tables) during this session. **[S]** = taken from a search snippet or abstract and not checked against the full tables. **[K]** = from prior knowledge of a well-known paper, not re-fetched in this session. Check [S] and [K] items before quoting them externally.

## 1. Dialogue state tracking (DST) with LLMs: how systems decide which slot an utterance fills, and how often they wrongly fill slots

### Takeaway
LLM-based DST works well on easy cases, where the value is stated directly by the user, and fails most on the cases our router cares about: confirming a value the system proposed ("inform"/Yes confirmations), coreference to earlier values, and over-predicting slot values the user never gave. Even the best systems get the whole dialogue state right on only about 55-80% of turns (joint goal accuracy, JGA). That is far from "near-100%". Reliability therefore has to come from the system design (a small set of explicit pending items, constrained outputs, verification), not from the model alone.

### Cited Findings
- **ChatGPT zero-shot DST (Heck et al., ACL 2023, "ChatGPT for Zero-shot Dialogue State Tracking: A Solution or an Opportunity?")** [V]: overall zero-shot JGA on MultiWOZ 2.1 is **31.5%**, against roughly 60% for supervised SOTA. Averaged per-domain JGA is **56.44%**, beating prior zero-shot methods (D3ST 46.70, TransferQA 35.78) and roughly matching IC-DST (56.96). — [arXiv 2306.01386](https://arxiv.org/abs/2306.01386) / [ACL](https://aclanthology.org/2023.acl-short.81)
- Same paper, error analysis [V]. These are the error types closest to pending-question routing:
  - ChatGPT **failed to carry over ~28% of system-informed values**, i.e. a value the system offered and the user confirmed. This is the "Yes" to an offer or confirmation case.
  - Coreference was detected in ~65% of cases. Among detected corefs, **~23% were resolved incorrectly** and another 13% were wrong for other reasons.
  - **Over-prediction of "dontcare"**: ~35% of false negatives came from ChatGPT inferring indifference the user never stated, against 5% for the supervised baseline. The paper says the model "occasionally interprets slots that are not specifically filled by the user as dontcare". This is a slot filled with something the user did not actually say.
  - **Hallucinated slots**: only 90.4% of predictions were valid MultiWOZ slots. 8.6% were requestable slots, 0.3% were renamed slots and 0.6% were made-up slots.
  - Inconsistent normalisation of values. In 0.2% of dialogues the model ignored the "predict only the update" instruction and output the full state.
  — [arXiv 2306.01386](https://arxiv.org/abs/2306.01386)
- **LDST (Feng et al., EMNLP 2023 Findings, "Towards LLM-driven Dialogue State Tracking")** [S]: domain-slot instruction tuning of LLaMA-7B. Reported zero-shot JGA rises from 65.3% to 82.2%, and few-shot JGA reaches 46.8 / 56.5 / 62.5 on MultiWOZ 2.4 with 1% / 5% / 10% of the training data. RefPyDST is reported higher at 1% (49.4) and 5% (57.9). — [arXiv 2310.14970](https://arxiv.org/abs/2310.14970)
- A 2025 multi-user DST benchmark argues that single-user DST results do not carry over when several speakers' utterances are interleaved, which is related to several open threads at once [S]. — [arXiv 2506.10504](https://arxiv.org/pdf/2506.10504)
- Natural-language-summary DST with LLMs is proposed as more interpretable and robust than slot-value DST [S]. — [arXiv 2503.08857](https://arxiv.org/html/2503.08857v1)
- Foundational schema-guided work [K]:
  - Schema-Guided Dialogue (SGD; Rastogi et al., AAAI 2020) introduced slot descriptions as model input, which made zero-shot transfer to unseen services possible. — [arXiv 1909.05855](https://arxiv.org/abs/1909.05855)
  - D3ST (Zhao et al., 2022) puts the schema descriptions in the prompt. — [arXiv 2201.08904](https://arxiv.org/abs/2201.08904)
- MultiWOZ annotations are themselves noisy. MultiWOZ 2.4 corrected the dev and test labels, and JGA moved by many points as a result [S]. — [arXiv 2104.00773](https://arxiv.org/abs/2104.00773)

### Inferences
- The JGA gap between "user states a value" (strong) and "user confirms a value the system offered" (~28% carry-over failure) is the main warning for Yes/No and offer routing. A bare "yes" or "ok" carries no content. It can only be resolved by knowing which question was last or most salient, so the router should get structured pending-item records rather than raw history.
- Schema-guided DST is the closest analogue to a pending-items registry. Each pending item works like a slot with a natural-language description and a typed value (yes/no, free text, a date). Description-conditioned prompting is the standard zero-shot method.
- The "dontcare" over-prediction is a documented case of a model filling a slot with text the user never meant as an answer. Expect the same bias when free text is sent as an answer: the model will prefer attaching it to a pending item over declaring a new request.

### Gaps
- I found no DST paper that directly measures "a slot was wrongly filled with text that was actually a new request". DST benchmarks score per-turn state correctness, not misrouting of new intents.
- I did not verify LDST's exact table cells, and I did not get GPT-4-class JGA numbers from 2024-2026 papers in this session.

## 2. Answer detection ("does this utterance answer this question?") and reply-to / thread disentanglement

### Takeaway
Two research lines map onto our router:
- **Answer-relevance classification** of a (question, reply) pair. This works best when question and reply are encoded jointly (a cross-encoder or an LLM judging the pair). Even then, indirect answers to Yes/No questions are only about 80-88% accurate for fine-tuned models.
- **Reply-to prediction** in entangled chats, i.e. choosing which earlier message a new message responds to. The best feature/neural models get about 72-74% link F1. The "link to the immediately previous message" baseline gets only 35%, and LLMs have not clearly beaten specialised models.

Picking among several open threads is genuinely hard, so the candidate set must be kept small and explicit.

### Cited Findings
- **Kummerfeld et al., ACL 2019, "A Large-Scale Corpus for Conversation Disentanglement"** [V]: 77,563 IRC messages manually annotated with reply-to links.
  - Reply-to link results on the Ubuntu test set (P / R / F):
    - "Previous message" baseline: **35.7 / 34.4 / 35.0**
    - Linear ranker: 63.5 F
    - Feed-forward net (features plus GloVe): **73.7 / 71.0 / 72.3**
    - 10-model vote ensemble: **74.9 / 72.2 / 73.5**
  - Union of 10 models: recall 79.7, precision 64.3. Vote (keep only edges all models agree on) gives higher precision. This shows the precision/recall trade-off from ensembling.
  - Whole-conversation exact-match F1 is much lower: **36.2** for the FF model, 38.0 for the vote.
  - Inter-annotator agreement on links: **κ = 0.71-0.74** ("good" range). Conversation-level F1 between annotators is only 42.9-52.5.
  - Lowe et al.'s widely used heuristic got only **10.8%** of conversations exactly right.
  - Features used: time gap, whether the message addresses someone directly, word overlap, and context.
  — [ACL Anthology P19-1374](https://aclanthology.org/P19-1374/) / [arXiv 1810.11118](https://arxiv.org/abs/1810.11118)
- LLMs for disentanglement [S]:
  - Early LLM attempts "performed substantially worse than conventional non-LLM methods".
  - LREC 2026 compares GPT-4o and GPT-4o-mini with models trained from scratch, and finds fine-tuned GPT-4o-mini underperforms models that use structural information.
  - Prompt-optimisation work (APO-DD, 2026) tries to close the gap.
  — [LREC 2026](https://aclanthology.org/2026.lrec-1.229/); [APO-DD arXiv 2606.07894](https://arxiv.org/pdf/2606.07894); [Llama2 prompting arXiv 2403.05931](https://web3.arxiv.org/pdf/2403.05931)
- Pointer-network online disentanglement processes each message as it arrives and links it to an earlier one, matching our streaming setting [S]. — [arXiv 2010.11080](https://arxiv.org/pdf/2010.11080)
- **Circa (Louis, Roth, Radlinski, EMNLP 2020, "'I'd rather just go to bed': Understanding Indirect Answers")** [S]:
  - 34,268 (polar question, indirect answer) pairs.
  - Models reach **82-88% accuracy on 4 classes** and **74-85% on 6 classes**. Labels include yes, no, "yes, subject to conditions", "in the middle", and others.
  - The best results come from **jointly encoding the question and the answer**. An answer-only baseline already reaches about 82%.
  — [ACL Anthology](https://aclanthology.org/2020.emnlp-main.601) / [arXiv 2010.03450](https://arxiv.org/abs/2010.03450)
- Implicature resolution (Ruis et al., 2022/2023, "The Goldilocks of Pragmatic Understanding") [S]: pre-trained LLMs score close to random zero-shot (~60%) on binary implicature, against 86% for humans. Chain-of-thought helps, and GPT-4 reaches human level. — [arXiv 2210.14986](https://arxiv.org/abs/2210.14986)
- 2024 benchmarks of indirect answers to Yes/No questions (3 × 300 instances) find interpretation "challenging, even for large language models" [S]. — [arXiv 2404.16262](https://arxiv.org/abs/2404.16262)
- Answer sentence selection with cross-encoders [K]: TANDA (Garg et al., AAAI 2020) fine-tunes a transformer on a large QA corpus (ASNQ) and then on the target data. It reports MAP of about 0.92 on WikiQA and 0.94 on TREC-QA. This is the reference result showing a joint (question, candidate) cross-encoder works well for "does this text answer this question". — [arXiv 1911.04118](https://arxiv.org/abs/1911.04118)

### Inferences
- Reply-to work shows "attach to the most recent open item" is a weak baseline: 35% link F1 in multi-party IRC. In a one-to-one assistant chat recency is much stronger, but with several open items the same failure mode exists.
- The strongest disentanglement signals are cheap metadata: explicit addressing and time gaps. WhatsApp quoted replies (context.message_id) are the equivalent of explicit addressing and should be treated as near-deterministic routing.
- Ensembling raises precision when only agreed links are kept, and unresolved cases are left alone. The same pattern suits our router: act automatically only on high-confidence agreement, otherwise ask.
- Joint question-and-answer encoding beats answer-only encoding, so the router should score each (pending question, message) pair, or give an LLM all pending questions verbatim. It should not classify the message alone.

### Gaps
- I found no paper that reports accuracy for "which of N pending assistant questions does this user message answer" in a two-party assistant chat. The closest proxies are disentanglement and DST.
- I did not get exact GPT-4-class reply-to F1 numbers on the Ubuntu IRC benchmark.

## 3. Intent switching, topic shift and digression; out-of-scope (OOS) detection; multi-intent messages

### Takeaway
Detecting "this is something else" is the weak spot for both LLMs and classifiers. Zero-shot ChatGPT recalls only about 22-49% of out-of-domain inputs on standard benchmarks, misclassifying the rest as known intents. Recall falls further as the number of known options grows. Fine-tuned models or careful prompting reach about 80-90% OOD F1. Multi-intent utterances remain hard: overall accuracy is about 59% on MixATIS for strong non-LLM models. For a router, a "new request" outcome must always be a first-class option, and the list of options should be short.

### Cited Findings
- **"Beyond the Known: Investigating LLMs Performance on Out-of-Domain Intent Detection" (Wang et al., LREC-COLING 2024)** [V, from tables via fetch]. Setting: 50% of intents treated as in-domain (IND); values are ALL-ACC / OOD-recall / OOD-F1.

  | Model | Dataset | ALL-ACC | OOD-recall | OOD-F1 |
  |---|---|---|---|---|
  | ChatGPT (zero-shot) | Banking | 46.5 | **22.2** | 33.8 |
  | KNN-CL (fine-tuned) | Banking | 82.0 | 85.3 | 82.0 |
  | ChatGPT (zero-shot) | CLINC | 59.8 | 37.3 | 51.4 |
  | KNN-CL (fine-tuned) | CLINC | 90.3 | 91.6 | 92.0 |
  | GPT-4 (zero-shot, one setting) | | 68.5 | 49.5 | 63.3 |

  - With **5 IND intents and 5 demos each, ChatGPT ALL-ACC is 89.1**, above the fine-tuned UniNL at 88.4. With **40 intents, zero-shot drops to 55.8**. Fewer options make LLM OOD detection much better.
  - With all 150 CLINC intents, ChatGPT **invented new intent labels in ~8.5%** of test samples.
  - Longer instructions hurt: Llama2-70B fell from 53.1 to 42.5 when the prompt was lengthened.
  - The main failure mode is OOD samples labelled as a known intent, i.e. misrouted into an existing bucket.
  - Note: the paper's prose percentages do not match its tables. The table values are reported here.
  — [arXiv 2402.17256](https://arxiv.org/abs/2402.17256)
- "Intent Detection in the Age of LLMs" (2024) [S]:
  - LLM OOS detection depends strongly on label design and the number of labels.
  - Proposes a hybrid in which a cheap SetFit classifier handles confident cases and routes uncertain ones (Monte Carlo dropout uncertainty) to an LLM.
  — [arXiv 2410.01627](https://arxiv.org/abs/2410.01627)
- A 2026 decision-framework paper [S, single source, unverified]: on CLINC150 OOS, Claude reaches OOS recall 85.6 / F1 85.0, against RoBERTa 58.1 / 73.0 and TF-IDF 36.4 / 51.7. — [arXiv 2608.20371](https://arxiv.org/pdf/2608.20371)
- CLINC150 (Larson et al., EMNLP 2019) [K]: 150 intents, 22,500 in-scope and 1,200 out-of-scope queries. The original paper showed classifiers had much lower recall on OOS queries than accuracy on in-scope ones. — [arXiv 1909.02027](https://arxiv.org/abs/1909.02027)
- LLM intent recognition and OOS detection in multi-party conversations [S]. — [arXiv 2507.22289](https://arxiv.org/pdf/2507.22289)
- Multi-intent utterances [S]:
  - MISCA (RoBERTa-base) overall accuracy is **59.1% on MixATIS** and **86.2% on MixSNIPS**.
  - ECLM (LLM-based, 2024) reports +3.7 / +3.1 points over Uni-MIS on LM-MixATIS / LM-MixSNIPS, and +8.5 / +21.2 over plain LLM fine-tuning.
  - MIDLM (COLING 2025) adds an explicit "how many intents" detection step.
  — [MISCA arXiv 2312.05741](https://arxiv.org/abs/2312.05741); [ECLM arXiv 2403.04481](https://arxiv.org/abs/2403.04481); [MIDLM COLING 2025](https://aclanthology.org/2025.coling-main.179.pdf)
- Topic shift and digression [S]:
  - TIAGE (2021) is a topic-shift detection benchmark with annotator agreement of only **0.479**. Humans themselves disagree on where a topic changes.
  - Chinese topic-shift corpus (2023): 1,308 dialogues. The "response-unknown" variant (deciding before seeing the system reply) is harder.
  - TACT (EMNLP 2025) studies users switching between task mode and chit-chat mid-session, with "Switch" and "Recovery" metrics.
  — [TIAGE arXiv 2109.04562](https://arxiv.org/abs/2109.04562); [arXiv 2305.01195](https://arxiv.org/abs/2305.01195); [TACT EMNLP 2025](https://aclanthology.org/anthology-files/pdf/emnlp/2025.emnlp-main.672.pdf)
- **"LLMs Get Lost in Multi-Turn Conversation" (Laban et al., 2025; ICLR 2026)** [V]:
  - Over 200k simulated conversations and 15 LLMs, performance drops an average of **39%** when the instruction is spread over several turns (about 90% → 65%).
  - Best-case ability falls only ~16%, but **unreliability rises ~112%**. The gap between the best and worst run averages about 50 points.
  - Causes: premature assumptions, over-reliance on earlier wrong attempts, and **over-weighting the first and last turns while losing middle turns**.
  - Mitigations:
    - "Recap" (restating everything at the end): GPT-4o 59.1 → 76.6, against 93.0 single-turn.
    - "Snowball" (restating every turn): recovers only 15-20% of the gap.
    - Temperature 0 does not fix unreliability, which stays at about 30%.
  — [arXiv 2505.06120](https://arxiv.org/abs/2505.06120)

### Inferences
- Treat "new request" as the default class, not a fallback. LLMs are biased toward assigning input to an offered label, as the OOD table above shows.
- Keep the candidate list small and each pending item's description short. Accuracy collapses as the number of options and the prompt length grow.
- Multi-intent messages ("yes, and also remind me to call mum") are common enough to need explicit support. The router output should allow both "answers item X" and "contains a new request" at once, as in MIDLM's split into counting intents and then selecting them.
- Laban et al.'s "lost in middle turns" finding argues for giving the router a compact, explicit list of open items (a recap) rather than relying on the model to find older pending questions in raw history.

### Gaps
- I found no benchmark of "answer to a pending question vs new request" in task-oriented dialogue. TACT and topic-shift work are the nearest.
- The ECLM and MIDLM absolute accuracies were not checked against their tables.

## 4. Asking clarifying questions when unsure: when it helps and when it annoys

### Takeaway
Clarifying helps when the question is high quality and targeted, and is spent only on genuinely uncertain cases. Low-quality or unnecessary clarifying questions measurably disturb users. LLMs are poor at judging on their own when something is ambiguous, and prompting tricks make them overconfident. Targeted clarification on a small budget, for example 10% of cases, roughly doubles the benefit compared with asking at random.

### Cited Findings
- **CLAMBER (Zhang et al., ACL 2024)** [S]:
  - About 12K examples built on an ambiguity taxonomy.
  - Off-the-shelf LLMs show "limited practical utility" in identifying and clarifying ambiguous queries.
  - CoT and few-shot prompting give only marginal gains and **can make LLMs overconfident**.
  — [ACL 2024](https://aclanthology.org/2024.acl-long.578) / [arXiv 2405.12063](https://arxiv.org/abs/2405.12063)
- **"Clarify When Necessary" (Zhang & Choi, NAACL 2025 Findings; arXiv 2023)** [S]:
  - Splits the problem into when to clarify, what to ask, and how to use the answer.
  - With clarification allowed on only **10% of examples**, their selection method **doubles the performance gain** compared with clarifying random examples.
  - The "Intent-Sim" uncertainty method was best in 4 of 6 LLM-plus-task settings.
  — [arXiv 2311.09469](https://arxiv.org/abs/2311.09469) / [ACL Anthology](https://aclanthology.org/2025.findings-naacl.306)
- **Zou et al., "Asking Clarifying Questions: to Benefit or to Disturb Users in Web Search?"** [V, abstract]:
  - User study with **89 participants**.
  - A low-quality clarifying question reduces how much users engage with the results that follow. A later high-quality one can recover performance and satisfaction.
  - Showing only high-quality clarifying questions gives better gains with less effort.
  - The authors conclude that "always showing all CQs may be risky and low-quality CQs do disturb users".
  — [PDF](https://irlab.science.uva.nl/wp-content/papercite-data/pdf/zou2022asking.pdf)
- Zou & Aliannejadi, "Users Meet Clarifying Questions" (ACM TOIS 2023) [S]: high-quality clarifying questions improve user performance and satisfaction. — [UvA](https://www.dare.uva.nl/id/8611cace-338a-4f1c-86a6-17b906565b58)
- Rahmani et al., "Clarifying the Path to User Satisfaction" (2024) [S]: usefulness depends on how ambiguous the query really is and how natural the question sounds. Poorly formed clarifying questions cause frustration. — [arXiv 2402.01934](https://arxiv.org/abs/2402.01934)
- **ClariQ / ConvAI3 (Aliannejadi et al., 2020)** [S]:
  - Each request is labelled with a clarification-need score from 1 to 4.
  - The task is to predict the need and then rank or choose a clarifying question.
  - Weighted P/R/F1 is the recommended metric. I did not retrieve the leaderboard F1 values.
  — [arXiv 2009.11352](https://arxiv.org/abs/2009.11352); [GitHub](https://github.com/aliannejadi/ClariQ); follow-up zero-shot clarification-need prediction: [arXiv 2503.00179](https://arxiv.org/abs/2503.00179)
- Foundational [K]: Aliannejadi et al. (SIGIR 2019), "Asking Clarifying Questions in Open-Domain Information-Seeking Conversations" (Qulac dataset). Even a single good clarifying question substantially improved retrieval. — [arXiv 1907.06554](https://arxiv.org/abs/1907.06554)

### Inferences
- A router should ask "is this about X or something new?" only in the uncertain band, with a target ask rate around 10% or less of messages. The question should be concrete, ideally with tappable options naming the pending items. Asking generically on every ambiguous message is likely to annoy users.
- Do not trust the LLM's own feeling of ambiguity (CLAMBER: overconfidence). Prefer measurable uncertainty signals instead: disagreement between two calls or models, low margin between the top candidates, or more than one pending item of the same type.

### Gaps
- I found no study measuring user annoyance with "did you mean X?" clarifications in messaging assistants such as WhatsApp. The evidence comes from web search and QA.
- I did not retrieve the ConvAI3 F1 numbers.

## 5. Work specifically on "pending question resolution" or "slot filling vs intent change" with LLMs (2023-2026)

### Takeaway
I found no paper that directly benchmarks "is this message an answer to one of N pending assistant questions, or a new request". The problem is covered only piecewise:
- DST covers confirmations and coreference (section 1).
- Disentanglement covers reply-to among several threads (section 2).
- OOS and multi-intent detection cover the "new request" and mixed messages (section 3).
- Clarification research covers when to ask (section 4).

### Cited Findings
- Retrieval-diversity work (2025) on multi-turn intent understanding uses LDST as a baseline. It suggests that choosing which earlier turns to show the model matters more than adding more context [S]. — [arXiv 2510.17940](https://arxiv.org/abs/2510.17940)
- Heck et al. report that ChatGPT underperforms on "inform" (system-proposed and user-confirmed) and "refer" (coreference) cases while beating supervised models on directly stated values [V]. This is the closest measured evidence on resolving short answers to system questions. — [arXiv 2306.01386](https://arxiv.org/abs/2306.01386)
- Laban et al. show models lose track of information from middle turns [V]. This bears directly on older pending items being forgotten. — [arXiv 2505.06120](https://arxiv.org/abs/2505.06120)

### Inferences
These are design implications synthesised from the cited findings, not from any one paper:
1. **Deterministic signals first.** Handle WhatsApp quoted replies, button or list IDs, and a single pending item with a type-matched short reply in code before any LLM call. Disentanglement shows explicit addressing is the strongest signal.
2. **Score jointly over a short, explicit candidate list.** Give the LLM a recap of each open item (id, question text, expected answer type, age) plus a mandatory "new_request" option. Allow several labels for mixed messages.
3. **Constrained output and abstention.** Use structured output with an enum of pending-item ids plus "new" and "unsure". Two independent calls (or two models) must agree before auto-routing, in the spirit of Kummerfeld's vote ensemble. Disagreement or low margin leads to one targeted clarifying question with buttons.
4. **Bias toward "new request" for free text.** Typed answers (Yes/No, a date) are easy. Free text attached to an "email body" item is where the dontcare-style over-filling risk lives.
5. **Expected ceiling.** No published single-model method comes close to 100% on any adjacent task. Reply-to F1 is about 73, zero-shot OOD recall about 22-50, and fine-tuned Circa about 82-88. Near-100% effective reliability will only come from code paths for the easy majority, abstention on hard cases, and cheap user confirmation.

### Gaps
- No direct benchmark or dataset exists for this exact task. An in-house labelled set, such as replayed WhatsApp transcripts with several open items, would be needed to measure our own error rates.
- I could not verify GPT-4o or Claude-class numbers on DST or disentanglement in 2025-2026 beyond the single-source CLINC figure in section 3.
