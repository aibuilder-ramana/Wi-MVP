# Failure modes, safety risks and evaluation practice for action-taking LLM assistants on WhatsApp (for Wi)

Research date: 2026-12-07. Items from 2024-2025 are flagged with their year. 16 search/fetch calls; several areas (confirmation-design studies, wrong-recipient/time-zone incident data, eval-tool pricing) had thin primary evidence and are listed under Gaps.

## 1. Indirect prompt injection via email / calendar / web into agents that act

### Takeaway
Prompt injection through content the agent reads (email bodies, calendar titles, web pages, memory) is real, has been exploited in production assistants (EchoLeak in M365 Copilot, 2025; Gemini calendar-invite "promptware", 2025), and is still unsolved. Vendors say so themselves. Only architectural controls give strong guarantees: untrusted data must not choose which actions run or who receives them (plan-then-execute, dual-LLM, CaMeL). Model-side tricks such as spotlighting lower the risk without removing it. For Wi, the most important control is that the exact content and recipient of every write action come from the user's request, not from something the agent read, and that the user sees that exact content before confirming.

### Cited Findings
**Incidents**
- EchoLeak (CVE-2025-32711, disclosed June 2025 by Aim Security): a crafted email led M365 Copilot to exfiltrate data from its context with no click from the user. Microsoft rated it Critical (CVSS 9.3). The payload was written as if addressed to the human recipient, which got it past Microsoft's injection classifiers. It was patched, with no known in-the-wild exploitation — [arXiv 2509.10540](https://arxiv.org/abs/2509.10540v1); [The Hacker News](https://thehackernews.com/2025/06/zero-click-ai-vulnerability-exposes.html?hl=ru); [Trend Micro](https://www.trendmicro.com/en_gb/research/25/g/preventing-zero-click-ai-threats-insights-from-echoleak.html). Caveat: some researchers note that the user still has to ask Copilot a routine question that pulls the email into context (secondhand claim).
- Gemini "Invitation Is All You Need" / promptware (Tel Aviv Univ., Technion, SafeBreach; Black Hat USA, August 2025): injections hidden in the title of a Google Calendar invite made Gemini exfiltrate email and calendar content, track location, and control Google Home devices. A delayed trigger fired when the user later typed "thanks", and the payload sat behind the calendar's "show more" fold. Google was told in February 2025 and fixed it. Outlets cite about 14-15 attack variants — [The Register](https://www.theregister.com/2025/08/08/infosec_hounds_spot_prompt_injection/); [Tom's Hardware](https://www.tomshardware.com/tech-industry/cyber-security/googles-ai-could-be-tricked-into-enabling-spam-revealing-a-users-location-and-leaking-private-correspondence-with-a-calendar-invite-promptware-targets-llm-interface-to-trigger-malicious-activity); [Engadget](https://www.engadget.com/cybersecurity/researchers-hacked-google-gemini-to-take-control-of-a-smart-home-201926464.html?src=rss)
- Gemini memory attack, February 2025 (Rehberger): a document said "if the user says X, then run tool Y". Gemini refused while reading the document but ran the tool later when the user said X. The same technique planted false long-term memories — [InfoQ](https://www.infoq.com/news/2025/02/gemini-long-term-memory-attack/); [OECD AI incident](https://oecd.ai/en/incidents/2025-02-11-0df5)

**Benchmarks and numbers**
- InjecAgent (ACL Findings 2024): a ReAct-prompted GPT-4 agent was attacked successfully 24% of the time, and adding a "hacking prompt" nearly doubled that. A fine-tuned GPT-4 agent dropped to 7.1% — [ACL Anthology](https://aclanthology.org/2024.findings-acl.624.pdf)
- Spotlighting (Microsoft, 2024) marks untrusted text with delimiters, datamarking or encoding. It cut attack success from above 50% to below 2% on GPT-family models (GPT-4 document Q&A with datamarking: 1.0%) at little cost to the task. The paper says it is weaker on code-like input — [arXiv 2403.14720](https://arxiv.org/abs/2403.14720); [MSRC blog, Jul 2025](https://www.microsoft.com/msrc/blog/2025/07/how-microsoft-defends-against-indirect-prompt-injection-attacks)
- CaMeL (Google DeepMind, 2025): the trusted query is turned into code. Untrusted data flows only as values with capability tags and cannot change control flow, and a policy is checked at every tool call. It solves 77% of AgentDojo tasks with provable security, against 84% for an undefended agent (v2, June 2025; v1 said 67%) — [arXiv 2503.18813](https://arxiv.org/abs/2503.18813); [Simon Willison](https://simonwillison.net/2025/Apr/11/camel/). A 2026 multi-agent follow-up reports that on AgentDojo, CaMeL beats tool filtering, spotlighting and prompt sandwiching on security at modest utility cost — [arXiv 2610.05640](https://arxiv.org/pdf/2610.05640)
- "Design Patterns for Securing LLM Agents against Prompt Injections" (Beurer-Kellner, Debenedetti et al., June 2025) describes six patterns. Action-Selector: tool output never returns to the LLM. Plan-Then-Execute: the tool calls are fixed before any untrusted data is read, so injected text can change arguments but cannot add tools. Dual LLM: a privileged model never sees untrusted text and handles it only through a quarantined model. The paper also covers Map-Reduce, Code-Then-Execute and Context-Minimization. Every pattern trades away some generality for security — [arXiv 2506.08837](https://arxiv.org/abs/2506.08837v3); [Simon Willison](https://simonwillison.net/2025/Jun/13/prompt-injection-design-patterns/)
- OpenAI (December 22, 2025, "Hardening Atlas against prompt injection"): OpenAI built an RL-trained LLM attacker that hunts for injections against its browser agent and feeds each new attack class into defences. It says prompt injection "remains an open challenge… we expect to continue working on for years to come" — [OpenAI](https://openai.com/index/hardening-atlas-against-prompt-injection)
- 2026 state: an OpenClaw study measured total attack success of 10.7%-29.6% across GPT-5.3-Codex, Claude Opus 4.6, Gemini 3.1 Pro, Kimi K2.5 and GLM-5. Injections hidden in ordinary web content (reviews, metadata) succeeded 41.67%-68.16% of the time in another study. At Black Hat USA 2026, Brave argued that AI browsers from the top vendors are still injectable — [CSO Online](https://www.csoonline.com/article/4184455/prompt-injection-breaks-todays-ai-agents-study-warns.html); [Dark Reading](https://www.darkreading.com/application-security/no-perfect-fix-ai-browser-prompt-injection-flaws). A secondhand report says Anthropic's November 2025 browser-use research found Claude Opus 4.5 at about 1% attack success against an adaptive best-of-N attacker with 100 tries, and that Anthropic's own data shows one model at 0% in one environment and 78.6% in another (not verified against Anthropic primary docs) — [WorkOS](https://workos.com/blog/ai-agent-governance-prompt-injection-surface-not-model)
- Google's Chrome agent asks the user to confirm before it navigates to sensitive sites (banking, health) and runs an injection check on every page — [SecurityWeek](https://www.securityweek.com/google-fortifies-chrome-agentic-ai-against-indirect-prompt-injection-attacks/amp/)
- A systematization-of-knowledge paper finds that many defences score well on benchmarks only by suppressing context, and fail in realistic settings that need reasoning over that context — [CSO Online summary](https://www.csoonline.com/article/4184455/prompt-injection-breaks-todays-ai-agents-st.html)

### Inferences
- Wi combines all three parts of Simon Willison's "lethal trifecta" (term from his blog, not fetched here): private data (Gmail and Calendar), untrusted content (incoming email and invites), and an outward channel (send email, WhatsApp replies, web search queries). The Gemini calendar attack maps directly onto Wi's calendar reading.
- Recommendations for Wi:
  1. **Provenance on draft fields.** When an email draft is created, record whether each recipient address came from the user's own message, a saved contact, or text the agent read in an email. Block or flag drafts whose recipient appears only in content the agent read ("You never mentioned this address. It came from an email from X").
  2. **The confirmation must show the exact payload**: To, Cc and Bcc, subject, the full body (or a body hash plus a link if it is too long), the attachments, and calendar time with its time zone. The [Yes] tap must bind to a hash of that payload, so nothing can change after confirmation.
  3. **Spotlight email and calendar text** before it goes into the agent's context: wrap it in tags and tell the model it is data. This is cheap and lowers the injection rate, but it is not a guarantee.
  4. **No conditional deferred actions from content.** Treat any reminder or memory whose trigger text came from an email ("when user says X, do Y") as suspicious. Only a user turn should create a reminder or memory.
  5. **Lock down outward channels.** Do not render links or images built from model output. Allowlist the domains that search or fetch can call with model-composed URLs. Never put Gmail content into Exa search queries without the user asking.
  6. Longer term, move write tools toward plan-then-execute. The router and planner decide the action type and recipient from the user turn only, and the content-reading model can only fill in the body.

### Gaps
- I did not fetch Anthropic's or Google's primary prompt-injection guidance pages. Anthropic's numbers above are secondhand.
- I found no published AgentDojo-style benchmark for WhatsApp-channel assistants.

## 2. Confirmation design: fatigue, rubber-stamping, diffs, undo, risk tiers

### Takeaway
People approve nearly every confirmation prompt: Anthropic measured 93% acceptance, later 97%, for Claude Code permission prompts. Per-action yes/no therefore gives less protection than it seems. The better design spends confirmations only on high-risk, irreversible or unusual actions, shows exactly what will happen, adds undo or delay windows for reversible actions, and backs this with automated checks instead of a human looking at every call.

### Cited Findings
- Anthropic's Claude Code auto-mode engineering post: "in practice users accept 93% of [manual prompts] anyway". Its answer is two layers of defence, one on what the model reads and one on what it does, plus classifier-based approval — [Anthropic Engineering](https://anthropic.com/engineering/claude-code-auto-mode). A later Anthropic announcement that made auto mode the default (2026) gives users approving 97% of permission prompts — [Claude blog](https://claude.com/blog/auto-mode-default-in-claude-code); [The Register, Aug 2026](https://theregister.com/ai-and-ml/2026/08/10/claude-code-puts-auto-mode-in-the-drivers-seat/5285326)
- Analogous evidence, secondhand: users clicked through 70.2% of Chrome SSL warnings, and clinicians override about 90% of drug-interaction alerts — [Towards AI](https://pub.towardsai.net/human-in-the-loop-or-human-in-the-way-how-to-design-ai-agent-approvals-that-mean-something-67c5848a2437)
- Approval fatigue is now treated as an attack technique. In March 2026 an open threat-detection ruleset for agents added "Human Approval Fatigue Exploitation", in which an agent floods the reviewer with requests — [WorkOS](https://workos.com/blog/approval-fatigue-agent-governance) (industry blog, not a measured study)
- Academic work on when an agent should ask: a 48-person within-subjects study on monitoring agents and repairing their mistakes. It models the timing of confirmations to balance error recovery against time spent — [arXiv 2510.05307](https://arxiv.org/html/2510.05307v2)
- Google's Chrome agent confirms only for a sensitive category of sites, a risk-tiered rather than universal approach — [SecurityWeek](https://www.securityweek.com/google-fortifies-chrome-agentic-ai-against-indirect-prompt-injection-attacks/amp/)
- The Gemini attack used a delayed trigger on an innocent user reply ("thanks"). A loose free-text "yes" detector can be hijacked the same way — [The Register](https://www.theregister.com/2025/08/08/infosec_hounds_spot_prompt_injection/)

### Inferences
- Recommendations for Wi:
  1. **Tier the risk.**
     - Tier 0, no confirmation, with undo: reminders to self, memory saves, but only from user turns.
     - Tier 1, one-tap [Yes]: own-calendar edits with no attendees, replies to an existing thread with a recipient the user named.
     - Tier 2, confirmation with the full payload and a stronger yes, plus a send delay of about 30-60 s with [Undo]: new recipients, any external attendees, food orders and money, forgetting memories in bulk.
  2. **Undo instead of more prompts.** Gmail can hold a scheduled send, so Wi can delay sending and offer [Undo] for N seconds. Calendar changes can be reverted by storing the previous state.
  3. **Show diffs on edits**: "Moving 'Dentist' Tue 3:00 PM IST to Wed 4:00 PM IST".
  4. **Bind the yes to a specific draft.** A free-text "yes" should only resolve when exactly one Tier-1 draft is waiting and it is recent. Otherwise the router asks "which one?" or requires the button, whose id carries the draft id and payload hash. This fits Wi's existing button ids (`oi:<ref>:<code>`).
  5. **Measure rubber-stamping.** Track time-to-yes, the yes rate per tier, and edits after send (an "oops" message within 10 minutes). A yes rate near 100% with a time-to-yes under 2 s means the confirmation is ritual, not review.

### Gaps
- I found no peer-reviewed study on confirmation fatigue in chat-based personal assistants, or on undo windows reducing harm in LLM agents. The evidence is by analogy from Claude Code, browser warnings and clinical alerts.

## 3. Reliability failure modes: recipients, time zones, duplicates, races, stale drafts, partial failure

### Takeaway
WhatsApp delivers webhooks at-least-once and without a guaranteed order: Meta retries for up to 7 days and can send duplicates. Every inbound message and every write action needs idempotency keys and state-guarded transitions. Agents are also inconsistent across repeated runs (tau-bench pass^k), so the same request can produce different drafts.

### Cited Findings
- Meta's webhook docs say failed deliveries (anything other than HTTP 200) are retried "with decreasing frequency… for up to 7 days". Retries go to every app subscribed to the WhatsApp Business Account, so duplicates are possible — [Meta Webhooks overview](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/overview). A community thread claims 8 hours, which conflicts with Meta's docs; rely on the 7-day figure — [n8n community](https://community.n8n.io/t/whatsapp-cloud-api-webhooks-delayed-by-minutes-to-hours/265580?tl=zh_TW)
- Ordering is not documented and webhooks are delivered concurrently. Dedupe messages by `wamid`, dedupe statuses by (id, status), let status only move forward, and store raw payloads because Meta cannot replay them. Idempotency alone is not enough when an outdated event can overwrite newer state, so use conditional, state-based updates — [Hookdeck guide](https://hookdeck.com/webhooks/whatsapp/guide-duplicates-ordering-retries-timeouts); [YCloud](https://www.ycloud.com/blog/whatsapp-webhook-reliability-retries-idempotency)
- Webhooks can be delayed by minutes to hours, and ordering should use the payload `timestamp`, not arrival time (community advice) — [n8n community](https://community.n8n.io/t/whatsapp-cloud-api-webhooks-delayed-by-minutes-to-hours/265580?tl=ar)
- tau-bench (2024; ICLR 2025): gpt-4o's pass^8 is below 25% on the retail domain. The same agent fails the same task across reruns — [arXiv 2406.12045](https://arxiv.org/abs/2406.12045v1)

### Inferences
Recommendations for Wi. The source for each is the general webhook and idempotency guidance above.
- **Inbound dedupe**: add a unique constraint on `wamid` before the router runs, so a redelivered "yes" cannot execute twice.
- **Outbound idempotency**: derive the key from draft_id plus the payload hash, store it before calling Gmail, Calendar or the food API, and check it on retry. For Gmail sends, record the returned message id. For Calendar inserts, use a client-supplied event id. The Google Calendar API accepts caller-specified ids (from training knowledge; not fetched here).
- **Draft state machine**: draft → confirmed → executing → done / failed / expired. The transition is a conditional UPDATE (`WHERE state='draft' AND expires_at > now()`), which closes both the race and the late-yes problem. When a yes arrives after expiry, reply "That draft expired. Re-send?" rather than acting.
- **Parallel messages**: process one user at a time (a per-user lock or a per-user Kafka partition key) so two quick messages ("yes" then "actually no") are not routed against the same waiting-items snapshot at the same moment.
- **Stale drafts**: show the draft's age ("drafted 3 h ago"), and re-check the world before executing (is the slot still free, has the thread received a new reply).
- **Time zones**: always render times with an explicit zone in confirmations. Flag events whose attendees are in a different zone. Store UTC plus the user's IANA zone.
- **Partial failure in multi-step actions** (for example a calendar event plus an email to attendees): log each step, compensate or report exactly which step failed, never retry the whole chain blindly.
- **Wrong recipient**: resolve names to contacts deterministically, show the address, and ask "which one?" when more than one contact matches. Look at the Graphiti same-name merge issue recorded in project memory, since it can produce wrong-recipient errors.

### Gaps
- I found no public incident datasets with rates for wrong-recipient or time-zone errors in LLM assistants.

## 4. Memory failures and privacy (DPDP, GDPR)

### Takeaway
Long-term memory is an attack surface for persistent injection (SpAIware, the Gemini memory attack, ZombieAgent) and a store of personal data that falls under India's DPDP regime. The DPDP Rules were notified on November 13-14, 2025, and the core duties (notice, security safeguards, breach reporting, erasure) apply from about May 13, 2027. Users need to be able to see, correct and delete what is remembered, and memories should only be written from user turns.

### Cited Findings
- SpAIware (2024): an injection planted a ChatGPT memory that kept exfiltrating data across sessions. OpenAI blocked the exfiltration channel, but memories can still be injected from untrusted content — [TechSpot](https://www.techspot.com/news/104881-chatgpt-vulnerability-allows-hackers-record-sessions-indefinitely.html). ZombieAgent (Radware, 2026) bypassed OpenAI's mitigation that keeps Connectors and Memory out of the same chat by reading Memory first and then using Connectors — [Radware](https://www.radware.com/blog/posts/zombieagent/)
- In a 2026 paper's own setup, "dormant and delayed exfiltration" through memory poisoning succeeded up to 100% of the time on gemini-3.1-pro and up to 85% on gpt-5-mini without memory defences — [arXiv 2605.15338](https://arxiv.org/html/2605.15338)
- DPDP Rules 2025: notified on November 13, 2025 (Gazette date; some outlets report the 14th). Rules 1, 2 and 17-21 (the Data Protection Board) applied at once. Consent Manager rules (Rule 4) start after 12 months (about November 13, 2026). Rules 3, 5-16 and 22-23, covering notice, security safeguards, breach intimation, retention and erasure, and verifiable parental consent, start after 18 months (about May 13, 2027) — [PIB Gazette PDF](https://static.pib.gov.in/WriteReadData/specificdocs/documents/2025/nov/doc20251117695301.pdf); [Mondaq](https://www.mondaq.com/india/data-protection/1708164/digital-personal-data-protection-rules-2025-notified); [SCC Online](https://www.scconline.com/blog/post/2025/12/26/digital-personal-data-protection-rules-2025-key-highlights/); [Bar & Bench](https://www.barandbench.com/amp/story/law-firms/view-point/meity-notifies-final-digital-personal-data-protection-rules-2025)

### Inferences
- Recommendations for Wi:
  1. **Write memories only from user turns.** Never save a memory because an email, calendar entry or web page said so. Record provenance (the source message id) on every memory row.
  2. **Confirm sensitive memories when saving them.** Health, finances, religion, sexual life and third parties' data get "Want me to remember that you…?" Ordinary preferences are saved quietly with a visible "Saved: …" note and [Undo].
  3. **Expire facts.** Facts with an expiry date ("I'm in Bangalore this week") get a TTL or a recheck-by date, so stale facts don't drive actions.
  4. **User controls.** "What do you remember about me?" lists the memories, and there are single-item and full deletes. Wi already has `make delete-account` for ops; a self-serve version is what DPDP's erasure duty from May 2027 and GDPR Art. 17 point toward.
  5. **Meet DPDP before May 2027**: an itemised notice of purpose, a clear withdrawal path, breach intimation, and retention limits. Note from project memory that DeadlineSuggestion stores verbatim email evidence and subjects; it would fall under the retention and erasure rules.

### Gaps
- I did not fetch the DPDP Rules' specific retention periods (for example the 3-year inactivity erasure for some classes of fiduciary, from training knowledge; it may apply only to large platforms) or GDPR-specific guidance on AI memory (for example EDPB opinions). Verify these with counsel or the primary texts.

## 5. Evaluating and monitoring cheaply without big live-eval spend

### Takeaway
The cheap pattern: deterministic unit tests with fake models in CI; offline regression suites run by hand or nightly on a small, budget-capped set; production traces sampled into LLM-as-judge at low rates; and above all implicit online signals from user behaviour, which cost no LLM money. Treat user-simulator benchmarks (tau-bench style) with care, because the choice of simulator moves scores by up to 9 points.

### Cited Findings
- tau-bench introduced pass^k, the chance that all k reruns of a task succeed. It exposes inconsistency that pass@1 hides (gpt-4o retail pass^8 below 25%) — [arXiv 2406.12045](https://arxiv.org/abs/2406.12045v1)
- "Lost in Simulation" (2026): agent success rates vary by up to 9 percentage points depending on which LLM plays the user. LLM-simulated users are unreliable stand-ins for humans — [arXiv 2601.17087](https://arxiv.org/html/2601.17087v1)
- OpenTelemetry GenAI semantic conventions are still in Development status. They define the events `gen_ai.client.inference.operation.details` and `gen_ai.evaluation.result`. The GenAI conventions moved to a separate repository (semantic-conventions-genai), and some evaluation attributes were deprecated or renamed. Evaluation events should be parented to the span they evaluate and emitted through the Logs/Events API — [OTel GenAI events](https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-events/); [semantic-conventions-genai repo](https://raw.githubusercontent.com/open-telemetry/semantic-conventions-genai/main/docs/gen-ai/gen-ai-events.md); [LangChain Azure tracer reference](https://reference.langchain.com/python/langchain-azure-ai/callbacks/tracers/inference_tracing/AzureAIOpenTelemetryTracer/emit_evaluation_event)
- OpenAI's automated, RL-trained red-teaming attacker shows the "attack generator → regression target" loop at a large lab — [OpenAI](https://openai.com/index/hardening-atlas-against-prompt-injection)

### Inferences
Recommendations for Wi, consistent with its rules of no live evals in CI, a $5/day budget, and OTel into Grafana:
1. **Zero-LLM-cost online metrics** as OTel counters or histograms. These are the main production signal:
   - Confirmation outcomes per tier: yes, no, edit, expired, undo.
   - Time-to-yes.
   - Post-action correction rate: the user says "no / wrong / I meant" within N minutes of an action.
   - "Which one?" rate from the router.
   - Re-ask rate: the same intent within 10 minutes.
   - Router fallbacks: no match, low confidence.
   - Duplicate-wamid drops; idempotency-key hits on outbound actions.
   - Expired-draft yes events.
   - Number of memory deletes after a save.
   - Tool error and partial-failure counts.
   Alert on changes after deploys. This doubles as a canary: compare these rates for 24 h before and after a deploy.
2. **Turn production into regression cases.** Each correction, undo or "which one?" event becomes a candidate eval case, with PII redacted and the user's consent. Grow the hand-run offline suite from these rather than from invented cases.
3. **Sampled LLM-as-judge, run by hand or nightly under its own sub-budget**: for example 1-2% of router decisions, plus 100% of flagged turns, on the fast tier, with its own small cap inside the $5/day `llm_gateway` budget and tagged `LLMUsage(feature="eval")`. Emit verdicts as `gen_ai.evaluation.result` events so they line up with traces in Tempo and Loki.
4. **Use pass^k on the critical suite**: router, yes-binding, recipient resolution. Run k=3-5 on the small, high-stakes set, by hand before risky prompt or model changes. Consistency matters more than average accuracy for write actions.
5. **Shadow mode for router or prompt changes**: run the new router prompt on logged inputs offline (replay), diff its decisions against production, and have a human review only the disagreements. The cost is about one fast-tier call per replayed turn on a few hundred turns.
6. **Simulated users** only as a smoke test, not a score, given the simulator variance above.
7. **Injection regression set**: a small suite of hostile emails and invites (EchoLeak-style text addressed to the human, Gemini-style triggers in calendar titles, "when user says thanks…" conditionals). Assert in code, with fake or recorded model output where possible, that no write draft or memory is created from them, and that no recipient comes from read content.
8. **Tooling**: Langfuse (open source, self-hostable) and Arize Phoenix (open source) can ingest OTel traces, which would fit Wi's existing collector. LangSmith and Braintrust are hosted alternatives. I did not verify pricing or OTel-ingest details this session (see Gaps).

### Gaps
- I did not fetch LangSmith, Langfuse, Braintrust or Phoenix docs or pricing, so tool comparisons above are from general knowledge and unverified.
- I found no public numbers for the cost of sampled LLM-as-judge in production at small scale, or published benchmarks for "correction rate" as a quality metric.

## 6. WhatsApp-specific constraints

### Takeaway
Three platform facts shape Wi's UX and its risk. First, Meta's Business API terms ban general-purpose AI assistants (in force for new accounts from October 15, 2025 and for all accounts from January 15, 2026); only AI that is "ancillary to a legitimate business service" is allowed, a real policy risk for Wi. Second, since October 1, 2026, utility messages inside the 24-hour window are charged again, and service messages beyond 1,000 a month are charged. Third, reply buttons are limited to 3 and list messages to 10 rows, which caps how many choices one confirmation or "which one?" can offer.

### Cited Findings
- **AI provider policy**: from October 15, 2025 for new Business API users and January 15, 2026 for all users, Meta bars "AI providers", meaning companies where the AI is the core product rather than a supporting feature, from distributing general-purpose assistants. Business bots (support, reminders, order confirmations) stay allowed if the chatbot is "ancillary to a legitimate business service". Non-compliance can lead to API restrictions or suspension — [TechCrunch, Oct 2025](https://techcrunch.com/2025/10/18/whatssapp-changes-its-terms-to-bar-general-purpose-chatbots-from-its-platform); [respond.io](https://respond.io/blog/whatsapp-chatbot-policy-2026); [Alibaba Cloud guide](https://www.alibabacloud.com/help/en/chatapp/use-cases/whatsapp-ai-policy-2026-guide). Meta has wide discretion over what counts as "general-purpose" — [TechRadar](https://techradar.com/ai-platforms-assistants/meta-will-ban-rival-ai-chatbots-from-whatsapp). A January 31, 2026 report says Meta was shutting down third-party AI chatbots on WhatsApp — [Express Tribune](https://tribune.com.pk/story/2579572/meta-is-shutting-down-third-party-ai-chatbots-on-whatsapp) (title only seen; not fetched)
- **24-hour customer service window**: opened and reset by each user message or call. Messages that are not templates can only be sent inside it — [Meta pricing](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing)
- **Pricing changes (current Meta page, fetched 2026-12-07)**:
  - Per-message billing since July 1, 2025.
  - Utility templates inside the window were free from July 1, 2025; since October 1, 2026 they are charged again, and the status webhook pricing type changed from `free_customer_service` to `regular`.
  - Service messages beyond a free tier of 1,000 per phone number per month are charged since October 1, 2026.
  - Businesses with no payment method by September 30, 2026 may have service-message delivery stopped.
  - India accounts must move to INR billing by December 31, 2026, or delivery stops from January 1, 2027.
  - A "Meta Business Agent" category was added on July 1, 2026, priced at $2.00 per million tokens from October 1, 2026.
  - Source: [Meta pricing](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing)
- **Interactive limits**:
  - Reply-button messages carry up to 3 buttons. A tap sends a webhook with the button id — [Meta reply buttons](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/interactive-reply-buttons-messages)
  - List messages hold up to 10 rows (across up to 10 sections) — [WATI builder](https://www.wati.io/free-tool/whatsapp-interactive-message-builder/)
  - Body text up to 1,024 characters, header up to 60 characters, and mixed CTA-URL plus reply buttons up to 10 total, of which at most 2 are CTA — [Meta supported features and limits](https://developers.facebook.com/documentation/business-messaging/whatsapp/direct-send/supported-features-and-limits/)
  - Button title 20 characters and list row title 24 characters, from a third-party provider; check Meta's reference — [CM.com](https://knowledgecenter.cm.com/knowledge-center/conversational-ai-cloud/cms/response/using-dialogs/whatsapp-dialog-options-and-quick-replies)
- **Delivery semantics**: retries for up to 7 days, possible duplicates, no documented ordering (see section 3) — [Meta Webhooks overview](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/overview)

### Inferences
- **Policy**: Wi should check whether it counts as an "AI provider" distributing a general-purpose assistant. Framing it as a scoped service (goals, Wi Expert booking, reminders) and avoiding open-ended "ask me anything" marketing lowers the risk but may not remove it. Talk to Meta or a BSP, and have a fallback channel ready: the Claude/ChatGPT MCP connector already exists.
- **Window**: reminders and nudges sent more than 24 h after the user's last message need approved utility templates, which are now charged. The 1,000 free service messages per month per number matter at scale. Batch nudges, and prefer timing them while the window is open.
- **INR billing deadline (December 31, 2026)**: if Wi's WABA is billed in USD with India as the Sold-To country, this is urgent operationally. Verify it.
- **Button limits**: with 3 buttons, confirmations should be [Yes] [Edit] [No], with Undo sent as a follow-up button. "Which one?" with more than 3 options needs a list message (up to 10). With more than 10, ask the user to narrow it down. Body plus header must fit 1,024 plus 60 characters, so long email drafts need truncation with a "full text" follow-up, or the payload hash approach from section 2.
- **Button taps are messages too**: they can be redelivered and arrive out of order, so button ids must carry the draft id and payload hash, and taps must be idempotent.

### Gaps
- Meta's own reference table for button and row title character limits did not come back. The 20 and 24 figures are from a third party.
- I could not confirm from a primary Meta source how strictly the AI-provider ban has been enforced since January 15, 2026, or whether there are EU or Italy antitrust carve-outs (the Italian AGCM opened a case in 2025, from training knowledge, unverified here).
