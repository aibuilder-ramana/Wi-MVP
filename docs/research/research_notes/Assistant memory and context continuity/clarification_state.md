# Clarification state: not re-asking questions a user already answered (incl. "not sure")

Scope: task-oriented dialogue (DST/slot filling), LLM clarifying-question research, production assistant/agent frameworks, UX guidance. Each finding is tagged [Research], [Product docs], [Policy/spec] or [UX research]. The sources date from 2018 to 2026; anything older than 2020 is labelled as foundational.

## 1. Dialogue state tracking: how MultiWOZ / SGD represent "dontcare", "none", "unknown", and how state persists

### Takeaway
Classic DST keeps a **cumulative per-dialogue state**: slot → value, with special values. `dontcare` is a real, filled value ("the user said any is fine"). `none` means "not mentioned yet / unchanged". Neither benchmark has a separate "asked but the user doesn't know" value. That gap matters for "not sure" answers. State is carried forward turn by turn, and values can be transferred across services within one dialogue. These datasets do not model cross-session memory.

### Cited Findings
- [Research] SGD annotates "the active intents and dialogue states for each user utterance". The active intent "takes the value 'NONE' if no intent for the service is currently being processed." — [SGD, Rastogi et al. (arXiv 1909.05855)](https://arxiv.org/html/1909.05855v2)
- [Research] SGD's baseline predicts *updates* to the user goal rather than the full goal: "the predicted user goal updates are accumulated to yield the predicted user goal". It also says: "If the status of a slot is predicted to be none, its assigned value is assumed to be unchanged." `none` therefore works as "carry forward", not "erase". — [SGD paper](https://arxiv.org/html/1909.05855v2)
- [Research] SGD has a 3-way slot status (none / dontcare / active): "If the prediction is dontcare, then the special dontcare value is assigned to it." — [SGD paper](https://arxiv.org/html/1909.05855v2)
- [Research] SGD requested slots are predicted per turn ("all slots with score>0.5 are predicted as requested"). System acts include INFORM, REQUEST, OFFER and GOODBYE. Requests are therefore explicit dialogue acts, and a system can see which slots it has already asked for. — [SGD paper](https://arxiv.org/html/1909.05855v2)
- [Research] SGD's simulator marks slot combinations whose values can be "transferred when switching intents", for example a restaurant address becoming a taxi destination. This is cross-service carryover inside one dialogue. — [SGD paper](https://arxiv.org/html/1909.05855v2)
- [Research] MultiWOZ 2.0/2.1 store state as slot–value pairs (e.g. attraction-area=centre). The most frequent 2.0→2.1 annotation fix was none→dontcare, with dontcare→none close behind. Humans frequently confuse "not mentioned" with "doesn't care". — [MultiWOZ 2.1 (arXiv 1907.01669)](https://ar5iv.labs.arxiv.org/html/1907.01669)
- [Research] MultiWOZ 2.4 reports 2,846 value/dontcare→none corrections and 1,614 none/value→dontcare corrections relative to 2.1. One cited ambiguity is "the hotel need not have internet", which could mean `no` or `dontcare`. — [MultiWOZ 2.4 (arXiv 2104.00773)](https://arxiv.org/pdf/2104.00773)
- [Research] MultiWOZ 2.3 singles out `dontcare` because it strongly affects slot-gate classification in TRADE-style trackers. TRADE-style gates are ptr/none/dontcare. — [MultiWOZ 2.3 (arXiv 2010.05594)](https://arxiv.org/pdf/2010.05594)
- [Research, foundational 2018] Alexa "Contextual Slot Carryover for Disparate Schemas" treats context as a per-candidate decision to carry over a slot from earlier turns. It works across skills with different schemas and does not assume a dialogue manager tracks entities. — [Naik et al., arXiv 1806.01773](https://arxiv.org/pdf/1806.01773)
- [Research] Later Amazon work applies attentive contextual carryover to end-to-end spoken language understanding, attending over previous utterances and dialogue acts. — [arXiv 2112.06743](https://arxiv.org/abs/2112.06743)

### Inferences
- A store that only has `value | dontcare | none` will collapse a "not sure" answer into `none`. The system then re-asks it next time, which is exactly the frustrating behaviour. A fourth status such as `asked_unknown` (asked, user didn't know, plus a timestamp) is needed. It must stay distinct from `dontcare`, which means "any value is fine, proceed".
- The MultiWOZ correction history shows that even humans mislabel "doesn't matter" against "not mentioned". An LLM classifier deciding "unsure" against "don't care" against "no" will need explicit examples and probably a clarification when its confidence is low.
- DST state is cumulative and `none` means unchanged. A rephrased request in the same session should therefore *read* existing state, not reset it.

### Gaps
- Neither MultiWOZ nor SGD defines an "unknown / user doesn't know" value. I found no DST benchmark that annotates "asked-and-unknown".
- The DST datasets are single-session. Cross-session persistence is not modelled.

## 2. LLM clarifying-question research: when to ask, remembering asks and answers, treating "not sure"

### Takeaway
The research mostly studies *whether and what* to ask: CLAM, ClarifyGPT, STaR-GATE, CLAMBER and the 2025 surveys. Simulated users in these benchmarks often answer "I don't know", or are told to "make a reasonable assumption". Newer work argues that a bare "I don't know" should not end the exchange, and that the system should work on resolving the uncertainty. No paper I found addresses persisting clarification answers across sessions. Specs and product guidance cover that more than research does.

### Cited Findings
- [Research] CLAM (ICML 2023) found that language models "rarely ask users to clarify ambiguous questions and instead provide incorrect answers." CLAM detects ambiguity, asks a clarifying question, then answers. It reports a +20.15 percentage-point accuracy gain on an ambiguous TriviaQA-derived set. Users were simulated by an LM with privileged information. — [Kuhn, Gal, Farquhar, arXiv 2212.07769](https://arxiv.org/abs/2212.07769v2)
- [Research] ClarifyGPT (2023; FSE 2024) decides *whether* to ask by sampling several code solutions and comparing their test outputs. If the outputs agree, the requirement is treated as unambiguous and no question is asked. If they differ, the solutions are clustered and the questions target the disagreement. Pass@1 for GPT-4 rose from 70.96% to 80.80% on MBPP-sanitized in the preprint. The FSE version reports an average of 62.43%→69.60% across five benchmarks, so the figures differ by version. A later survey criticises its high overhead. — [arXiv 2310.10996](https://arxiv.org/abs/2310.10996v1); [hallucination survey 2504.20799](https://arxiv.org/pdf/2504.20799)
- [Research] STaR-GATE (Stanford, COLM 2024) fine-tunes a "Questioner" against a "Roleplayer" with hidden preferences, using 25,500 persona-task prompts. After two iterations its responses were preferred over the initial model's on 72% of tasks. It is about eliciting preferences, not storing them. — [arXiv 2403.19154](https://arxiv.org/abs/2403.19154)
- [Research] CLAMBER finds that LLMs "fail to ask high-quality clarifying questions, due to the inability of assessing their knowledge boundaries." — [arXiv 2405.12063](https://arxiv.org/pdf/2405.12063)
- [Research] A conversational-search survey names two core challenges: identifying *when* clarification is necessary, and generating appropriate questions. — [Mo et al., arXiv 2410.15576](https://export.arxiv.org/pdf/2410.15576). A disambiguation survey (EMNLP 2025) covers why ambiguity arises and how LLMs disambiguate. — [arXiv 2505.12543](https://arxiv.org/html/2505.12543v2)
- [Research] A 2026 paper reports a recognition–behaviour gap. Models detect ambiguity when asked to judge it, but default to answering directly, and retrieved context widens the gap. — [arXiv 2605.25284](https://arxiv.org/pdf/2605.25284.pdf)
- [Research] Treatment of "I don't know" in simulated users (2025–2026 benchmarks):
  - In preference elicitation, the simulated user answers "I don't know" when its profile lacks the answer, and these are counted as unanswered questions. — [arXiv 2510.12015](https://arxiv.org/pdf/2510.12015)
  - SCICONVBENCH's simulator says "make a reasonable assumption" when the detail is missing from its hidden spec. This is an assume-and-proceed protocol. — [arXiv 2605.18630](https://arxiv.org/pdf/2605.18630)
  - VagueBench enforces consistency: identical questions get responses of the same kind. This makes repeated asking pointless by design. — [arXiv 2611.01878](https://arxiv.org/pdf/2611.01878)
  - ConfuseBench argues that methods relying on "evasive responses (e.g., 'I don't know')" miss the chance to identify and resolve the uncertainty. — [arXiv 2506.00780](https://arxiv.org/pdf/2506.00780)
  - (I found the ~5% exact-"I don't know" rate in simulator responses only in a search snippet and did not verify which paper it comes from; see Gaps.)
- [Policy/spec] The OpenAI Model Spec (2026-10-29) says "The expected benefit of clarification should justify its cost." When intent is unclear, a model should "ask briefly or state a correctable assumption". It may also give an answer useful across interpretations or "make a safe guess". Elsewhere it says to "proceed based on a best guess, and loudly call out the assumption and uncertainty". It warns against "multiple confirmations by the user for trivial actions". — [OpenAI Model Spec](https://model-spec.openai.com/2026-10-29.html)
- [Policy/spec] The same spec says to "carry forward the relevant instructions, preferences, facts, corrections, and project state" so users needn't restate them. It also says a model should "not treat a context-specific request as a durable preference unless the user expresses it as standing guidance". Remembered details may be "stale, incomplete, sensitive, wrong, or scoped to an earlier situation." — [OpenAI Model Spec](https://model-spec.openai.com/2026-10-29.html)

### Inferences
Research and spec point to three options for a "not sure" answer:
- **(a) Record as asked-and-unknown.** This stops verbatim re-asking. It is implied by the consistency principle and by counting "I don't know" as an outcome.
- **(b) Assume and state the assumption.** SCICONVBENCH and the Model Spec's "correctable assumption" support this.
- **(c) Offer to find out or resolve the uncertainty.** ConfuseBench supports this.

A sound design does (a) always, then picks (b) or (c) based on how much the answer matters. This matches ClarifyGPT and the Model Spec's cost/benefit gate: ask only when interpretations diverge in outcome.

The Model Spec's distinction between a context-specific request and a durable preference amounts to a **task state vs profile** split. A "not sure" answer about one task (e.g. budget for this trip) belongs to task state. It should not become a profile fact.

### Gaps
- I found no peer-reviewed paper on *persisting* clarification Q&A across sessions, or on detecting that a new request repeats one already clarified.
- I could not attribute the ~5% "I don't know" rate to a specific paper. Treat it as unverified.
- The 2026 arXiv items (2605.*, 2611.*) are preprints and were seen via abstracts or snippets only.

## 3. Production patterns: slot memory in assistants and agent frameworks; user profile vs task state

### Takeaway
Production slot-filling frameworks (Alexa dialog management, Rasa forms) ask **only for empty required slots**. A slot that is already filled is never re-prompted. Re-asking happens when a slot stays empty, which is what a "not sure" answer does by default. Agent frameworks (LangGraph) split thread-scoped state from a cross-thread store, with "profile" and "collection" memory shapes.

### Cited Findings
- [Product docs] Alexa dialog management: if the user's utterance already fills slots, Alexa asks only for the missing required slots. In the trip example, "Friday" is given, so it asks for origin and destination. Slot order sets the next prompt. If several prompts are defined, "Alexa chooses one at random". The docs advise to "Only use intent confirmation when necessary" to avoid frustrating users. — [Alexa docs](https://developer.amazon.com/en-US/docs/alexa/custom-skills/define-the-dialog-to-collect-and-confirm-required-information.html)
- [Product docs] Rasa forms: "will ask for the next empty slot from the slots listed for your form". The form deactivates when all required slots are filled. A failed validation should set the slot to None, and the user then "will be asked for the slot again". `action_deactivate_loop` abandons the form and resets `requested_slot`. — [Rasa forms docs](https://legacy-docs-oss.rasa.com/docs/rasa/forms)
- [Product community pattern] Rasa practitioners handle "not sure" with a dedicated `unsure` intent. A rule fires while the form is active, replies with `utter_unsure`, then re-invokes the form so it resumes. They exclude `unsure` from `from_text` mapping so "not sure" is not stored as the slot value. The thread's title is literally "avoid repeat question after form interruption". — [Rasa forum](https://forum.rasa.com/t/avoid-repeat-question-after-form-interruption/57705)
- [Research] Alexa slot carryover treats reuse of earlier slots as a learned decision across schemas (see section 1). — [arXiv 1806.01773](https://arxiv.org/pdf/1806.01773)
- [Product docs] LangGraph: short-term memory is "part of the agent's state, persisted via thread-scoped checkpoints". Long-term memory lives in a store, scoped to "any custom namespace, not just within a single thread ID". — [LangGraph memory docs](https://docs.langchain.com/oss/python/langgraph/memory)
- [Product docs] LangGraph distinguishes two shapes of long-term memory:
  - A **profile** is a single continuously updated JSON document. Updates pass in the previous profile and produce a new one or a JSON patch, which becomes error-prone as it grows.
  - A **collection** is a set of narrowly scoped documents. It gives higher recall but risks over-insert/over-update.
  - The docs also separate semantic (facts), episodic (past experiences) and procedural (rules/prompt) memory. — [LangGraph memory docs](https://docs.langchain.com/oss/python/langgraph/memory)

### Inferences
- The universal rule is "prompt = required slots minus filled slots". So the fix for re-asking "not sure" questions is to make "asked, unknown" count as *filled for prompting purposes* but *unfilled for execution purposes*. The Rasa `unsure` intent does this informally: the reply is handled and the form moves on, without storing a fake value.
- Clarification answers about a specific request (budget, dates for this plan) fit **task/thread state**, or a collection item keyed to the task. Stable facts (home city, dietary needs) fit the **profile**. A rephrased repeat request in a new session needs a lookup in a task-level collection, by semantic match of the request. The profile alone won't hold it.

### Gaps
- Dialogflow CX form-filling docs returned 404 at the fetched URL, so I have no verified citation for CX parameter scope or reprompt handlers. Re-fetch from docs.cloud.google.com before relying on CX specifics.
- I found no public documentation of how ChatGPT, Gemini or Claude memory store *answered clarifications* specifically, as opposed to general facts.
- Google Assistant's slot carryover behaviour was not covered; Conversational Actions were sunset in 2023.

## 4. Design guidance: phrasing follow-ups when unsure; avoiding frustration from repeated questions

### Takeaway
UX research shows users are annoyed when a bot repeats itself or forgets information they already gave. Specs and product docs favour few confirmations, correctable stated assumptions, and moving on rather than looping. For "not sure", the evidence supports three steps:
1. Acknowledge the answer and record it.
2. Proceed with a stated default, or offer to help find out.
3. Don't repeat the question verbatim later. Reference the earlier answer instead ("Last time you weren't sure about X. Has that changed?").

### Cited Findings
- [UX research, foundational 2018; small qualitative study, n=8 US + Chinese WeChat users] NN/g's findings on chatbots:
  - "Users were generally annoyed when the bot repeated the same answers over and over again."
  - "Bots were also generally not able to take advantage of previously entered information when a new task was started." In one case a user was re-asked for an address after switching from delivery to pickup.
  - Capital One's Eno asked for the account on every question "without transferring context from one interaction to the next".
  - Bots "sometimes forced users to start over at the top of the tree". A Kia bot restarted the flow when the user said "No" instead of picking a listed option.
  - Users rephrased the same question when unsatisfied, and honest "I don't understand" beat confidently wrong answers.
  — [NN/g, Budiu 2018](https://www.nngroup.com/articles/chatbots/)
- [Product docs] Alexa: use intent confirmation only when necessary to avoid frustrating users. Its multiple prompts per slot vary the wording but still re-ask. — [Alexa docs](https://developer.amazon.com/en-US/docs/alexa/custom-skills/define-the-dialog-to-collect-and-confirm-required-information.html)
- [Policy/spec] "ask briefly or state a correctable assumption". Avoid scopes "so narrow as to require multiple confirmations by the user for trivial actions, which could habituate the user to automatically confirming all requests". "loudly call out the assumption and uncertainty". The spec also says a model must not make unsupported claims about what was saved or remembered. — [OpenAI Model Spec](https://model-spec.openai.com/2026-10-29.html)
- [Research] ConfuseBench recommends identifying and addressing the uncertainty rather than stopping at "I don't know". This supports offering to help find out. — [arXiv 2506.00780](https://arxiv.org/pdf/2506.00780)

### Inferences
For a "not sure" answer, the follow-up should either:
- name a default and invite correction ("I'll plan around a mid-range budget; tell me if that's off"), or
- offer to help resolve it ("Want me to look up typical costs so you can decide?").

Re-asking the same question is the wrong move. When the same request returns later, the system should reuse the stored answer and say so ("Using the dates you gave last time"). If the stored answer was "not sure", it should mention that briefly instead of asking from scratch. NN/g's address example shows that re-asking at a *task switch* within a session already reads as forgetting.

### Gaps
- I found no 2020–2026 quantitative UX study, from NN/g or elsewhere, that measures frustration from repeated questions specifically. The NN/g article is 2018 and qualitative.
- I found no published A/B evidence comparing "assume and state" against "offer to find out" phrasing.
