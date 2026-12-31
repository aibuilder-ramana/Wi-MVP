# How commercial AI assistants handle conversation memory and context continuity (2025-2026)

Research date: 2026-12-30. Help-center pages were fetched live on that date. Most show no calendar "updated" date, so treat their contents as the state at end of 2026. Reverse-engineering findings are marked as such and are not official.

## ChatGPT: saved memories, reference chat history, what goes into the prompt, Projects, retention

### Takeaway
ChatGPT has two layers, both official. **Saved memories** are explicit facts, written when the user asks or automatically by the model. **Reference chat history** is a derived context from past chats that the system keeps updating. In late 2026 the default "improved memory" mode keeps one continually updated *summary* rather than a list of items. Reverse-engineering (2025) suggests no per-turn RAG over old chats. Instead, a fixed set of blocks is injected into the system prompt on every turn: session metadata, saved facts, a summary of about 15 recent conversations (user messages only), and the current session trimmed from the oldest end.

### Cited Findings
**Official (OpenAI help center / blog)**
- Saved memories are "details you ask ChatGPT to remember, or that it saves as useful context when that behavior is available". They are stored separately from chat history, so deleting the source chat does not delete them. — [OpenAI Memory FAQ](https://help.openai.com/en/articles/8590148-memory-faq)
- Extraction can be automatic ("ChatGPT decides which available information is relevant… Memory does not retain every detail from every conversation") or user-requested ("remember that…"). — [OpenAI Memory FAQ](https://help.openai.com/en/articles/8590148-memory-faq)
- Reference chat history lets ChatGPT use relevant past conversations. Information derived from it "can change over time" as ChatGPT updates what is most useful. — [OpenAI Memory FAQ](https://help.openai.com/en/articles/8590148-memory-faq); [How does reference saved memories work](https://help.openai.com/en/articles/11146739-how-does-reference-saved-memories-work)
- The two toggles are linked. Turning off "Reference saved memories" also turns off "Reference chat history". Turning off chat history does not delete saved memories. — [OpenAI Memory FAQ](https://help.openai.com/en/articles/8590148-memory-faq)
- Two modes exist. "Improved memory" continually updates a broader summary of relevant context and offers a user-viewable "memory summary", which is a high-level view and not every detail or source. Legacy "Saved memories" keeps an explicit list of items. Users can switch between them under Settings > Personalization > Memory. — [OpenAI Memory FAQ](https://help.openai.com/en/articles/8590148-memory-faq)
- Possible sources of personalization include past chats, saved memories, custom instructions, Library/Space files, and connected apps such as Gmail, depending on plan and region. — [OpenAI Memory FAQ](https://help.openai.com/en/articles/8590148-memory-faq)
- Timeline. On 10 Apr 2025, memory could "reference all of your past chats", for Plus and Pro only. On 3 Jun 2025, free users got a "lightweight version that provides short-term continuity" (recent conversations), while Plus and Pro kept the longer-term version. — [OpenAI blog: Memory and new controls](https://openai.com/index/memory-and-new-controls-for-chatgpt/); [OpenAI community announcement 10 Apr 2025](https://community.openai.com/t/chatgpt-can-now-reference-all-past-conversations-april-10-2025/1229453?page=2); [The Decoder, Jun 2025](https://the-decoder.com/openai-brings-longer-term-memory-feature-to-free-chatgpt-users/)
- Project-only memory. Chats in a project can reference other conversations in the same project. They cannot reference conversations outside it, and outside chats cannot reference it. The current FAQ mentions this in the context of improved memory and regulated workspaces. — [OpenAI Memory FAQ](https://help.openai.com/en/articles/8590148-memory-faq). A summary of Simon Willison's post said OpenAI shipped "Project-only memory" in Aug 2025. I did not verify that date on an OpenAI page.
- Temporary chats do not use existing memories and do not create or update them. An "Unpersonalized" option at the start of a chat skips memories and custom instructions, and it cannot be changed mid-chat. — [OpenAI Memory FAQ](https://help.openai.com/en/articles/8590148-memory-faq)
- Retention:
  - Turning off Reference chat history schedules the remembered information from past chats for deletion within 30 days.
  - Logs of deleted saved memories may be kept up to 30 days for safety and debugging.
  - Deleting a saved memory does not remove mentions of that information from past chats.
  - Source for all three: [OpenAI Memory FAQ](https://help.openai.com/en/articles/8590148-memory-faq)
- Deleted chats leave the account immediately and are scheduled for permanent deletion within 30 days, unless de-identified or held for security or legal reasons. Backups may keep data for up to 30 more days. Temporary chats are kept up to 30 days for safety. — [OpenAI: Chat and file retention](https://help.openai.com/en/articles/8983778-chat-and-file-retention-policies-in-chatgpt)
- In 2025, a court order in the NYT case required OpenAI to keep deleted consumer and API content that would otherwise have been removed within 30 days. Enterprise and Edu were not affected. I did not find whether the order is still in force. — [OpenAI: Response to NYT data demands](https://openai.com/index/response-to-nyt-data-demands/)
- The ChatGPT for Healthcare / Regulated Workspace variant has improved memory off by default, and it is not covered under the BAA. — [OpenAI Memory FAQ](https://help.openai.com/en/articles/8590148-memory-faq)
- The FAQ gives no numeric capacity for chat-history references and no numeric cap on saved memories. — [OpenAI Memory FAQ](https://help.openai.com/en/articles/8590148-memory-faq)

**Reverse-engineering (unofficial)**
- Simon Willison (21 May 2025) got ChatGPT to reveal an injected "dossier" with these headings:
  - **Assistant Response Preferences**
  - **Notable Past Conversation Topic Highlights**
  - **Helpful User Insights**, which included his town, hobbies and cooking
  - **User Interaction Metadata**: account age 237 weeks, average message length, activity in the last 1/7/30 days, intent categories of his last 121 messages, model-usage percentages, and good/bad rating counts

  He concluded this is a running summary injected into every new chat, not search. His complaints were that it could not be browsed or deleted item by item, that it leaked into unrelated outputs (a Half Moon Bay sign appeared in an image prompt), and that the only opt-outs were to turn memory off or archive chats. — [Simon Willison, "I really don't like ChatGPT's new memory dossier"](https://simonwillison.net/2025/May/21/chatgpt-new-memory/)
- Manthan Gupta (Dec 2025) found four layers, with no vector DB or RAG over history:
  1. **Session metadata**: device, browser, approximate location and time zone, subscription tier, usage patterns. Injected once per session and not stored.
  2. **User memory**: long-term facts saved via a dedicated tool. There were 33 facts in his account.
  3. **Recent conversations summary**: about 15 items, summarizing only the *user's* messages.
  4. **Current session messages**: the full transcript up to a token limit, with the oldest dropped first.

  The trade-off, in his words: "sacrifices detailed historical context for speed and efficiency". — [GIGAZINE summary, 26 Dec 2025](https://www.gigazine.net/gsc_news/en/20251226-reverse-engineered-chatgpt-memory-system); [llmrefs write-up, updated 13 Dec 2025](https://llmrefs.com/blog/reverse-engineering-chatgpt-memory)
- An academic study (arXiv 2602.01450, 2026) used GDPR data donations: 1,058 conversations and 22,971 turns. "The great majority of memory updates were triggered by ChatGPT rather than by users." Open models reproduced the extraction at about 60% semantic similarity. — [arXiv: The Algorithmic Self-Portrait](https://arxiv.org/html/2602.01450)
- Memory has been shown to be poisonable via prompt injection in documents or web pages, so injected "memories" persist across chats. This is one blog's claim. — [Learn Prompting](https://learnprompting.org/blog/prompt-injection-hacking-chatgpt-memories)

### Inferences
- The two reverse-engineering reports (May and Dec 2025) differ in block names. The likely reason is that OpenAI changed the format over 2025. Both agree on two points: a pre-computed profile/summary is pushed into every prompt, and there is no on-demand search tool. Improved memory's "continually updated summary" (late 2026) fits that push model.
- Summarizing only user turns (Gupta) is a cheap way to capture what the user cares about without storing the model's verbose replies.

### Gaps
- OpenAI has published no official token budget for injected memory or chat history, no count of recent chats, and no description of how often the summary is refreshed.
- I could not fetch Gupta's original post (manthanguptaa.in). Its details come from two secondary write-ups.
- I could not confirm the official launch date of ChatGPT Projects memory.

## Claude (claude.ai): memory, chat search, Projects, compaction, retention

### Takeaway
Claude has two separate mechanisms:
- **Chat search**: an explicit RAG *tool call*, visible in the chat with citations to the original chats, over past chats.
- **Memory**: in the current experience, topic-based notes saved *during* the chat, automatically or on request. A background job merges and ages them.

The older "legacy" memory was a single synthesis regenerated every 24 hours. Projects have isolated memory. Long chats are kept alive by automatic summarization of earlier messages when the context nears its limit; on paid plans this requires code execution to be on.

### Cited Findings
- Chat search:
  - Plans and surfaces: Pro, Max, Ultra, Team and Enterprise, on web, Desktop and mobile.
  - It uses RAG, and each search shows as a tool call with citations to the source chats.
  - Scope: all chats outside projects, or within the current project only. It never spans projects.
  - Incognito chats and chats that used linked Personal Finance accounts are excluded.
  - Toggle: "Search and reference chats". It is on by default for Team and Enterprise organizations created on or after 8 Dec 2026.
  - Source: [Claude Help: Chat search and memory](https://support.claude.com/en/articles/11817273)
- Memory, current experience:
  - It is on by default for Free, Pro, Max and Ultra.
  - It is saved "as individual topics while you chat, rather than summarizing conversations after they end", automatically or when asked.
  - Relevant memory can be pulled into replies automatically (rolling out on Pro, Max and Ultra). This does not apply in projects, incognito chats or shared chats.
  - A background review links notes, merges duplicates, and moves outdated lines under a "History" heading.
  - Removed lines are kept up to 30 days, and support can restore them within 14 days.
  - Source: [Claude Help](https://support.claude.com/en/articles/11817273)
- Legacy memory: a "memory summary", a synthesis of key insights from non-project chats, "updated every 24 hours". Each project has its own summary, and users can edit it in "Manage memory". — [Claude Help](https://support.claude.com/en/articles/11817273)
- Projects: each has its own memory. A project can draw on account memory but not on other projects' memory. Turning off "Use account memory" isolates it. — [Claude Help](https://support.claude.com/en/articles/11817273)
- Controls:
  - Topics can be viewed, edited and deleted under Settings > Your Claude > Topics.
  - "Generate memory from chats" is the main toggle. **Pause** keeps memory but neither uses nor creates it, and chats from the pause are never added later. **Reset** permanently deletes everything, including project memory.
  - Memory can be turned off for one chat via "+" before the first message, and that choice is then locked.
  - Users can tell Claude in chat to remember, change or forget something.
  - Experimental import/export to other assistants exists.
  - Source: [Claude Help](https://support.claude.com/en/articles/11817273)
- Sensitive data:
  - Health, race, religion, politics and gender identity are off by default as memory topics. They require opting in to "Include sensitive topics", after which Claude shows a notice on each save.
  - Never saved, even on request: government IDs, criminal history, financial account numbers, immigration status.
  - Source: [Claude Help](https://support.claude.com/en/articles/11817273)
- Retention:
  - Deleting a chat does not remove the memory generated from it.
  - Editing memory does not change past chats that used it.
  - Rated chats may be kept up to 5 years.
  - Incognito chats in Team and Enterprise are kept at least 30 days for safety.
  - Enterprise custom retention also applies to memory, except project memory; entries not updated within the period are deleted.
  - Source: [Claude Help](https://support.claude.com/en/articles/11817273)
- Team and Enterprise: owners control memory. Organizations created on or after 31 Oct 2026 start with memory on. Memory turns on on 19 Jan 2027 for members who have not chosen. HIPAA and government organizations do not start with it on. Owners cannot edit individual memories. — [Claude Help](https://support.claude.com/en/articles/11817273)
- Long chats ("automatic context management"):
  - Applies to paid plans with code execution enabled.
  - "As a conversation nears the context window limit, Claude summarizes earlier messages to make room". Conversations can "continue indefinitely in most cases".
  - The full history is preserved and can still be referenced.
  - It counts against usage limits.
  - Source: [Claude Help: context window size](https://support.claude.com/en/articles/8606394)
- Window sizes are 1M tokens for most current models in chat; others are 500K or 200K. In Cowork, Sonnet 5 auto-compacts at 500K tokens. — [Claude Help](https://support.claude.com/en/articles/8606394)
- Another version of the help article said the summarization does not count toward usage. Current versions say it does. — [Claude Help: usage and length limits](https://support.claude.com/en/articles/11647753-understanding-usage-and-length-limits)

### Inferences
- Claude's design is pull-based: the model decides to call search, and the user sees it. ChatGPT's is push-based: a profile is injected every turn. Claude's current memory moved from a daily batch synthesis to incremental topic writes during the chat plus background consolidation.

### Gaps
- Anthropic does not publish the exact compaction trigger percentage for claude.ai. Third-party guides say about 95%, which is unverified.
- I did not confirm original launch dates of chat search and memory on an official page. My training data suggests Aug–Oct 2025, also unverified.

## Gemini, Meta AI (including WhatsApp), Character.ai, Pi

### Takeaway
- **Gemini**: "Memory" (formerly "past chats") under Personal Intelligence also draws on Gmail, Photos and Search when connected. It needs Keep Activity on, and activity is auto-deleted at 18 months by default.
- **Meta AI**: remembers details from **1:1 chats only, not group chats**, on WhatsApp, Messenger and Facebook, either automatically or on request. Users can delete memories.
- **Character.ai**: pinned messages plus a short notes field and a newer "Story Memory". Older turns fall out of long chats. Mostly third-party sourced.

### Cited Findings
- Gemini Memory:
  - Requires being 18 or over, a personal account (not work, school or supervised), and Keep Activity on.
  - Available on mobile, web, desktop, Chrome and watches. Not in Live chats.
  - Toggle under Personal Intelligence.
  - Users can ask "Did you use any info from past chats?"
  - Chats can be deleted in Gemini Apps Activity, though Gemini "may take a short time to stop using" them.
  - A "memory summary" can be reviewed, and items deleted.
  - Source: [Google Help: memory of past Gemini chats](https://support.google.com/gemini/answer/16598469?hl=en)
- Gemini was renamed from "past chats" to "memory". Personal Intelligence also uses Gmail, Photos and Search history when access is granted. — [Google Help: personalization](https://support.google.com/gemini/answer/16598623)
- In Aug 2025 (older), launch coverage said the feature was on by default and started with Gemini 2.5 Pro in select countries. Temporary Chats were added, which are not used for personalization or training. — [Google blog: Temporary Chats](https://blog.google/products/gemini/temporary-chats-privacy-controls/)
- Gemini retention:
  - Activity auto-deletes after 18 months by default, with options of 3 or 36 months or off.
  - With activity off, chats are kept up to 72 hours. Newer press reports say this became about 2 months under a new "History" control.
  - Source: [Google Help 13278892](https://support.google.com/gemini/answer/13278892); [Notebookcheck](https://notebookcheck.net/Gemini-separates-history-from-AI-training-but-keeps-chats-longer.1452356.0.html). These conflict, so check the live page.
- Meta AI memory:
  - It remembers things "you tell it in 1:1 conversations (not group chats)", either when asked or when it "picks up important context". Example: a vegan diet later used for recipes.
  - Apps: WhatsApp, Messenger, Facebook.
  - Started in the US and Canada, rolling out from late 2024.
  - Users can delete memories at any time.
  - Meta AI can also use Facebook and Instagram profile data for personalization.
  - Source: [Meta newsroom, 27 Jan 2025, updated 9 Jul 2025](https://about.fb.com/news/2025/01/building-toward-a-smarter-more-personalized-assistant/); [TechCrunch](https://techcrunch.com/2025/01/27/meta-ai-can-now-use-your-facebook-and-instagram-data-to-personalize-its-responses)
- WhatsApp beta builds showed a Memory section listing what Meta AI has stored, with edit and remove. These are beta reports, not official. In a group, invoking Meta AI shares the request with the whole group. — [PhoneArena](https://www.phonearena.com/news/whatsapp-beta-tests-new-meta-ai-chat-memory-feature_id163917); [Android Authority](https://www.androidauthority.com/meta-ai-whatsapp-memory-3492224/)
- In 2026, Meta AI in WhatsApp organizing chats revived privacy concerns. — [Help Net Security, 2 Mar 2026](https://www.helpnetsecurity.com/2026/03/02/whatsapp-chats-meta-ai-user-privacy/)
- Character.ai (all from third-party blogs, so unverified):
  - Pinned messages: 15 per chat (30 for c.ai+). The original 2024 limit was 5.
  - A 400-character manual "Chat Memories" field shipped in 2025 and was reportedly replaced in May 2026 by "Story Memory".
  - Memory is per chat, and the earliest turns are pushed out of long chats.
  - Sources: [RoboRhythms](https://www.roborhythms.com/character-ai-adds-chat-memories/); [weavai on the 3-layer memory](https://weavai.app/blog/en/2026/08/13/character-ais-new-3-layer-memory-system-explained/); [Evermind](https://evermind.ai/blogs/how-character-ai-memory-works)
- A survey of AI companion apps found that none of five publish a number for how much they remember. — [Indie Hackers](https://www.indiehackers.com/post/every-ai-companion-app-advertises-memory-i-checked-five-and-not-one-publishes-a-number-bc332bffb1)

### Inferences
- For WhatsApp-like channels, the one large commercial example (Meta AI) keeps memory per user in 1:1 threads and keeps it out of groups. Continuity there is one endless thread plus extracted facts, not separate "sessions".

### Gaps
- **Pi (Inflection)**: I found no reliable 2025-2026 source on its memory or long-chat handling.
- Meta publishes no rolling-window size for WhatsApp, no retention period for memories, and no statement on EU availability.
- I could not retrieve Character.ai's official "Smarter Memory" post.

## Coding agents: Claude Code, Cursor (compaction triggers)

### Takeaway
Agents keep one session's context and compact (summarize) when nearing a configurable threshold. Durable instructions live in files (CLAUDE.md, auto-memory) that are reloaded after compaction. Cursor summarizes at the window limit and keeps the full history as a file the agent can re-read.

### Cited Findings
- Claude Code:
  - It auto-compacts "as you approach the auto-compact window", replacing history with a structured summary.
  - `/compact <focus>` steers the summary. `/rewind` lets you summarize from or up to a chosen message.
  - `/autocompact 500k` sets how full the context gets before compacting.
  - Idle compaction can also run on idle sessions.
  - Source: [Claude Code docs: context window](https://code.claude.com/docs/en/context-window.md)
- What survives Claude Code compaction:
  - Reloaded from disk: system prompt, project-root CLAUDE.md, auto memory (MEMORY.md), the plan.
  - Skill bodies are re-added within token caps, oldest dropped first.
  - On recent versions, paths of up to 5 recently modified files.
  - SessionStart hooks with source `compact` can re-inject context.
  - Path-scoped rules and nested CLAUDE.md files can be summarized away.
  - In the docs' example, 22,225 tokens become 10,195 after compaction, including a 1,725-token summary.
  - Source: [Claude Code docs](https://code.claude.com/docs/en/context-window.md)
- Compaction instructions can live in CLAUDE.md under "# Compact instructions". `/clear` starts a fresh session at no cost. Session data is cleaned after 30 days by default (`cleanupPeriodDays`). — [Claude Code docs: costs](https://code.claude.com/docs/en/costs)
- Default thresholds are per model on an official page I did not read in full ([model-config](https://code.claude.com/docs/en/model-config.md#default-auto-compact-thresholds)); there is also a section titled "Compaction near 400K on a 1M model". Third-party reports range from about 80–95%, and a leaked-source analysis says about 83% of a 200K window. These are unofficial. Overrides: `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`, `CLAUDE_CODE_AUTO_COMPACT_WINDOW`. — [agentsroom](https://agentsroom.dev/blog/claude-code-auto-compact-threshold); [The New Stack](https://thenewstack.io/claude-code-400k-autocompact/); [GitHub issue 41818](https://github.com/anthropics/claude-code/issues/41818)
- Cursor:
  - It automatically summarizes older messages when a chat exceeds the model's window. `/summarize` triggers it manually.
  - The chat history is kept as files, and after summarization the agent gets a reference to the history file so it can recover details. Cursor acknowledges summaries are lossy.
  - Sources: [Cursor docs: summarization](https://docs.cursor.com/agent/chat/summarization); [Cursor blog: dynamic context discovery](https://cursor.com/en-US/blog/dynamic-context-discovery)
- Cursor forum users report summarization firing at 70–80% in some builds, interrupting writes mid-generation (a bug acknowledged by staff), and "context rot" before the limit. "@Past Chats" replaced the old button. These are anecdotal. — [Cursor forum: context rot](https://forum.cursor.com/t/auto-summarization-triggers-too-late-model-quality-degrades-long-before-the-context-limit-context-rot/166182); [Cursor forum](https://forum.cursor.com/t/context-keeps-summarizing-at-10-20-of-total-context-window/163850)

### Inferences
- Common agent pattern: a summary at a threshold, file-based durable memory reloaded after compaction, and the raw transcript kept so it can be re-read.

### Gaps
- No official Replit Agent compaction details found (not searched in depth due to the tool budget).
- I did not see the exact per-model default numbers in Claude Code's model-config page (the page was truncated).

## Patterns common across products

### Takeaway
Five recurring building blocks:
1. **Rolling window plus summary** of the current thread (all products).
2. **User profile block** injected every turn: ChatGPT saved memories and dossier, Gemini memory summary, Claude legacy synthesis.
3. **Retrieval over past chats**: Claude explicit search tool; Gemini past chats; Cursor history file; ChatGPT apparently pre-summarized rather than RAG.
4. **Automatic fact extraction, plus "remember this" on request** (ChatGPT, Claude, Gemini, Meta AI). Mostly automatic in practice, per arXiv 2602.01450.
5. **User-visible controls**: view, edit and delete items; pause or reset; per-chat off or temporary/incognito chats; project isolation; and exclusion of sensitive categories.

### Cited Findings
- Deleting a chat does not delete memories derived from it, in both ChatGPT and Claude. Each needs separate deletion. — [OpenAI FAQ](https://help.openai.com/en/articles/8590148-memory-faq); [Claude Help](https://support.claude.com/en/articles/11817273)
- Temporary/incognito modes that neither read nor write memory exist in ChatGPT, Claude and Gemini. — [OpenAI FAQ](https://help.openai.com/en/articles/8590148-memory-faq); [Claude Help](https://support.claude.com/en/articles/11817273); [Google blog](https://blog.google/products/gemini/temporary-chats-privacy-controls/)
- Project or space isolation of memory exists in ChatGPT (project-only memory) and Claude (per-project memory, with an optional account-memory toggle). — same sources
- A 30-day window recurs:
  - ChatGPT: deleted chats, deleted-memory logs, and the chat-history-off purge.
  - Claude: removed memory lines; incognito chats in Team and Enterprise.
  - Claude Code: local session data.
  - Sources: as above
- Group chats are excluded from personal memory (Meta AI). — [Meta](https://about.fb.com/news/2025/01/building-toward-a-smarter-more-personalized-assistant/)
- Privacy criticism centers on opaque profiling and on memory bleeding into unrelated tasks. — [Simon Willison](https://simonwillison.net/2025/May/21/chatgpt-new-memory/)

### Inferences
- The trend is a split between explicit, user-auditable facts (lists or topics) and an opaque, continually updated derived summary. Products then add visibility (memory summary pages, citations, "did you use past chats?") in response to criticism.
- Keeping extraction LLM-driven and incremental (Claude topics written mid-chat, ChatGPT tool-based saves) with periodic consolidation (Claude background review) appears to be the 2026 state of the art.

### Gaps
- No vendor publishes how many tokens of memory or profile go into each prompt, or exact recent-chat counts. Only reverse-engineering numbers exist (ChatGPT: about 15 recent-chat summaries, 33 facts in one account).
