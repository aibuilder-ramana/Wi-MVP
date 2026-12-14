# Consumer AI assistants: multi-turn tasks, confirmations, reminders, memory (as of Dec 2026)

Scope note: about 20 searches and fetches. Primary sources (help centres, official blogs, developer docs) are marked [primary]. Vendor marketing is marked [marketing]. Press and user reports are marked [independent]. Dates are given where the material is older than 2026.

## 1. How the big assistants confirm write actions, offer undo, and handle interrupted or multi-answer replies

### Takeaway
Every major product gates "real-world consequence" actions (send, buy, delete, submit a form) behind an explicit per-action approval, usually an on-screen control rather than a typed or spoken "yes". Undo is close to nonexistent in agent products: the fallback is "go fix it in the underlying app". No product publicly documents how it handles one reply that answers several pending items, or a reply that answers an earlier question after an interruption. Wi's reply router is ahead of anything documented here.

### Cited Findings
**OpenAI / ChatGPT**
- ChatGPT agent mode "is no longer available". Multi-step tasks now go to "Work". Members can "approve important actions", and connected-app "approval requirements continue to apply". In voice sessions an action needing approval must be approved or declined "using the on-screen controls", because "Spoken approval is not supported." [primary] — [OpenAI Help: ChatGPT agent / Work](https://help.openai.com/en/articles/11752874-chatgpt-agent)
- In Work you can "answer questions" and "change direction" mid-task. If you end a voice call while a task is running, "Work can continue it in text". [primary] — [OpenAI Help](https://help.openai.com/en/articles/11752874-chatgpt-agent)
- At the 2025 agent launch, OpenAI said it would ask permission before actions with real-world consequences, such as a purchase or sending an email. Safeguards included "watch mode" (the user must supervise on certain sites) and prompt-injection monitoring. (2025, superseded by Work) — [search summary of OpenAI help / Yahoo Tech](https://tech.yahoo.com/ai/articles/openais-agent-problem-does-anything-114548142.html)

**Google Gemini**
- Gemini Agent is designed to "always ask for your review and confirmation before it completes certain actions". The sensitive list covers sending communications, deleting data, sharing sensitive info, purchases, financial transactions and submitting web forms. Even with "Always allow", it still pauses before sharing sensitive info, and "very sensitive actions require your permission each time." [primary] — [Google Help: Gemini Agent](https://support.google.com/gemini/answer/16596215)
- On decline: "If you deny an action in a task thread, Gemini stops and doesn't try another way to complete it." [primary] — [same](https://support.google.com/gemini/answer/16596215)
- Mid-task steering: type extra instructions and Gemini "updates its work without losing progress". Stop cancels the task. [primary] — [same](https://support.google.com/gemini/answer/16596215)
- No general undo. For Workspace actions, the user clicks the link in Gemini's confirmation and makes changes in that app. Bulk actions on Google Tasks can run without confirmation. [primary] — [same](https://support.google.com/gemini/answer/16596215)
- Scheduled tasks: "If a schedule runs when you are offline, you may not be able to stop Gemini from completing an unintended action". Google recommends avoiding sensitive scheduled tasks. [primary] — [same](https://support.google.com/gemini/answer/16596215)

**Apple (Siri / App Intents)**
- `requestConfirmation` is meant to be called before "potentially destructive or unsafe work". It shows a confirm/cancel prompt, returns if the user confirms, and throws if they cancel. Overloads can embed a SwiftUI view or snippet, so the prompt shows a preview of what will happen. [primary] — [Apple docs: requestConfirmation](https://developer.apple.com/documentation/appintents/appintent/requestconfirmation(conditions:actionname:dialog:showdialogasprompt:content:).md)
- Siri may confirm intents with side effects, such as deletions, automatically when apps adopt App Schemas. [primary, via search summary] — [Apple docs: App Intents](https://developer.apple.com/documentation/appintents/app-intents.md)
- A developer forum thread reports trouble with `requestConfirmation` when the intent is invoked via Siri. [independent/dev] — [Apple Dev Forums 767140](https://developer.apple.com/forums/thread/767140)

**Amazon Alexa (design guidance)**
- Alexa Haus defines three confirmation types:
  - **Explicit:** "requires customers' verbal approval to continue… adds an additional step… but protects against high-consequence failures". Example: reading back an order total before placing it.
  - **Implicit:** restates the value without asking, so the user can interrupt to correct. Use it when errors are unlikely and low-cost. Example: "You're leaving June ninth", then the next question.
  - **Contextual:** the next response implies understanding.
  [primary] — [Alexa Haus: Dialog design](https://developer.amazon.com/en-US/alexa/alexa-haus/dialogs-for-ac); [Alexa Haus: Be trustworthy](https://developer.amazon.com/en-US/alexa/alexa-haus/design-principles/be-trustworthy)

**Gmail undo send (the canonical undo window)**
- Undo Send's "Send cancellation period" can be 5, 10, 20 or 30 seconds; the default is 5. [primary] — [Gmail Help](https://support.google.com/mail/answer/2645922?hl=en); [Google blog](https://blog.google/products/gmail/how-to-unsend-email-gmail/)

**Startups on messaging**
- Lindy: most actions with "side effects" (sending emails, updating records, creating events) have an "Ask for Confirmation" toggle. The agent runs up to that step, then waits for approval from the task menu or an approval email. Email drafts can be edited, approved or deleted before sending. [primary] — [Lindy docs: human-in-the-loop](https://docs.lindy.ai/testing/human-in-the-loop.md); [Lindy iMessage/SMS](https://docs.lindy.ai/features/imessage-sms)
- Lindy: third-party reviews say nothing sends by default without approval, replies land in the drafts folder, and per-step toggles can be loosened "as trust builds". [independent but competitor blog] — [UseCarly Lindy review](https://www.usecarly.com/blog/lindy-ai-review/)
- Poke (Interaction Co.): runs over iMessage, SMS or WhatsApp. It sees iMessage reactions, understands voice notes and is proactive ("checks in and surfaces what needs you"). No public documentation of its approval model was found. A competitor blog says it "texts you rather than emailing other people on its own". [independent] — [Product Hunt week-with-Poke review](https://www.producthunt.com/p/general/a-week-with-poke-review-a-promising-start-for-a-proactive-ai-assistant); [UseCarly Lindy vs Poke (competitor)](https://www.usecarly.com/blog/lindy-vs-poke/)

### Inferences
- The industry norm matches Wi: explicit approval for send, buy, delete and form-submit. Gemini adds two rules Wi could copy:
  - "Never ask for this one again" can't apply to the most sensitive class.
  - After a decline, stop; don't look for another route.
- Approval is a button or on-screen control, never a spoken or free-text yes (OpenAI explicitly rejects spoken approval). Wi's [Yes][No] buttons with item ids follow the strongest pattern. Wi also accepts a typed "yes" via the router, which is more permissive than OpenAI. That is acceptable only because Wi validates the item id and asks "which one?" when in doubt.
- Undo is a gap across the industry. A short send delay with a [Cancel] button after "yes" on email (Gmail-style, 5–30 s) would be a differentiator. It is cheap to build because Wi already holds the draft.
- Apple's "confirmation shows a preview snippet" maps to Wi showing the full draft (recipient, subject, body, time) in the confirmation message.
- Alexa's implicit confirmation suits Wi's low-risk steps. Example: "Reminder set for Tue 9 AM [Change]" rather than asking first. Confirmation fatigue is a known cost.
- Scheduled or background actions that write are treated as risky (Gemini warns against them). Wi should keep reminders and nudges as notifications only, with no unattended writes.

### Gaps
- No product documentation describes how a reply that answers several pending prompts is handled, or how an answer to an earlier question is resolved after an interruption. This seems to be undocumented, internal behaviour. Search found nothing.
- Meta AI on WhatsApp: no documentation found on write-action confirmations or reminders.
- Alexa+ consumer confirmation behaviour for purchases in 2026 was not found beyond design-guide material.
- Apple HIG Siri page text was not retrieved.

## 2. Reminders, scheduled tasks and proactive nudges

### Takeaway
Scheduled AI tasks are now standard (ChatGPT Tasks/Work, Gemini scheduled actions and Gemini Spark, Alexa+), but the dominant complaints are time zone and relative-time errors and reminders that arrive late or not at all. Google locks schedules to the time zone they were created in. Alexa+ re-nags until the user marks a reminder done.

### Cited Findings
- Gemini schedules: they run in the cloud, and run times are "approximate", so high traffic may delay them. Time-based schedules "keep their original time when you travel"; the user must ask Gemini to "edit the schedule based on my new timezone". The cap is 50 active schedules (Pro/Ultra) or 10 (Plus/free). Gmail "monitors" trigger on emails matching a filter, and monitors aren't suited to time-critical tasks. [primary] — [Google Help: Gemini schedules](https://support.google.com/gemini/answer/17094710?hl=en)
- Earlier Gemini scheduled actions (2025): up to 10 active, and the prompt "will execute within an hour of the scheduled time". [primary, 2025] — [Google Help: scheduled actions](https://support.google.com/gemini/answer/16316416?hl=en-GB); [Google blog](https://blog.google/products/gemini/scheduled-actions-gemini-app/)
- ChatGPT Work now supports scheduled, triggered and monitoring tasks, including event-triggered tasks on Gmail, Slack and GitHub events for paid tiers. [primary] — [OpenAI Help](https://help.openai.com/en/articles/11752874-chatgpt-agent). A shared task snapshot includes the "original time zone". [primary] — [OpenAI Help: Scheduled tasks](https://help.openai.com/en/articles/10291617)
- ChatGPT Tasks complaints:
  - A user asked for news at "market open", got it at 9:30 local time, and ChatGPT "insists it is already set to Eastern". The user asked for a per-task time zone setting. — [OpenAI Community](https://community.openai.com/t/set-task-specific-timezones-for-the-time-to-run/1093394)
  - The desktop app showed a task at 3:07 AM instead of 10:00 AM, while the web app was correct. — [OpenAI Community](https://community.openai.com/t/scheduled-tasks-issue-about-timezone-chat-windows-rrule-setting-on-new-chatgpt-desktop-app-works-correctly-on-web/1389259)
  - Tom's Guide: relative times ("in 5 minutes") were misunderstood, a break reminder came 12 hours late, and a new task overwrote another (a dentist appointment). — [Tom's Guide](https://www.tomsguide.com/ai/i-let-chatgpt-task-schedule-a-me-time-hour-and-it-booked-me-for-a-dentist-appointment)
  - Recurring-task limits are "counterintuitive". — [OpenAI Community](https://community.openai.com/t/recurring-task-limitations-are-counterintuitive/1391695)
  [independent, 2025]
- Alexa+: sends reminder notifications "every hour or day until you confirm that you've completed the task". [primary] — [Amazon Help: Managing reminders with Alexa+](https://digprjsurvey.amazon.com/csad/help/node/T30e4eImkYHXKiYbvr)
- Alexa+ reliability: GA in the US on Feb 4, 2026. Wired (via 9to5Mac) described it "half-completing tasks", being "persnickety", and needing the "magic combination of words". Reviewers of the August 2025 soft launch reported "even basic commands failing". [independent] — [9to5Mac, Mar 2026](https://9to5mac.com/2026/03/09/if-alexa-is-this-bad-maybe-we-shouldnt-be-too-impatient-for-new-siri/); [TechCrunch first impressions 2025](https://techcrunch.com/2025/08/06/first-impressions-of-alexa-amazons-upgraded-ai-powered-digital-assistant/)
- Google Assistant to Gemini:
  - Reminders moved into Google Tasks, which "replaced Assistant Reminders". Location reminders are "no longer supported"; existing places were moved into the task description. [primary] — [Google Tasks Help](https://support.google.com/tasks/answer/16540694?hl=en)
  - A 2024 bug made Gemini and Assistant insist on a time before saving a reminder. [independent, 2024] — [Android Authority](https://www.androidauthority.com/google-assistant-reminders-bug-3454118/)
  - Pixel users protested Gemini replacing Assistant: about 680 upvotes and 640 comments, with complaints that it couldn't reliably set a timer. Reminders needed Keep Activity (chat history saving) turned on. [independent] — [PhoneArena](https://www.phonearena.com/news/pixel-owners-are-fed-up-and-threatening-to-leave-the-ecosystem-over-this-one-annoying-change_id183814)
- ChatGPT Pulse (Sep 2025): overnight research gives 5–10 cards a day from memory, chat history, feedback and connected Gmail and Calendar. Users get a "curate" control plus thumbs up/down, with a viewable and deletable feedback history. OpenAI admits it may surface irrelevant information. Launched on Pro only. [primary/marketing] — [OpenAI: Introducing Pulse](https://openai.com/index/introducing-chatgpt-pulse/); [TechCrunch](https://techcrunch.com/2025/09/25/openai-launches-chatgpt-pulse-to-proactively-write-you-morning-briefs/)
- Martin: multi-channel reminders (text, Slack, email, phone call, push), reachable over SMS and WhatsApp. App Store rating 4.4 from 63 ratings. Documentation gaps are noted. [marketing/aggregator] — [App Store](https://apps.apple.com/us/app/martin/id6453473083); [Product Hunt reviews](https://www.producthunt.com/products/martin/reviews)
- Poke: users value reminders arriving inside the messaging app ("avoids another app I'll forget to open") and proactive meeting and email nudges. [independent, small sample] — [Product Hunt reviews](https://www.producthunt.com/p/general/a-week-with-poke-review-a-promising-start-for-a-proactive-ai-assistant)

### Inferences
- Wi's design already avoids the top failure: the LLM never emits a timestamp, and typed fields go through code rules. ChatGPT's complaints are exactly what this prevents: the model claiming a time zone and handling relative times badly.
- Copy from Gemini: store the time zone on each reminder and say it when confirming ("9:00 AM IST"). Also decide a travel policy: keep the original time zone versus follow the user's. Wi stores the profile time zone; it should say so when the two differ.
- Copy from Alexa+, carefully: an optional "Done / Snooze" pair of buttons on reminder delivery, with limited re-nags. Unlimited hourly nags would be spam on WhatsApp.
- Overwriting a previous task (Tom's Guide) shows why reminder edits ("this one or all future?") should stay explicit, as Wi does.
- Pulse's "curate" and thumbs feedback is a pattern for Wi's proactive nudges: let users tune or mute a nudge type from the message itself.
- Approximate run times (Gemini's "within an hour") are tolerated for digests but not for reminders. Wi should keep exact-time delivery for reminders.

### Gaps
- No primary information found for Toki, Saner, Dola, Ohai, Motion, Reclaim, Mem, Limitless/Rewind, Superhuman AI or Pi on reminder parsing or "did you mean" flows (not researched within the budget).
- No Reddit threads were surfaced directly. The complaints come from OpenAI community forums and the press.
- No data on WhatsApp-specific reminder delivery issues (24 h session window, template messages) in competitor products.

## 3. Memory: what is saved, user control, and complaints

### Takeaway
Products have moved from "save only when told" toward "remember everything from chat history". This raised creepiness complaints (ChatGPT using names unprompted) and confusion about deletion. Meta AI on WhatsApp combines automatic memory with "remember this" and deletion. Wi's explicit-save default is the conservative end of the range.

### Cited Findings
- ChatGPT has two layers: "Reference saved memories" (explicitly saved) and "Reference chat history" (implicit, from all past chats). Turning off saved memories also turns off chat history. Turning off chat history schedules the derived info for deletion within 30 days. Deleting a chat does not delete memories derived from it. Users can say "forget X" or go to Settings > Personalization > Manage memories. [primary] — [OpenAI Help: Memory](https://help.openai.com/en/articles/8590148-memory-and-new-chat-controls-for-chatgpt); [OpenAI blog](https://openai.com/index/memory-and-new-controls-for-chatgpt/)
- Chat-history memory launched April 2025 and reached free users June 3, 2025. [independent] — [Simon Willison](https://simonwillison.net/2025/May/21/chatgpt-new-memory/); [VentureBeat](https://venturebeat.com/ai/chatgpts-memory-can-now-reference-all-past-conversations-not-just-what-you-tell-it-to)
- Creepiness: in April 2025 ChatGPT began calling users by name unprompted. Simon Willison called it "creepy and unnecessary", and users on X were "confused" and "wary". [independent] — [TechCrunch](https://techcrunch.com/2025/04/18/chatgpt-is-referring-to-users-by-their-names-unprompted-and-some-find-it-creepy)
- Willison also complained that implicit memory leaks into unrelated tasks, citing his location appearing in image generation. [independent] — [Simon Willison](https://simonwillison.net/2025/May/21/chatgpt-new-memory/)
- Meta AI on WhatsApp: "Meta AI automatically remembers certain parts of your chat…". There is a manual "remember this" command, memory applies to 1:1 chats only (not groups), and users can delete it. Rolled out from 2025; Meta also uses Facebook and Instagram data for personalization in the US and Canada. [primary/press] — [Meta newsroom, Jan 2025](https://about.fb.com/news/2025/01/building-toward-a-smarter-more-personalized-assistant/); [Android Authority](https://www.androidauthority.com/meta-ai-whatsapp-memory-3492224/); [TechCrunch](https://techcrunch.com/2025/01/27/meta-ai-can-now-use-your-facebook-and-instagram-data-to-personalize-its-responses)
- Pulse uses memory and chat history to pick topics proactively, with a deletable feedback history. [primary] — [OpenAI: Pulse](https://openai.com/index/introducing-chatgpt-pulse/)

### Inferences
- Wi's split (always-on preferences plus relevance-recalled life facts, saved mainly when told) matches ChatGPT's "saved memories" layer without the riskier chat-history layer. That is a defensible privacy stance for an India-first WhatsApp product.
- Patterns worth adopting:
  - A visible "Saved: X [Undo]" receipt whenever memory is written. This is implicit confirmation in Alexa terms.
  - A "what do you remember about me?" listing.
  - A deletion promise worded the way OpenAI words it, and specific about what is and isn't deleted.
- Avoid: injecting recalled facts or names where they don't serve the task. The creepiness complaints are about unprompted use, not storage.

### Gaps
- No primary details found on Gemini "personal context" memory controls (not fetched).
- No independent studies quantify how often users find memory creepy versus helpful.

## 4. Published design guidance: confirmations, undo and repair

### Takeaway
The guidance converges on matching confirmation weight to risk: explicit for high-consequence actions, implicit or contextual for low-risk ones. Show a preview of what will happen in the confirmation. Treat decline as a final stop. Undo windows of 5–30 s are an accepted pattern for sends.

### Cited Findings
- Alexa Haus: explicit, implicit and contextual confirmation, plus a design checklist that asks skills to use implicit and contextual confirmation under the "trustworthy" principle. — [Alexa Haus](https://developer.amazon.com/en-US/alexa/alexa-haus/dialogs-for-ac); [Design principles](https://developer.amazon.com/en-US/alexa/alexa-haus/design-principles)
- A third-party book makes the same point: confirm only high-risk actions and use implicit feedback for low-risk ones to keep the conversation brisk. — [Manning: Voice Applications for Alexa and Google Assistant, ch. 8](https://www.manning.com/preview/voice-applications-for-alexa-and-google-assistant/chapter-8)
- Apple: confirm before destructive or unsafe work, and a cancel aborts the action (throws). — [Apple docs](https://developer.apple.com/documentation/appintents/appintent/requestconfirmation(conditions:actionname:dialog:showdialogasprompt:content:).md)
- Gemini: decline means stop without retrying another route. The most sensitive actions need permission every time. — [Google Help](https://support.google.com/gemini/answer/16596215)
- Gmail: an undo send window of 5/10/20/30 s. — [Gmail Help](https://support.google.com/mail/answer/2645922?hl=en)

### Inferences: patterns for Wi
**Adopt**
1. Tier confirmations by risk:
   - Explicit [Yes][No] for email, event invites to others, food orders and forgetting memory.
   - Implicit confirmation for self-only reminders and calendar holds when parsing was confident ("Set for Tue 9:00 AM IST [Change][Cancel]").
   This reduces confirmation fatigue.
2. Post-yes undo: a 10–30 s "Sending… [Undo]" for email, and "[Cancel order]" while the provider allows it. No major agent offers this.
3. On [No], stop. Don't silently retry or re-draft unless the user asks (Gemini).
4. Put a full preview in every confirmation (Apple snippet pattern): recipient, time with time zone, amount.
5. Use buttons, not free-text yes, as the primary approval for high-stakes items (OpenAI disallows spoken approval). Keep the router's typed-yes path only with item-id validation.
6. Per-reminder time zone, stated in confirmations, with a travel policy (Gemini).
7. Proactive message controls (Pulse "curate" and thumbs): a mute or tune button on nudges.

**Avoid**
- Unattended scheduled writes (Gemini warns against them).
- Unprompted personal recall (ChatGPT name creepiness).
- Rigid phrasing requirements (Alexa+ "magic words").
- Late or approximate reminder firing (ChatGPT Tasks, Gemini).
- Silently overwriting an existing task.

### Gaps
- Google's conversation design guidance on repair (no-match/no-input, re-prompting) was not retrieved.
- No published guidance found on multi-intent replies or pending-question queues in messaging assistants. Wi's "X is still waiting — finish it?" queue has no documented counterpart among the products researched.
