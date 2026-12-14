# Reliability techniques for an LLM reply-or-new-request router (precision-first, ask when unsure)

Scope: a router that labels each incoming chat message as an answer to pending item A / B / C..., a new request, or unsure. The aim is near-100% precision on the automatic decisions, with uncertain cases sent to the user as a two-button question. Research date: 2026-12-10.

## 1. Selective prediction and abstention: setting a threshold that hits a target error rate (for example 1%)

### Takeaway
Turn any confidence score into a guaranteed error rate by calibrating a threshold on held-out labelled data. COIN does this by computing an upper confidence bound (Clopper-Pearson) on the error among accepted cases and choosing the loosest threshold whose bound stays at or under the target. Heuristic confidence scores on their own come with no guarantee.

### Cited Findings
- COIN (2025, AAAI): it estimates the empirical error rate among accepted answers on a calibration set, then applies a confidence-interval method such as Clopper-Pearson to get a high-probability upper bound on the true error rate (FDR). It picks the largest threshold whose bound stays within the target, which keeps as many answers as possible. The authors report that it holds the risk bound and keeps strong "power" (answers retained) even with limited calibration data. The abstract gives no numbers for calibration size. — [COIN: Uncertainty-Guarding Selective QA, arXiv 2506.20178, 2025](https://arxiv.org/abs/2506.20178); [AAAI version](https://ojs.aaai.org/index.php/AAAI/article/download/40667/44628)
- COIN's motivation: heuristic uncertainty methods "lack formal guarantees for key metrics such as the false discovery rate (FDR) in selective prediction". — [arXiv 2506.20178](https://web3.arxiv.org/pdf/2506.20178)
- A simpler empirical version: set an acceptance threshold τ on a held-out set by taking the largest τ* for which the observed error (hallucination) rate among answered examples is at most α. Evaluate with AURC (area under the risk-coverage curve). — [arXiv 2603.21172, 2026](https://arxiv.org/pdf/2603.21172v1)
- Risk-coverage framing: compare methods at matched coverage. A better method has lower risk r(c) at every coverage level c. — [Strong yet Controllable LLM Abstention without Learning to Abstain, arXiv 2610.16318, 2026](https://arxiv.org/pdf/2610.16318)
- SAFER (2025): it uses split conformal calibration for abstention. It abstains when the risk target cannot be met even with M samples, so it never returns invalid sets at unreachable risk levels. Its guarantee assumes the calibration and test data are exchangeable. — [SAFER: Risk-Constrained Sample-then-Filter in LLMs, arXiv 2510.10193, 2025](https://arxiv.org/html/2510.10193v2)
- Cascades that can abstain early: across benchmarks, trading a 4.1% average increase in abstention rate gave a 13.0% cost reduction and a 5.0% error-rate reduction. — [Cost-Saving LLM Cascades with Early Abstention, arXiv 2502.09054, 2025](https://arxiv.org/html/2502.09054v2)
- UCCI (2026) proves that threshold policies on *calibrated* error probabilities are cost-optimal under three stated assumptions. It frames cascade design as minimising expected cost subject to an accuracy constraint. — [arXiv 2605.18796, 2026](https://arxiv.org/html/2605.18796v1)

### Inferences
- Recipe: (1) collect a labelled calibration set of real router decisions; (2) compute a confidence score for each item; (3) sweep thresholds, and for each one compute the error among accepted items plus a Clopper-Pearson upper bound; (4) deploy the most permissive threshold whose upper bound is ≤ 1%. Everything below the threshold goes to the two-button question.
- Rough sample-size arithmetic (standard binomial statistics, not taken from the sources): to certify ≤1% error at 95% confidence with zero observed errors, you need about 300 *accepted* calibration items (the "rule of three": 3/n ≤ 0.01). With a few errors present you need several hundred to a thousand or more. For a 0.5% target, double those numbers. So "near-100% precision" is only provable with a calibration set in the high hundreds to low thousands of labelled messages.
- The guarantee holds only if production messages look like the calibration set (exchangeability). Re-calibrate after prompt, model or product changes.

### Gaps
- I did not retrieve COIN's own tables (coverage at α = 1–5%, calibration sizes used).
- I found no published risk-coverage curve for a reply-attribution or pending-question router specifically.

## 2. Conformal prediction for LLM classification: guaranteed coverage, and what it needs

### Takeaway
Conformal prediction gives a distribution-free *coverage* guarantee: the true label is in the returned set with probability ≥ 1−α, assuming exchangeable data. A singleton set means "act automatically". A set of 2 or more naturally becomes the clarification question, and that question is guaranteed to contain the right option. Logits are not needed: sampling frequency works as the score.

### Cited Findings
- CICC (NAACL Findings 2024) turns any intent classifier's heuristic scores into a clarification question that is guaranteed to contain the true intent at a chosen confidence level. It asks only when the prediction set has more than one element, can reject inputs that are too ambiguous, and needs no retraining of the classifier. — [Conformal Intent Classification and Clarification, arXiv 2403.18973, 2024](https://arxiv.org/html/2403.18973v1); [ACL Anthology](https://aclanthology.org/2024.findings-naacl.156)
- CICC numbers (fine-tuned bert-base; split 60/20/20 train/calibration/test). Each entry gives target 1−α, then achieved coverage, then *singleton rate* (the share handled automatically), then mean clarification-question size:
  - ATIS: .99, .99, .98, 2.54
  - CLINC150: .99, .99, .97, 2.66
  - ACID: .98, .98, .87, 3.01
  - Banking77 (BERT): .97, .98, .73, 2.84
  - HWU64: .95, .95, .82, 2.81
  - Banking77 on DialogflowCX: .90, .91, .66, 2.63
  - IND (Dutch): .90, .91, .25, 3.46
  - MTOD: .99, .99, 1.00
  - Only CICC and a fixed top-5 baseline met the coverage target everywhere, and the top-5 baseline always asked 5-option questions.
  - A plain threshold baseline produced singletons almost always but missed coverage (IND .70 vs a .90 target).
  - At 1−α = .99 on HWU64, CICC's ambiguous-rejection rate rose to .28.
  - At 1−α = .90 coverage dipped below target on ATIS (.88).
  — [arXiv 2403.18973](https://arxiv.org/html/2403.18973v1)
- CICC out-of-scope extension: with OOS tuning on CLINC150-OOS it reached F1 .91 / AUROC .97, versus vanilla F1 .07 / AUROC .88. — [arXiv 2403.18973](https://arxiv.org/html/2403.18973v1)
- "API Is Enough" (LofreeCP, 2024) does conformal prediction without logits. It samples each prompt m times (20 in its ablations) and uses the score −frequency + λ₁·normalised entropy − λ₂·semantic similarity.
  - Calibration sets: 5,000 (TriviaQA) and 2,500 (WebQuestions) pairs.
  - Coverage matched target error rates of 0.20–0.50.
  - Average set size was mostly smaller than logit-based CP. On TriviaQA at α = 0.25 it was 1.43 vs CLM's 1.55 (about 7.7% smaller).
  - Frequency alone gave a set size of about 6.5 vs 4.27 for the full score (more than 23% smaller).
  — [API Is Enough: CP for LLMs Without Logit-Access, arXiv 2403.01216, 2024](https://arxiv.org/html/2403.01216v2)
- In black-box multiple-choice QA, sampling frequency is a viable substitute for logit probabilities, and miscoverage stays controlled at user-specified risk levels. — [Conformal Sets in MCQA under Black-Box Settings, arXiv 2508.05544, 2025](https://arxiv.org/html/2508.05544v1)
- ConU (2024) gives black-box conformal coverage guarantees for open-ended generation, using the most frequent generation as the reference. — [ConU, arXiv 2407.00499, 2024](https://arxiv.org/html/2407.00499v2)
- An industry view (AWS) describes CP as giving distribution-free coverage for any black-box model. The guarantee still depends on exchangeable calibration and test data and says nothing about set size. — [AWS: Monitoring LLM uncertainty in financial services](https://aws.amazon.com/blogs/industries/monitoring-llm-uncertainty-in-financial-services-on-aws/)

### Inferences
- Conformal coverage ≠ precision on auto-decisions. Coverage is "the true label is in the set". What the router needs is "when the set is a singleton, it is correct". Two ways to get that: run selective-risk control (COIN-style, section 1) on singletons only, or use a strict α (for example 0.01), so singletons are wrong at most about α of the time overall. The share of messages handled automatically then falls, as in the CICC tables.
- The router's label space is small and varies per message (the pending items plus "new"). A prediction set of size 2 maps directly onto the two-button question. Sets of size 3 or more, or "too ambiguous", should fall back to a list or an open question.
- Calibration data: the papers used thousands of calibration items (20% splits; 2.5k–5k in LofreeCP). Coverage error from finite samples shrinks roughly as 1/n, so a few hundred items gives a valid but conservative guarantee.

### Gaps
- I did not fetch "Conformal Language Modeling" (Quach et al. 2023) or LM-Polygraph numbers in this session.
- No source tested conformal prediction on a variable, per-conversation label set like "pending items A/B/C".

## 3. Confidence signals: logprobs vs verbalized vs self-consistency, and OpenAI logprob availability

### Takeaway
No single signal wins everywhere. Verbalized confidence is coarse and clustered at 80–100%, but on RLHF models it is often better calibrated than raw token probabilities. Self-consistency (agreement across samples) is a positive but weak predictor and fails on overconfident frontier models. Combining signals gives the best calibration in several studies. On OpenAI, logprobs work on non-reasoning models (the 4o/4.1 family) but are rejected or empty on GPT-5-family reasoning models and with Structured Outputs in the Responses API.

### Cited Findings
- Tian et al., EMNLP 2023: for RLHF models (ChatGPT, GPT-4, Claude, Llama-2-70B-Chat) on TriviaQA, SciQ and TruthfulQA, verbalized confidence is usually better calibrated than the model's conditional probabilities. It often cuts expected calibration error (ECE) by a relative ~50%. RLHF can worsen the calibration of raw logprobs, and having the model list several candidate answers before stating confidence helps further. — [Just Ask for Calibration, arXiv 2305.14975, 2023](https://arxiv.org/abs/2305.14975); [ACL Anthology](https://aclanthology.org/2023.emnlp-main.330)
- Xiong et al., ICLR 2024:
  - Verbalized confidence is overconfident, with values mostly in the 80–100% range and usually multiples of 5.
  - Consistency-based methods beat verbalized confidence in most cases, and hybrids (consistency plus verbalized) did best.
  - The white-box vs black-box gap is narrow (AUROC 0.522 vs 0.605 in one comparison).
  — [Can LLMs Express Their Uncertainty?, arXiv 2306.13063, 2023/2024](https://arxiv.org/abs/2306.13063)
- Ding (2026) studied about 265k samples (53 runners × K=50; GPQA Diamond, AIME).
  - Agreement is a positive but weak correctness predictor (ρ = 0.20–0.59).
  - For the most consistent frontier model, agreement was ≥0.8 on 77% of GPQA items, and 48% of those high-agreement items were *wrong*.
  - The same overconfidence appeared in three Claude tiers. "Agreement is not accuracy."
  — [When LLMs Agree, Are They Right?, arXiv 2607.08065, 2026](https://arxiv.org/abs/2607.08065)
- Self-consistency vs verbalized on GPQA with gpt-4.1-mini: self-consistency has the highest rank correlation with correctness (ρ = 0.31 vs 0.21 for verbalized). Verbalized gave the best risk-coverage, and a rank-average combination was best calibrated. The authors caution that no single signal is a reliable standalone abstention score. — reported in search summaries of [arXiv 2607.08065](https://arxiv.org/pdf/2607.08065) and [arXiv 2605.27752](https://arxiv.org/html/2605.27752). I could not confirm which of the two papers holds this exact figure.
- Verbalized confidence is sparse: Qwen3-32B verbalizes only 8 unique confidence values. "Verbalization logprobs" (the expected value over the digit-token probabilities) matches verbalization sampling (0.736 vs 0.734) at 1.7× cost vs 6.8×. — [Evaluation Pitfalls and Sparsity Limitations in LLM-based Confidence Estimates for Classification, arXiv 2608.04899 / ACL Findings 2026](https://arxiv.org/pdf/2608.04899)
- Content moderation benchmark: verbalized confidence was better calibrated than logprob confidence for every model tested. Pooled logprob ECE ranged from 0.127 (OLMo-2-7B) to 0.368 (Llama-3.1-8B). — [Safety-Flag benchmark, arXiv 2609.19072, 2026](https://arxiv.org/pdf/2609.19072)
- In implicit hate-speech classification, logit-based methods calibrated best only where task accuracy was poor, consistency stayed overconfident, and ECE can reward confidence concentrated near overall accuracy. — [Don't Go To Extremes, arXiv 2402.11406, 2024](https://arxiv.org/pdf/2402.11406)
- A combined certainty-plus-consistency score got the lowest ECE in nearly all settings for fact-checking. — [arXiv 2601.02574, 2026](https://arxiv.org/pdf/2601.02574)
- The embeddings approach beat the best LLM prompts on accuracy, *calibration*, latency and cost for 95-category classification. — [arXiv 2603.11780](https://arxiv.org/pdf/2603.11780) (per search summary)
- OpenAI logprobs cookbook: logprobs give a probability for each class prediction, which enables confidence thresholds. The example uses gpt-4o-mini with `logprobs=True, top_logprobs=2`. Chat Completions allows up to 20 top_logprobs. The Responses API uses `include: ["message.output_text.logprobs"]`. — [OpenAI Cookbook: Using logprobs, 2023](https://cookbook.openai.com/examples/using_logprobs); [developers.openai.com mirror](https://developers.openai.com/cookbook/examples/using_logprobs)
- GPT-5 family (developer reports, not official docs):
  - Logprobs are unavailable on gpt-5-mini, and GPT-5.2 returns 400 `unsupported_parameter` for logprobs with reasoning models.
  - gpt-5.1/5.2 with reasoning effort "none" may return 200 but with empty logprobs.
  - gpt-5-chat also returns no logprobs.
  - With Structured Outputs (json_schema) in the Responses API, logprobs come back empty on GPT-5.1/5.2.
  — [OpenAI forum: Logprobs deprecated for gpt-5?](https://community.openai.com/t/logprobs-deprecated-for-gpt-5-models/1355427); [GPT-5.2 logprobs removed?](https://community.openai.com/t/gpt-5-2-logprobs-support-removed/1378114); [Empty logprobs with Structured Outputs](https://community.openai.com/t/gpt-5-1-5-2-message-output-text-logprobs-is-empty-when-structured-outputs-json-schema-is-enabled-in-responses-api/1371927); [Vercel AI SDK issue](https://github.com/vercel/ai/issues/10932); [Azure reasoning models doc](https://learn.microsoft.com/en-my/Azure/foundry/openai/how-to/reasoning)

### Inferences
- For a cheap router on OpenAI: if you want logprobs, use a non-reasoning model (for example gpt-4.1-mini or 4o-mini). Have it emit a single label token (A/B/C/N) without json_schema, or read the label token's logprob, and threshold on p(top) and the margin p(top) − p(second). On GPT-5-family models, use K-sample agreement plus verbalized confidence, combined, since combinations calibrate best in several studies.
- Whichever signal is used, its raw value is not trustworthy. Only the threshold fitted on labelled calibration data (sections 1–2) makes it reliable. Overconfident agreement (48% wrong at ≥0.8 agreement on hard questions) shows that self-consistency alone cannot be the gate.
- Reply-attribution is likely much easier than GPQA, so agreement will probably be more informative there. This needs measuring on own data.

### Gaps
- I did not verify in this session whether the Anthropic Messages API exposes token logprobs (it is generally understood not to; confirm in current docs).
- I found no study measuring these signals specifically on short-message intent/reply classification with 2–5 dynamic options.

## 4. One multi-class prompt vs several per-candidate binary questions

### Takeaway
Evidence is thin and mixed. The one direct test (preliminary) found no accuracy gain from one-vs-rest prompting, plus higher cost, because the model benefits from seeing all options to tell them apart. Binary decomposition helps mainly when you read probabilities from each binary call rather than yes/no outcomes.

### Cited Findings
- Codebook LLMs (2024): in preliminary experiments, one-vs-rest prompting gave no accuracy improvement over a single multi-class prompt. The authors suspect the full label set is needed to distinguish classes (a drone strike mislabelled as an assassination when seen alone). One-vs-rest also significantly increased compute time. — [Codebook LLMs, arXiv 2407.10747, 2024](https://arxiv.org/pdf/2407.10747)
- A multi-label study found that a binary breakdown *with probabilities* rather than discrete outcomes is the better approach. — [LLMs Do Multi-Label Classification Differently, arXiv 2505.17510, 2025](https://arxiv.org/pdf/2505.17510)
- A vendor guide claims hierarchical binary classifiers give "high accuracy" through focused decisions, but notes prompt-maintenance cost. There is no controlled experiment. — [Perficient blog, 2024](https://blogs.perficient.com/2024/11/20/multiclass-text-classification-using-llm-mtc-llm-a-comprehensive-guide)
- Tournament / pairwise comparisons can be used to compute AUROC for zero-shot LLM classification. — [Using tournaments to calculate AUROC for zero-shot classification with LLMs, arXiv 2502.15018, 2025](https://arxiv.org/html/2502.15018v1)

### Inferences
- The two can be combined for reliability. Run one multi-class call (sees all candidates, handles "which of these") and per-candidate binary checks ("does this message answer THIS question? quote the words"). Auto-route only when the multi-class winner is also the only candidate the binary checks accept. Disagreement becomes the two-button question. This is an agreement-gating cascade (section 6). It costs roughly N+1 calls, but the calls are tiny and parallel.
- Per-candidate binary calls give independent scores per pending item, which suits conformal prediction (a set of all candidates scoring above the threshold).

### Gaps
- I found no rigorous benchmark of one-vs-rest vs multi-class LLM prompting for dialogue reply attribution. This has to be measured on in-house eval cases.

## 5. Small fine-tuned classifiers (ModernBERT, DeBERTa-v3, cross-encoders, NLI, SetFit) vs LLM prompting

### Takeaway
With a few hundred labelled examples, fine-tuned encoders (DeBERTa-v3, RoBERTa-large, ModernBERT) usually match or beat zero-shot GPT-4-class prompting on fixed classification tasks, at 1–2 orders of magnitude lower cost and latency. SetFit gets competitive with as few as 8 examples per class. A pairwise "does message X answer question Y" cross-encoder fits this mould, but no source benchmarked that exact task.

### Cited Findings
- Bucher & Martini (2024): fine-tuned smaller models beat zero-shot GPT-4, Claude Opus and GPT-3.5 on all four tasks (accuracy / macro-F1):
  - US-economy sentiment: DeBERTa-v3 0.92/0.90 vs GPT-4 0.87/0.84
  - Kavanaugh stance: DeBERTa-v3 0.94/0.93 vs GPT-4 0.58/0.51
  - German anger: XLNet 0.89/0.85 vs GPT-4 0.20/0.18
  - EU party positions: DeBERTa-v3 0.92/0.82 vs GPT-4 0.38/0.26
  - The sweet spot for training data is **200–500 labelled examples**. Below 200, performance stays under its potential, and above 500 it levels off. RoBERTa-large beat zero-shot BART on all datasets beyond 200 examples.
  - Caveats: the test sets differed (200-item test for fine-tuned vs the full set for zero-shot), and there were no formal significance tests.
  — [Fine-Tuned 'Small' LLMs (Still) Significantly Outperform Zero-Shot Generative AI Models in Text Classification, arXiv 2406.08660, 2024](https://arxiv.org/html/2406.08660v2)
- A 2026 cost-aware study: fine-tuned BERT-family encoders reach competitive or often better macro-F1 at 1–2 orders of magnitude lower cost and latency than zero- and few-shot LLMs. LLMs must generate output token by token even for a single label. ModernBERT-base inference ran at ~84–93 samples/s vs ~1–5 samples/s for LLM baselines (7–8B models below 1 sample/s). — [arXiv 2602.06370, 2026](https://arxiv.org/html/2602.06370)
- Counter-evidence:
  - Zero-shot GPT-4 was the best of the LLMs on some datasets and beat DeBERTa on one (71.33%). — [LLMs Are Zero-Shot Text Classifiers, arXiv 2312.01044, 2023](https://arxiv.org/pdf/2312.01044)
  - Fine-tuned GPT-4o beat fine-tuned BERT-base on food-safety regulation classification. — [arXiv 2501.14683, 2025](https://arxiv.org/pdf/2501.14683)
- SetFit (2022, still the standard few-shot baseline):
  - With 8 labelled examples per class, SetFit-MPNet is on par with T-Few 3B and beats PERFECT by 13.6 points and ADAPET by 4.0 points.
  - On RAFT (50 training examples per task), SetFit-RoBERTa-large (355M) beat GPT-3 (175B) on 7 of 11 tasks and ranked second after the human baseline.
  - A secondary source gives a +8.6-point average margin over GPT-3. It is not verified against the paper, and the "1600× smaller" claim conflicts with 175B/355M ≈ 490×.
  — [SetFit paper, arXiv 2209.11055](https://arxiv.org/pdf/2209.11055); [Hugging Face SetFit blog](https://huggingface.co/blog/setfit)
- A cross-encoder must run once per (message, candidate) pair, so cost scales with the number of candidates. That is fine for a handful of pending items. — [AIMultiple rerankers benchmark](https://aimultiple.com/es/rerankers)

### Inferences
- A pairwise cross-encoder (ModernBERT or DeBERTa-v3 with input `[pending question + context] [SEP] [incoming message]`, giving P(answers)) scored for each pending item, plus a "none" threshold, is a strong second opinion. It runs in milliseconds on CPU and needs about 200–500+ labelled pairs. Negatives are cheap to generate (each message paired with the non-matching pending items).
- A fine-tuned encoder's softmax can be temperature-scaled and conformalized like any classifier (CICC used fine-tuned BERT).
- Cold start: use the LLM router first, log its decisions and the users' button answers as labels, then train the encoder once 300–1,000 labels exist.

### Gaps
- I found no benchmark of ModernBERT vs DeBERTa-v3 vs LLMs on "does this reply answer this question" or dialogue reply attribution, and no specific latency numbers in ms for a ModernBERT cross-encoder.
- NLI zero-shot models (for example DeBERTa-MNLI used as "message entails answer to Q") were not benchmarked here.

## 6. Ensembles, cascades, agreement gating, and LLM-as-judge verification

### Takeaway
Cascades and agreement gating reliably trade a little extra abstention for lower error and cost. Agreement between *diverse* components (LLM plus fine-tuned encoder, or two different prompts) is more informative than one model agreeing with itself. Same-model agreement can be confidently wrong.

### Cited Findings
- Early-abstention cascades: +4.1% abstention gave −13.0% cost and −5.0% error. — [arXiv 2502.09054, 2025](https://arxiv.org/html/2502.09054v2)
- Semantic-agreement cascades (ensemble agreement as the deferral signal, not token confidence) matched large-model quality at about 40% of large-model compute and up to 60% lower latency. — [Semantic Agreement Enables Efficient Open-Ended LLM Cascades, arXiv 2509.21837, 2025](https://arxiv.org/html/2509.21837v3)
- Cascaded LLM framework for human-AI decisions: a small model, then a large model, then a human, with deferral by confidence. — [Cascaded Language Models for Cost-Effective Human–AI Decision-Making, arXiv 2506.11887, 2025](https://arxiv.org/html/2506.11887v3)
- Thresholding calibrated error probabilities is cost-optimal for cascades under stated assumptions. — [UCCI, arXiv 2605.18796, 2026](https://arxiv.org/html/2605.18796v1)
- Prior art: FrugalGPT (Chen et al. 2023), Hybrid LLM (Ding et al. 2024, learned quality-aware router) and RouteLLM (Ong et al. 2024, routers learned from preference data), as cited within [arXiv 2509.21837](https://arxiv.org/html/2509.21837v3).
- Judge ensembles and self-agreement can reflect shared bias or position priors rather than correctness. Confident errors recurred across providers above a null baseline. — [arXiv 2607.08065, 2026](https://arxiv.org/abs/2607.08065)

### Inferences
- For a precision-first router, a good gate is to auto-route only when all of these hold:
  - (a) the LLM's top label clears its calibrated threshold;
  - (b) an independent component agrees (a fine-tuned cross-encoder, or a per-candidate binary verifier call);
  - (c) the grounding check passes (section 7).
  Anything else goes to the two-button question. Each extra required agreement lowers coverage but multiplies the reductions in error, as long as component errors are not strongly correlated.
- An LLM-as-judge verifier (a second call: "Given pending question Q and message M, is M an answer to Q? yes/no + quote") is a cheap independent check if it uses a different prompt framing, and ideally a different model family.

### Gaps
- I found no published numbers on precision gains from LLM + fine-tuned-encoder agreement gating for classification specifically.

## 7. Grounding checks and cheap deterministic guards

### Takeaway
Requiring the model to quote the exact span that answers the pending item, and checking in code that the quote appears verbatim in the message, is a well-established hallucination guard (Anthropic's guidance). It reduces errors but does not eliminate them. It works best combined with explicit permission to answer "unsure".

### Cited Findings
- Anthropic's hallucination guidance:
  - Allow the model to say "I don't know".
  - Have it extract word-for-word quotes before doing the task.
  - Require a supporting quote for each claim and retract claims without one.
  - These techniques reduce but do not eliminate hallucinations, so critical information should be validated.
  - An older version of the page noted quote extraction is more effective for longer documents (>300 words) and may be less reliable for shorter ones.
  — [Anthropic docs: Reduce hallucinations](https://platform.claude.com/docs/en/test-and-evaluate/strengthen-guardrails/reduce-hallucinations); [older version](https://docs.anthropic.com/claude/docs/claude-is-hallucinating)
- The OpenAI cookbook likewise frames logprob-based checks as reducing, not eliminating, retrieval-based hallucinations. — [OpenAI Cookbook: Using logprobs](https://cookbook.openai.com/examples/using_logprobs)

### Inferences
- Deterministic guards that suit this router (code, not regex extraction of meaning):
  - The quoted evidence span must be a substring of the incoming message after whitespace and case normalisation. A failed check means unsure.
  - The chosen label must be one of the currently open pending-item ids. Enforce this with a structured-output enum built per request so the model cannot invent ids.
  - If only one item is pending and the message type is compatible (for example the pending item expects a date and the LLM-extracted value parses as a date), confidence can be higher. Several pending items whose expected answer types match the message mean ambiguity, so ask.
  - Timing and context features: a message sent right after a question was asked, or sent as a platform-level reply (for example a WhatsApp quoted reply id), is strong deterministic evidence that should override or shortcut the model.
- Because chat replies are short (often well under 300 words, and sometimes "yes" or "tomorrow"), quote-grounding is a weaker check here. The quote may be the whole message. Its main value is rejecting invented content, not resolving which item a bare "yes" answers. That ambiguity should go to the two-button question.

### Gaps
- I found no quantitative study of how much quote-verification improves *classification* precision (as opposed to QA hallucination rates).
