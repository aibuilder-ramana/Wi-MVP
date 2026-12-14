# How production conversational frameworks decide "answer to the pending question" vs "new request"

Research date: 2026-12-10. Research covered official docs fetched that day, plus a few searches. Where a page could not be fetched or did not cover a point, that is noted under Gaps. Nothing in Gaps should be treated as fact.

## Rasa CALM / Rasa Pro: SetSlot vs StartFlow vs Clarify vs CannotHandle; interruptions and resume

### Takeaway
Rasa CALM turns every user message into a list of typed commands using an LLM "command generator". The prompt shows the LLM the active flow and the slot currently being asked for. The LLM then picks one of these commands: set slot, start flow, cancel flow, clarify (disambiguate) between flows, skip the question, chitchat, knowledge answer, handoff, or cannot-handle. Starting a new flow mid-collect pushes it onto a dialogue stack. When it finishes, the system pattern `pattern_continue_interrupted` asks "Would you like to resume …?" (or "which one?" if several flows were interrupted) instead of resuming silently.

### Cited Findings
- **Command set.** The command generator can: start a new flow, cancel the current flow, intercept messages that try to skip the current collect step, set a slot, ask for clarification, give a chitchat reply (predefined or generated), give a free-form knowledge answer, hand off to a human, signal an internal error, and signal that it could not produce any command. Built-in classes include StartFlowCommand, CancelFlowCommand, SetSlotCommand and HumanHandoffCommand. — [Rasa docs: command generator](https://rasa.com/docs/pro/customize/command-generator.md)
- **Example prompt actions.** `start flow flow_name`, `set slot slot_name slot_value`, `cancel flow`, `disambiguate flows flow_name1 … flow_name_n`, `provide info`, `offtopic reply`. — [Rasa docs: command generator](https://rasa.com/docs/pro/customize/command-generator.md)
- **What the LLM sees.** The prompt includes the flow on top of the dialogue stack and "which slot (if any) is currently being asked for". Template variables include `current_flow` and `flow_slots`. This is how CALM tells an answer apart from a new request: the LLM sees the pending question explicitly. — [Rasa docs: command generator](https://rasa.com/docs/pro/customize/command-generator.md)
- **Flow retrieval.** By default, CALM embeds-matches the incoming message against every flow and puts only the top matches into the prompt. This step can be turned off, tuned, or set to always include certain flows. — [Rasa docs: command generator](https://rasa.com/docs/pro/customize/command-generator.md)
- **Rasa's published CALM prompts (HF dataset).** The prompts tell the model to "take a conservative approach and clarify before proceeding". They include `Clarify(flow_a, flow_b)` for multiple matching flows and a single-flow Clarify to confirm understanding. They include `SkipQuestion()` for messages that try to bypass the current step. When it is unclear whether the user wants to skip the step or cancel, the prompts say to cancel the flow. — [rasa/command-generation-calm-demo-v1 (Hugging Face)](https://huggingface.co/datasets/rasa/command-generation-calm-demo-v1)
- **`pattern_clarification`.** This is the "conversation repair flow for handling ambiguous requests that could match multiple flows". If candidate names exist, it runs `action_clarify_flows` and then `utter_clarification_options_rasa`. Otherwise it runs `utter_clarification_no_options_rasa`. `max_clarification_options` defaults to 3. `CLARIFY_ON_MULTIPLE_START_FLOWS=True` triggers clarification when the generator predicts more than one StartFlow while no flow is active. — [Rasa patterns reference](https://rasa.com/docs/reference/primitives/patterns)
- **`pattern_continue_interrupted` (the digression/resume handler).**
  - If more than one flow was interrupted, it collects `interrupted_flow_to_continue` and asks which flow to resume. Answering "none" cancels them all.
  - Otherwise it collects the boolean `continue_interrupted_flow_confirmation`. Yes runs `action_continue_interrupted_flow`. No runs `action_cancel_interrupted_flows`.
  - Default text: "Would you like to resume {{context.interrupted_flow_options}}?"
  - Source: [Rasa patterns reference](https://rasa.com/docs/reference/primitives/patterns)
  - Rasa's docs call this the default handler for digressions, meaning a user moving from one flow to another mid-conversation. You override it by defining a flow with the same name. The docs advise keeping pattern overrides short "since most patterns interrupt an ongoing flow". — [Rasa conversation patterns](https://rasa.com/docs/learn/concepts/conversation-patterns/), [Rasa patterns (customize)](https://rasa.com/docs/pro/customize/patterns/)
- **`pattern_cannot_handle`.** It branches on `context.reason` (`cannot_handle_chitchat`, `cannot_handle_not_supported`, `cannot_handle_no_relevant_answer`, otherwise `utter_ask_rephrase`). The default `utter_cannot_handle` is "I'm sorry, I'm not trained to help with that." It activates "if no flow or relevant documents apply". — [Rasa patterns reference](https://rasa.com/docs/reference/primitives/patterns), [Rasa conversation repair](https://rasa.com/docs/rasa-pro/concepts/conversation-repair)
- **`pattern_correction`.** If the user changes an already-filled slot, it runs `action_correct_flow_slot` and says "Ok, I am updating {slots} to {values} respectively". You can override it with a `confirm_slot_correction` bool slot so corrections need confirmation. — [Rasa patterns reference](https://rasa.com/docs/reference/primitives/patterns)
- **`pattern_cancel_flow`.** Default text: "Okay, stopping {{ context.canceled_name }}." — [Rasa patterns reference](https://rasa.com/docs/reference/primitives/patterns)
- **`pattern_completed`.** Collects `continue_conversation` with `ask_before_filling: true`, so the question is asked even if the slot already holds a value. — [Rasa patterns reference](https://rasa.com/docs/reference/primitives/patterns)
- **`pattern_internal_error`.** Handles separate errors for input that is too long or empty. Since 3.17 it exposes agent and MCP tool failure details in `context.info`. — [Rasa patterns reference](https://rasa.com/docs/reference/primitives/patterns)
- **Underlying paper.** Bocklisch, Werkmeister, Varshneya and Nichol, "Task-Oriented Dialogue with In-Context Learning", arXiv 2402.12234, Feb 2024. LLMs translate conversation into a DSL that drives deterministic business logic. The abstract gives only qualitative claims ("significantly less effort"; handles dialogues "extremely challenging for NLU-based systems") and no accuracy numbers. — [arXiv 2402.12234](https://arxiv.org/abs/2402.12234)

### Inferences
- The core of the Rasa design is to make the pending question an explicit input to one classifier, and have that classifier output typed decisions (SetSlot / StartFlow / Clarify / Cancel / CannotHandle) rather than free text. Deterministic code then decides what happens.
- Interruption keeps the paused task on a stack. Resuming is explicit and confirmed ("Would you like to resume X?"), and the bot asks "which one?" when several are paused. This maps directly onto a WhatsApp assistant that holds several pending items.
- "Clarify when ambiguous" is pushed into the prompt (be conservative) and also into config (clarify when there are several StartFlows, capped at 3 options).

### Gaps
- I found no published Rasa accuracy number for SetSlot vs StartFlow decisions. The paper abstract has none, and I did not read the full PDF.
- I could not fetch the exact current prompt text of the default CompactLLMCommandGenerator / SearchReadyLLMCommandGenerator, or their version and deprecation history (the reference page URL returned 404).
- I could not confirm the flow-level digression config keys some older material mentions (e.g. `ask_confirm_digressions`, `block_digressions`). They do not appear on the patterns page, so treat them as unverified.

## Google Dialogflow CX: parameter filling, intent switching, no-match/no-input

### Takeaway
While a page is filling a form parameter, intent routes in scope (page-level, plus flow-level routes that have an intent requirement) are evaluated before parameter reprompt handlers. A strong match to another intent therefore wins and transitions away. If nothing matches, CX uses only the current parameter's reprompt handlers (`sys.no-match-1..6`, `sys.no-input-1..6`). With none defined, it repeats the initial prompt.

### Cited Findings
- **Scope during form filling:**
  - "Event handlers applied to a form parameter that the agent is currently attempting to fill are in scope."
  - Page-level routes are always in scope.
  - Flow-level routes are in scope on other pages only if they have an intent requirement.
  - Source: [Dialogflow CX handlers](https://docs.cloud.google.com/dialogflow/cx/docs/concept/handler)
- **Evaluation order:**
  1. Intent routes (page, page route groups, flow, flow route groups).
  2. Condition-only routes.
  3. Event handlers (parameter-level first, then page, then flow).
  - Evaluation stops when a handler with a transition target is called. A matched intent is consumed, so only the first route for it can run.
  - Source: [Dialogflow CX handlers](https://docs.cloud.google.com/dialogflow/cx/docs/concept/handler)
- **Parameter-level no-match.** It fires when "End-user input does not satisfy the form parameter". While filling a parameter, the agent "checks only the reprompt handlers for that parameter" for no-match and no-input, and page- and flow-level handlers for these events are ignored. "If no matching reprompt handler is defined on the parameter, the initial prompt for the parameter is repeated." `sys.no-match-[1-6]` and `sys.no-input-[1-6]` run in order instead of the default, giving escalating reprompts for up to 6 attempts. — [Dialogflow CX handlers](https://docs.cloud.google.com/dialogflow/cx/docs/concept/handler)
- **Order and turns.** Required parameters are collected in page order. "Usually only one form parameter is set" per turn. Several can be set in one turn when they are also intent parameters of a matched intent, which the docs call an optimization not to rely on. — [Dialogflow CX parameters](https://docs.cloud.google.com/dialogflow/cx/docs/concept/parameter)
- **Like-named parameters.** When an intent match sets an intent parameter, "like-named form parameters for the active page are set to the same value". Session parameters with the same name auto-fill form parameters when the page becomes active, so answers given earlier are not re-asked. — [Dialogflow CX parameters](https://docs.cloud.google.com/dialogflow/cx/docs/concept/parameter)
- **Escalation.** Reprompt handlers can transition to another page after a set number of failed attempts. — [Dialogflow CX parameters](https://docs.cloud.google.com/dialogflow/cx/docs/concept/parameter)

### Inferences
- CX's rule is "intent first, then slot". That works because CX intents are trained classifiers with a threshold. It is risky for free-text slots, because any text can look like an intent. This is why vendors added per-question switch controls (see Lex and Copilot below).
- The numbered no-match-1…6 handlers are a proven pattern for escalating reprompts: reword, then give an example, then hand off or abandon.

### Gaps
- I could not fetch the current CX ML-settings page that gives the default intent classification threshold. My training knowledge says 0.3, but it is unverified here.
- I could not confirm current CX Playbooks / generative-agent behaviour for slot vs intent decisions.

## Amazon Lex V2 (and Alexa): slot elicitation, intent switching, confirmation, fallback, runtime hints

### Takeaway
By default, Lex V2 may switch intent while eliciting a slot or confirming if another intent wins. Since April 2025, the request attribute `x-amz-lex:intent-switch = DISABLE` pins the conversation to the current intent during slot elicitation and confirmation. Per-locale NLU confidence thresholds route low-confidence input to `AMAZON.FallbackIntent`. Runtime hints bias slot resolution toward expected values.

### Cited Findings
- **April 2025 change.** Lex "now allows you to disable automatic intent switching during slot elicitation using request attributes … ensure that your bot stays focused on collecting all necessary slots, or confirmations for the current intent, even if the user's utterance matches another intent with higher confidence." It works in all Lex languages and regions. — [AWS What's New, Apr 2025](https://aws.amazon.com/about-aws/whats-new/2025/04/amazon-lex-control-intent-switching-during-conversations)
- **The attribute.** "To control whether users can switch between intents during intent confirmation or slot elicitation, use the `x-amz-lex:intent-switch` request attribute. When set to `DISABLE`, this attribute prevents users from triggering a different intent while they are in the middle of completing the current intent flow." For example, while booking a flight, "check weather" or "book hotel" are ignored. Request attributes do not persist, so the attribute must be sent on every request. — [Lex V2 request attributes](https://docs.aws.amazon.com/lexv2/latest/dg/context-mgmt-request-attribs.html)
- **Confidence threshold.** Set per locale (0.00–1.00) through the console or `nluIntentConfidenceThreshold` in CreateBotLocale. If all intent scores fall below it, Lex returns `AMAZON.FallbackIntent` as the top intent. — [Lex V2 intent confidence scores](https://docs.aws.amazon.com/lexv2/latest/dg/using-intent-confidence-scores.html)
- **Runtime hints.** Phrases supplied at runtime "used only when eliciting a slot value". Hints are preferred over similar values, but if the input differs the original input is used. Limited to en-US / en-GB and 8 kHz audio. — [Lex V2 runtime hints](https://docs.aws.amazon.com/lexv2/latest/dg/using-hints.html)
- **Assisted NLU mode.** Lex uses traditional NLU first and calls the LLM only when confidence is below the threshold or the input routes to FallbackIntent. This is a cheap-first, LLM-on-doubt cascade. — [Lex V2 assisted NLU](https://docs.aws.amazon.com/lexv2/latest/dg/assisted-nlu-modes.html)

### Inferences
- A per-turn switch-lock flag sent while a specific slot or confirmation is pending is exactly the "never fill a free-text slot with a new intent / never let a Yes-No drift" control. Wi can apply it per pending item type, e.g. lock on Yes/No confirmation and allow on open questions.
- Assisted NLU shows the production pattern of deterministic or cheap matching first and an LLM only when uncertain.

### Gaps
- I did not confirm Lex's default threshold value (often cited as 0.40) on a fetched page.
- I did not reach the Lex docs for confirmation-prompt failure counts or slot-retry defaults.
- I did not research Alexa's dialog-management intent switching (Dialog.Delegate / ElicitSlot with updatedIntent). It is uncovered here.

## Microsoft Copilot Studio: topic switching at a Question node, thresholds, disambiguation

### Takeaway
Each Question node has an **Allow switching to another topic** toggle and an **Only selected topics** whitelist. A switch happens only when the reply matches another topic's trigger "with high confidence". With NLU+ there is a numeric cutoff (default 0.3, agent-level, overridable per target topic). Microsoft's own fix when answers hijack other topics is to turn switching off on that question.

### Cited Findings
- **Interruption settings:** "Allow switching to another topic: The user can switch to a new topic when their response to the question matches a trigger for the other topic with high confidence." "Only selected topics: Specify the topics that the user can switch to from this question node." — [Copilot Studio: Ask a question](https://learn.microsoft.com/en-us/microsoft-copilot-studio/authoring-ask-a-question)
- **Microsoft's tip:** "If you notice problems with your agent where the answer to a question triggers another topic, instead of filling the variable associated with the question node, try turning off Allow switching to another topic." — [Copilot Studio: Ask a question](https://learn.microsoft.com/en-us/microsoft-copilot-studio/authoring-ask-a-question)
- **Reprompt default.** "Repeat up to 2 times" is the default. Other options are "Repeat once" and "Don't repeat".
- **No valid entity found.** The default action is **Escalate**. Alternatives: set a default value, set the variable to empty and move on, or redirect to a topic.
- **Skip behaviour.** "Allow question to be skipped" (if the variable already has a value) or "Ask every time".
- **Include metadata.** Exposes `.Value`, `.Literal` and `.ConfidenceScore` (0–1) so you can branch on confidence to "disambiguate or reprompt".
- Source for the last four items: [Copilot Studio: Ask a question](https://learn.microsoft.com/en-us/microsoft-copilot-studio/authoring-ask-a-question) (updated 2026-11-07)
- **NLU+ topic-switch thresholds:**
  - Agent-level "NLU intent confidence score" ranges 0–1, default 0.3.
  - The score must be strictly greater than the threshold.
  - Per-topic override sits on the target topic. The precedence is target-topic threshold, then agent threshold, then 0.3, with no combining.
  - "A score that passes the threshold doesn't guarantee a topic switch … a valid answer to a question can be captured as an entity instead of being treated as a topic change."
  - Recommended tuning: "Raise a threshold if unwanted matches interrupt the flow. Lower a threshold if intended switches are too difficult," and test "valid answers while the agent is asking a question".
  - Requires classic orchestration with NLU+.
  - Source: [Copilot Studio: NLU+ confidence thresholds](https://learn.microsoft.com/en-us/microsoft-copilot-studio/nlu-plus-confidence-threshold)
- **Redirect and End all topics.** By default, a Redirect returns to the originating topic when the called topic ends (a stack). "End all topics" makes the next message be treated as the first of a new conversation. Topics with confirmation prompts are not re-entrant: re-invoking can reuse dialog state and "treat prior confirmation steps as already completed", so split them into a parent loop topic and a child execution topic. — [Copilot Studio: Manage topics](https://learn.microsoft.com/en-us/microsoft-copilot-studio/authoring-topic-management)
- **Disambiguation.** Microsoft suggests a disambiguation topic and a catch-all that redirects through clarifying questions when trigger phrases overlap, plus a topic-overlap detection feature. — [Copilot Studio topic authoring best practices](https://learn.microsoft.com/en-us/microsoft-copilot-studio/guidance/topic-authoring-best-practices)
- **Community report (Nov 2025, not official).** Copilot Studio keeps evaluating every user message against all triggers, even inside a topic. The settings label to stop this varies by version. — [Microsoft Q&A](https://learn.microsoft.com/en-us/answers/questions/5620653/copilot-studio-generative-nodes-jumping-between-to)

### Inferences
- The best documented controls across vendors are the same three: a per-question allow/deny switch, an allow-list of escapable targets, and a confidence cutoff where a valid answer to the question wins ties.
- Copilot's warning that confirmation topics are not re-entrant is relevant to Wi's drafts awaiting Yes/No. Each confirmation should be a fresh, uniquely identified pending item, not reused state.

### Gaps
- I did not fetch the exact behaviour and threshold of the "Multiple Topics Matched" system topic ("Did you mean…").
- I did not cover generative orchestration's handling of question-node interruptions.

## LLM-native agent frameworks: LangGraph, OpenAI Agents SDK, Botpress, Voiceflow

### Takeaway
LangGraph and the OpenAI Agents SDK model a pending question as a serialized pause. Resuming is an explicit, separate API call (`Command(resume=...)` or `Runner.run(agent, state)` after approve/reject). Neither framework decides for you whether a new user message is an answer or a new request. That routing layer is left to the application.

### Cited Findings
- **LangGraph interrupts:**
  - `interrupt()` inside a node pauses the graph. You resume by re-invoking with `Command(resume=value)`, and the value becomes the return of `interrupt`.
  - When parallel branches interrupt, "map each interrupt ID to its resume value" so "each response is paired with the correct interrupt".
  - `thread_id` is "effectively your persistent cursor". Reusing it resumes the same checkpoint, and a new one starts empty.
  - Source: [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- **LangGraph rules:**
  - On resume, "the runtime restarts the entire node from the beginning", so side effects before `interrupt()` must be idempotent.
  - Do not wrap `interrupt()` in a bare try/except.
  - Interrupt order must be stable, because matching is index-based.
  - For validation, don't loop `while True` around `interrupt()`. Store the re-prompt in state and loop through a conditional edge.
  - The docs warn against using `Command(update=...)` to continue conversations and say to pass a plain input dict instead.
  - The docs do not say what to do when the user sends a new request while an interrupt is pending.
  - Source: [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- **OpenAI Agents SDK:**
  - Tools take `needs_approval=True` or a callable. When approval is needed, the run pauses and `result.interruptions` holds `ToolApprovalItem`s.
  - `result.to_state()` returns a `RunState`. You call `state.approve(...)` or `state.reject(...)` (optionally `always_approve` / `always_reject`), persist with `state.to_json()`, restore with `RunState.from_json`, and resume with `Runner.run(agent, state)`.
  - Partial resolution is allowed: unresolved items stay pending.
  - The page does not address a new user message arriving while approvals are pending.
  - Source: [OpenAI Agents SDK: human in the loop](https://openai.github.io/openai-agents-python/human_in_the_loop/)

### Inferences
- In LLM-native stacks, "answer vs new request" lives in the app's router. A common production design keeps a table of pending items, each with a stable id (like LangGraph interrupt ids and Agents SDK `ToolApprovalItem`s). Each inbound message is then classified as resolve(id, value), new request, or ambiguous (clarify). Only resolve calls the resume API. The Agents SDK's partial resolution matches a multi-pending WhatsApp setup.

### Gaps
- Botpress (Autonomous Node / capture-information card "allow user to change topic"-type settings) and Voiceflow (Capture step "listen for other triggers", No match / No reply counts) were not researched within the tool budget. Their settings are unverified here.

## Messaging-channel signals: WhatsApp context, button ids, Telegram reply_to_message

### Takeaway
On WhatsApp, inbound interactive replies carry both the developer-set button or list row `id` and a `context.id` equal to the wamid of the message containing the button. Together these give a deterministic, LLM-free attachment to the exact pending item. Telegram's `reply_to_message` (plus ForceReply) gives the same for quoted replies.

### Cited Findings
- **WhatsApp `button_reply`.** It arrives with `"context": {"from": "<business number>", "id": "wamid…"}` and `"interactive": {"type": "button_reply", "button_reply": {"id": "cancel-button", "title": "Cancel"}}`. `context.id` is the "WhatsApp message ID of the message containing the button the WhatsApp user tapped". — [WhatsApp webhook reference: interactive](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/interactive)
- **WhatsApp `list_reply`.** It carries `list_reply.id`, `title` and `description`. Its example payload shows no `context` block. — [WhatsApp webhook reference: interactive](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/interactive)
- **WhatsApp user ids.** Use `user_id` / `from_user_id` (BSUID). `wa_id` and `from` are omitted when a user adopts a username and hides their phone number, so phone-number-only integrations may fail. — [WhatsApp webhook reference: interactive](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/interactive)
- **WhatsApp text message `context`.** The text reference documents `context` (from, id, referred_product) for the "Message business" product button, and a separate `context` for forwarded messages. — [WhatsApp webhook reference: text](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/text)
- **Telegram:** `Message.reply_to_message` is "For replies in the same chat and message thread, the original message". `ReplyParameters.message_id` identifies the message replied to. — [Telegram Bot API](https://core.telegram.org/bots/api)

### Inferences
- Priority order for attaching a WhatsApp inbound message to a pending item:
  1. Button or list reply id, which is fully deterministic if the id encodes the item reference. Wi already uses `oi:<ref>:<code>`.
  2. `context.id` of a quoted reply, mapped through the outbound wamid stored per pending item.
  3. Only then a classifier over the free text with the list of pending items.
- `context.id` on button replies also catches taps on stale buttons: a tap on an old message whose item is already resolved or expired.

### Gaps
- The fetched WhatsApp text reference did not show the generic quoted-reply `context` (a user swiping to reply to a business message). It is widely relied on in practice as `context.from` + `context.id`, but I could not quote it from the current docs page. Verify against the "context" section of the messages webhook reference.
- I did not obtain the Telegram ForceReply definition (`force_reply`, `input_field_placeholder`, `selective`) or the CallbackQuery `data` 1–64 byte limit from the fetched page (truncated). Both are from training knowledge and unverified here.
- I did not confirm the WhatsApp maximum length for button and row ids.

## Common pitfalls and published best practices

### Takeaway
Vendors converge on the same guidance: a valid answer to the pending question should beat a weak match to another intent. Free-text and confirmation steps should be locked or allow-listed against switching. Reprompts are bounded (around 2 by default) before escalating or defaulting. An interrupted task resumes only after an explicit "resume X?" offer. Ambiguity triggers a short clarify with a capped number of options.

### Cited Findings
- Answers hijacking topics is a known failure. Microsoft's remedy is to disable switching on that question. — [Copilot Studio: Ask a question](https://learn.microsoft.com/en-us/microsoft-copilot-studio/authoring-ask-a-question)
- Lex added a switch lock specifically so the bot "stays focused … even if the user's utterance matches another intent with higher confidence". — [AWS What's New, Apr 2025](https://aws.amazon.com/about-aws/whats-new/2025/04/amazon-lex-control-intent-switching-during-conversations)
- Bounded reprompts:
  - Copilot defaults to 2 repeats, then Escalate. — [Copilot Studio: Ask a question](https://learn.microsoft.com/en-us/microsoft-copilot-studio/authoring-ask-a-question)
  - Dialogflow CX allows numbered no-match and no-input handlers 1–6, then repeats the initial prompt, and can transition after N failures. — [Dialogflow CX handlers](https://docs.cloud.google.com/dialogflow/cx/docs/concept/handler)
- Rasa prompts tell the LLM to be conservative and clarify. Clarify options are capped at 3. Resume after a digression is asked, not assumed. — [Rasa patterns reference](https://rasa.com/docs/reference/primitives/patterns), [Rasa CALM prompt dataset](https://huggingface.co/datasets/rasa/command-generation-calm-demo-v1)
- Corrections to already-answered slots are a distinct case from new requests, and can be made to require confirmation. — [Rasa patterns reference](https://rasa.com/docs/reference/primitives/patterns)
- Topic-switch thresholds should be tuned by replaying valid answers at the question point and checking both intended and unintended switches. — [Copilot Studio: NLU+ thresholds](https://learn.microsoft.com/en-us/microsoft-copilot-studio/nlu-plus-confidence-threshold)

### Inferences
Design to copy for Wi, combining the patterns above:
1. Deterministic channel signals first (button id, `context.id`).
2. One fast structured-output LLM call. It sees every pending item (id, question, expected type, age) and returns typed commands, such as `resolve(item, value)`, `correct(item, value)`, `new_request`, `clarify([items])`, `cancel(item)`. Several commands per message are allowed, as in Rasa.
3. A per-item `switch_policy` (locked for Yes/No confirmations, allow-list for free text), like Lex and Copilot.
4. Bounded reprompts per item (2), then park or drop.
5. After a digression, an explicit "still want to finish X?" offer, like Rasa's continue_interrupted.
6. When several items match, clarify with at most 3 options.

### Gaps
- I found no published head-to-head accuracy numbers (any vendor) for "answer vs new request" classification.
- Botpress, Voiceflow and Alexa specifics were not covered, as noted above.
