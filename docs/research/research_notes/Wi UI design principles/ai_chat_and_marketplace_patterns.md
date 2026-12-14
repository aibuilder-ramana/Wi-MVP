# UI patterns for AI chat/agent products and expert marketplaces (2025-2026), for Wi

Scope note: the sources are a mix of primary sources (vendor help centres, vendor product pages, live profile pages) and secondary sources (design teardown sites, third-party measurements). Secondary claims are labelled. I could not open Mobbin or Refero (they need a login), so I took no measurements from screenshots.

## 1. AI chat products: message layout, typography, citations, follow-ups, composer, sidebar, panels, agent status

### Takeaway
The 2025-2026 standard has five parts:
- **Message column:** one centred column about 720-768px wide.
- **Messages:** the user's message is set apart and editable. The assistant answer is plain, full-width rich Markdown, not a bubble.
- **Reasoning and tool steps:** shown in a collapsible block that is collapsed by default and has plain-language labels.
- **Citations:** shown as inline chips, with a source count in the action bar that opens a right-side sources panel.
- **Sidebar:** split into Pinned, Sections or Projects, and a short Recents list, with a Library for older items.

### Cited Findings
**Column and typography**
- Claude.ai and ChatGPT cap the message column at about 768px, and Perplexity at about 720px. The side rail collapses to icons below about 1200px. Mobile uses 16px side padding. Send and stop buttons should be at least 44px tall. — [Setproduct, AI chat interface UI design (secondary, 2026)](https://www.setproduct.com/blog/ai-chat-interface-ui-design)
- A third party measured ChatGPT's column and input box on 2026-10-28 at about 768px (48rem) in a 1920px window. There is no width setting. — [ai-toolbox.co](https://www.ai-toolbox.co/ai-toolbox-chatgpt-features/make-chatgpt-chat-wider-2026)
  - Caveat: one userstyle treats 768px as a viewport breakpoint, not the column width. — [userstyles.world StretchGPT](https://userstyles.world/style/9821/stretchgpt-extra-wide-chatgpt-conversations)
  - Users ask for compact, comfortable, wide and full-width modes. — [OpenAI community](https://community.openai.com/t/customizable-display-width-and-margin-scaling-for-web-application/1400994)
- Recommended reading measure is about 65-72 characters per line at a line-height of about 1.6. WCAG's limit is 80 characters per line. Contrast should be 4.5:1 for body text and 3:1 for large text. — [Setproduct](https://www.setproduct.com/blog/ai-chat-interface-ui-design)

**User versus assistant messages**
- The current recommendation is flat, full-width messages with a subtle background difference. Bubbles read as a messenger and suit only narrow in-app widgets. User messages are visually distinct and editable, and an edit forks or replaces the thread from that point. Assistant messages render headings, lists, tables, math, and code blocks with a copy button that briefly shows a checkmark. — [Setproduct](https://www.setproduct.com/blog/ai-chat-interface-ui-design)
- ChatGPT's user messages are bubbles narrower than the column: a userstyle offers to "Expand user message bubbles to max available width". — [userstyles.world](https://userstyles.world/style/9821)

**Streaming and working states**
- **Streaming caret:** Cursor uses a thin vertical bar, Claude.ai a small filled square, and ChatGPT a pulsing dot.
- **Waiting state:** a pulsing dot or shimmering line, never a fake progress bar.
- **Thinking block:** sits above the answer, is collapsed by default, and carries honest labels such as "Thinking", "Reasoning" or "Searching the web".
- **Stop and interrupt:** "Stop generating" shows only while streaming. A stopped reply keeps its partial text, is marked as interrupted, and offers Continue and Regenerate.
- **Errors:** name the cause and give one recovery action.
- **Regenerate:** earlier versions sit in a horizontal carousel in both ChatGPT and Claude.ai.
- **Scrolling:** a "Jump to latest" button appears when the user scrolls up, and auto-scroll applies only within 100px of the bottom.
- **Timing:** first token in 200-600ms, with a target under 800ms.
- Source for this group: [Setproduct](https://www.setproduct.com/blog/ai-chat-interface-ui-design)
- Perplexity shows a collapsed "Completed 2 steps" line that expands to steps such as "Searching the web" and "Checking current predictions". Step labels are plain language, not API names. — [AI UX Playground teardown (secondary)](https://aiuxplayground.com/teardowns/perplexity/citations)

**Citations (Perplexity)**
- **Inline chips:** rounded chips at the end of a claim, labelled with the publisher's domain plus a count (for example "northjersey +3").
- **Chip popover:** clicking a chip opens a popover with favicon, domain, headline and excerpt, plus 1/N navigation.
- **Action bar:** holds a stack of favicons with "10 sources", next to Share, Copy and Rewrite.
- **Sources panel:** clicking the count opens a right-side panel of cards (favicon, domain, title, snippet) without leaving the answer. Mobile needs a full-width sheet instead.
- Source for this group: [AI UX Playground](https://aiuxplayground.com/teardowns/perplexity/citations)
- **Feedback:** the thumbs-down menu has chips for "Wrong sources", Out of date, Inaccurate, Too long and Too short. — [ai-design-patterns teardown](https://ai-design-patterns.pages.dev/teardowns/perplexity/citations)
- **ChatGPT compared:** ChatGPT reveals sources step by step inside the chat (chips, then a popover, then a Sources sidebar). Perplexity is built around citations (chips, steps, a Links tab, and wrong-source feedback). — [AI UX Playground compare](https://aiuxplayground.com/teardowns/compare/trust-privacy-settings)

**Follow-ups and composer**
- **Follow-up chips:** appear under the last reply, must be dismissible, and must never block the composer. — [Setproduct](https://www.setproduct.com/blog/ai-chat-interface-ui-design)
- **Composer:** a multi-line text box that grows to a cap and then scrolls. It has an attachment button, a model picker (unless the picker is in the header), a send button and shortcut hints. — [Setproduct](https://www.setproduct.com/blog/ai-chat-interface-ui-design)

**Sidebar and history (Claude.ai, new look, 2026 beta)**
- **Order:** New chat, Pinned, Sections, Recents, Projects, Library, Explore.
- **New chat:** its arrow can create "a project, doc, deck, or design".
- **Pinned:** chats are pinned from the "···" menu.
- **Sections:** group chats, artifacts, projects and apps under the user's own headings, by dragging or "Move to section".
- **Recents:** shows the last day or the most recent chats. "Show all" opens the Library, and a filter switches between the last week and all chats.
- **Library:** lists chats and artifacts by day.
- **Account menu:** sits in the lower left.
- Source for this group: [Claude Help Center](https://support.claude.com/en/articles/18694317-get-started-with-the-new-look-in-claude)
- **Starred projects:** Team plans can star projects so they show in the side panel. — [TestingCatalog](https://www.testingcatalog.com/claudeai-rolls-out-star-feature-in-projects-for-better-team-collaboration.md)
- **Grouping:** Claude.ai groups threads by Projects, while ChatGPT groups them by recency. Each thread has an auto title and a timestamp. — [Setproduct](https://www.setproduct.com/blog/ai-chat-interface-ui-design)

**Artifact and side panel**
- On desktop: sidebar, chat pane, and a collapsible artifact panel on the right. On tablet the panel overlays the chat, and on mobile it opens as a modal. The source is an unofficial information-architecture mirror, so verify it. — [getia IA mirror](https://github-users.yhajoa.workers.dev/Bojun-Vvibe/getia.md/blob/main/catalog/claude/IA.md)

**Agent tasks and takeover (ChatGPT agent, July 2025)**
- Started from the composer's tools dropdown.
- Users could interrupt, take over the browser, or stop the agent. For long tasks they could pause, ask for a progress summary, or stop and get partial results.
- When a login was needed, the agent paused and prompted "Take over browser". A "watch mode" required supervision on sensitive sites.
- Sources: [OpenAI](https://openai.com/index/introducing-chatgpt-agent/); [OpenAI Help](https://help.openai.com/en/articles/11752874-chatgpt-codex)
- The help page now says ChatGPT agent is no longer available and points to "ChatGPT Work". — [OpenAI Help](https://help.openai.com/en/articles/11752874-chatgpt-codex)

### Inferences
- **Web layout:** Wi's web chat should use a centred column of about 720-768px with a plain answer and no assistant bubble. The user's message should be a right-aligned tinted block, narrower than the column. On WhatsApp the native bubbles stay.
- **Problem card:** Wi's "problem" status/plan should render as an inline card in the answer that can open a right-side panel. This mirrors the artifact panel and Perplexity's sources panel. On mobile it should be a full-width sheet.
- **Tool calls:** show them as a collapsed "Checked your calendar · Searched experts" line with plain-language labels, using Perplexity's "Completed N steps" pattern.
- **Sidebar:** the Pinned / Sections / Recents / Library split maps well onto Wi as Pinned problems / Problems by status / Recent chats.

### Gaps
- I found no exact font sizes for the ChatGPT, Claude or Perplexity answer body. Setproduct gives no font sizes, and I could not access Mobbin or Refero.
- Not covered by any source I could fetch: Gemini, Granola, Dia, Notion AI and Character.ai specifics. Perplexity's related-questions block was not described in the teardowns I fetched.
- How the 2026 ChatGPT Work product shows progress is undocumented in the sources I found.
- I found no source on how products label AI versus human in a shared thread.

## 2. AI twin / digital clone products (Delphi and others)

### Takeaway
Delphi's profile is a person's page with a chat box. It shows a photo, name, role, a verified badge, a bio, "Ask me about" topics, and pinned suggested questions. It does not prominently label the clone as AI. Instead it says the person isn't replying live and puts a green Call button for voice up front. I found no paid-booking handoff in Delphi's public docs.

### Cited Findings
- **Profile contents:** a profile shows "the person's name, photo, role, bio, and verified badge", plus "Ask me about" topics, perspectives, and suggested questions that the person has pinned. Clicking a suggested question sends it to the chat. — [Delphi Help: Find Delphi](https://intercom.help/delphi-ai/en/articles/16045443-find-delphi)
- **Chat:** the composer sits at the bottom, Enter sends, and a paperclip attaches a file. "Their Delphi answers right away."
- **Voice calls:** "Many Delphis take voice calls" through a green Call button. Users can mute and end, and a countdown shows when the call has a time limit.
- **Free use and limits:** chatting and calling are free. Visitors without an account get a few messages and a short call, then a sign-up prompt. "A few Delphis have a weekly limit."
- **Human presence:** "The person isn't replying live", but the person can read the conversations.
- Source for the four items above: [Delphi Help: Find Delphi](https://intercom.help/delphi-ai/en/articles/16045443-find-delphi)
- **Studio setup:** the creator sets a square headshot, a handle URL, and a headline of up to 120 characters. Organisation logos appear as badges, with the top badge closest to the name. The bio holds up to 1,500 characters and is collapsed by default. A row of social icons shows the handle on hover. Suggested questions should be written from the visitor's point of view, with "I" phrasing. The public URL is delphi.co/[handle] and shows a "Mind Score". — [Delphi Help: Profile (search summary; page now 404)](https://intercom.help/delphi-ai/en/articles/11629613-profile)

### Inferences
- **Twin page for Wi:** a header (photo, name, credential line, verified badge), "Ask me about" chips, 3-4 starter questions in first person, then the chat.
- **Paid call:** should be a persistent secondary call to action (a sticky bar like Intro's, see section 3) rather than buried. Delphi leaves this gap open, and Wi can fill it.
- **AI label:** Wi should label the twin explicitly, for example "AI twin of X · trained on X's material · X reads these chats". Delphi's soft "isn't replying live" wording is the minimum.

### Gaps
- I did not research superme.ai, Coachvox or Sensay; they ran out of tool budget. I found no visual measurements for Delphi pages.

## 3. Expert marketplaces: card anatomy, profile, booking, pricing, refunds, reviews

### Takeaway
Expert pages converge on a few elements:
- A header with photo, badge, name, a one-line credential, and a star rating with a count (for example "5.0(32)").
- "What to expect" bullets, dated reviews, a three-step "How it works", and FAQ accordions, where refund and reschedule terms live.
- A sticky bottom bar with price, rating and the main call to action.

Medical marketplaces add verified credentials, fee consistency and availability-driven ranking.

### Cited Findings
**Intro.co profile (live page, Dec 2026), top to bottom**
- **Header:**
  - Photo with a heart (favourite) icon.
  - Gold "Top Expert" check badge.
  - Name, plus a one-line headline ("$15M Solopreneur & Creator").
  - Stars "5.0(32)" and social icons.
- **About me:** bio.
- **"What to expect":** "15 minute session" plus 4 bullets.
- **Reviews ("Why it's valuable"):** name, month/year, text, and "More reviews".
- **"How it works":** 3 steps (Find an expert, Book or subscribe, Virtual consultation).
- **FAQ accordion:** covers the guarantee, rescheduling and timezones.
- **Request a time:** "Looking for a time not listed? Tap here to request a time."
- **Sticky booking bar:** "$770 • Session", "5.0(32)", and a "Select times" button with Next.
- **Slot-selection banner:** suggests "selecting 10 or more time slots".
- Source: [intro.co/justinwelsh](https://intro.co/justinwelsh)

**Intro.co policies**
- **Guarantee:** if the first session disappoints, Intro will "make things right".
- **Rescheduling:** at least 48 hours ahead. Later changes carry a fee.
- Source for both: [intro.co/justinwelsh](https://intro.co/justinwelsh)
- **Booking requests:** free, and charged only when the expert confirms, with a card pre-authorisation.
- **Session length:** 15 minutes to 3 hours, mostly 15-60 minutes.
- **Commission:** 30% on marketplace bookings, 10% on bookings the expert brings in.
- Sources for the last three: [Intro FAQ](https://intro.co/faq); [Intro for experts](https://intro.co/experts)

**Zocdoc**
- **Ranking:** puts providers with openings first. Results change as availability changes hour to hour, and can be filtered by availability. — [Zocdoc: How search works](https://www.zocdoc.com/about/how-search-works)
- **Patient Choice badge:** appears on the profile and in search results. Badged providers get 8% more bookings on average. — [Zocdoc Patient Choice](https://zocdoc.com/about/news/zocdoc-launches-patient-choice-program-to-highlight-providers-delivering-a-superior-patient-experience)
- **Sponsored results:** clearly marked "Sponsored Results". — [Zocdoc](https://www.zocdoc.com/about/how-search-works)
- **Unofficial design spec** (not verified against Zocdoc's own materials):
  - Provider card: white, text #242424, border #d8d5df, 12px radius, 20px padding.
  - Primary booking button: violet #3a2b71, 8px radius, 14px × 22px padding.
  - Body text: 16px with line-height 1.5.
  - Pills used for availability and insurance filters.
  - Cards need "visible ratings" and a next-available time.
  - Source: [webdesignhot Zocdoc design.md](https://www.webdesignhot.com/api/design-md/zocdoc.md)

**Practo**
- **Prime badge:** an enhanced listing card for doctors who commit to the listed fees. Fees shown must match what the clinic charges. — [Practo policy](https://www.practo.com/company/book-policy)
- **Verified directory:** Practo describes a directory of "verified information" on more than a lakh doctors. — [Practo about](https://www.practo.com/company/about)
- **Listing fields:** timings, fees, qualifications, experience, and walk-in or appointment. This is a third-party summary. — [TechBloat](https://www.techbloat.com/software/practo-doctor-directory/)

**Cal.com booker**
- **Layouts:** month, week and column views. A switcher sits in the top right, and month view is the default for embeds. The layout can be set per event type or under Settings → Appearance.
- **Timezone:** a selector in the booker's sidebar. It is hidden when the event type locks a timezone.
- Sources: [Cal.com blog: booking layouts](https://cal.com/blog/enhanced-flexibility-take-advantage-of-cal-com-s-multiple-booking-layouts); [Cal.com Booker atom docs](https://cal.com/docs/platform/atoms/booker)

**Topmate**
- **Service menu:** a tiered menu (async question, digital product, 1:1, package), free slots, and a minimum price to filter out casual bookers.
- **Payment and availability:** buyers pay at booking (UPI or card in India), and the expert's calendar sync drives the slots.
- Sources: [Topmate help](https://topmate72420835211887570.freshdesk.com/support/solutions/articles/1070000111276-add-your-services); [Topmate designers](https://topmate.io/for/designers); [Topmate meetings](https://topmate.io/features/meetings)

**MentorCruise**
- I found no public money-back guarantee. A company reply on Trustpilot says discounted monthly-plan calls can't be refunded individually, and refund complaints recur. — [Trustpilot](https://www.trustpilot.com/review/mentorcruise.com?page=2)

### Inferences
- **Wi expert card, in order:** photo, then name + verified badge, then a one-line credential, then "why this expert for your problem" (one line, generated), then ★ rating (count), then "From ₹X · 30 min", then "Next: Tue 4pm", then two actions: [Chat with AI twin (free)] [Book call].
- **Profile page:** follow Intro's order, with a sticky bottom bar showing price, rating and Book. Put the guarantee and reschedule terms in a FAQ and repeat them on the payment step.
- **Ranking and filters:** rank by availability, as Zocdoc does. Use pill chips for filters such as "Available this week".

### Gaps
- I found no exact time-slot chip dimensions. Clarity.fm, Toptal and Superpeer were not covered. Practo's "next available" display is not documented in the sources I found.

## 4. Personal CRM / people graph (search-first)

### Takeaway
Happenstance skips a visual graph. It uses a plain-English search box and a ranked table with three columns: Person (name + role), Thinking (why they match, with evidence), and Mutuals (who holds the tie). Results the user has a path to are labelled as such, and web results are labelled "cold".

### Cited Findings
- **Columns:** Person, Thinking and Mutuals. Example reason: "Directly known. General Partner at Halyard Ventures, seed stage; the portfolio page lists three AI companies."
- **Ranking:** by fit, then relationship strength, which is based on "frequency and recency of email and meetings, in both directions".
- **Result size:** the search returns "the ten who matter, not ten thousand matches".
- **Example queries:** "Who do I know at Figma?" and "Who can introduce me to someone at Stripe?"
- Source: [Happenstance guide](https://happenstance.ai/guides/ai-people-search)
- **Sources and app:** sources include Gmail, Calendar and LinkedIn, but the list varies across sources. The iPhone app saves people to lists and drafts intro messages. — [YC profile](https://www.ycombinator.com/companies/happenstance); [Happenstance LinkedIn how-to](https://happenstance.ai/how-to/find-people-in-your-linkedin-network)

### Inferences
- Wi's Circle should lead with search ("Who in my Circle knows about visas?") and return a ranked list with a reason line and a strength indicator. Wi's Gmail and Calendar data is enough to drive that strength indicator. Any graph view should be optional.

### Gaps
- Clay/Mesh, Dex, Folk and Affinity were not researched, so I did not confirm graph-versus-list patterns beyond Happenstance.

## 5. Task/goal status, plans and reminders shown compactly

### Takeaway
Linear's fixed status categories (Backlog, Unstarted, Started, Completed, Canceled), with custom names inside each, make a good model for Wi's problem status. Sunsama shows planned versus actual time on each task and uses keyboard tags.

### Cited Findings
- **Linear defaults:** Backlog, Todo, In Progress, Done and Canceled, each in a fixed category. Statuses can be reordered within a category, but categories cannot move. The first Backlog status is the default, and duplicates go to Canceled. — [Linear docs: configuring workflows](https://linear.app/docs/configuring-workflows)
- **Sunsama:**
  - Every task gets a time estimate (~ shortcut) and a channel (# shortcut).
  - AI suggests the estimate and the channel.
  - Cards show planned and actual time, and parent tasks show cumulative totals.
  - Sources: [Sunsama help: planned & actual](https://help.sunsama.com/docs/planned-and-actual-times); [Sunsama help: daily planning](https://help.sunsama.com/docs/daily-planning); [Sunsama AI](https://sunsama.com/features/ai)

### Inferences
- **Problem statuses:** Wi could use five fixed categories (New / Planned / In progress / Waiting on expert / Solved, plus Dropped) and show each as a small icon next to the problem title.
- **Compact row:** status icon, title, "Next: reminder Thu 9am", and plan progress "2/4 steps".

### Gaps
- Linear's status-icon drawing (the circle styles) is not described in the docs. Todoist and Motion were not researched.
