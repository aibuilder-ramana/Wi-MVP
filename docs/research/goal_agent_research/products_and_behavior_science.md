# Consumer Goal-Pursuit Products and Behavior-Change Science (for Wi long-running goals)

Research date: 2026-12-06. Items dated older than 2025 are flagged. Every claim carries a source; where a claim could not be found it is in Gaps.

## 1. How consumer goal apps structure goals -> plans -> daily tasks -> check-ins -> feedback, and what retention data is public

### Takeaway
The apps that last combine (a) a small daily unit of action, (b) self-monitoring with feedback, (c) a carefully throttled, personalized reminder channel, and (d) a human or AI coach for check-ins. Public numbers are mostly company-reported; the most rigorous public engineering evidence is Duolingo's notification bandit (small but real lifts: +0.5% DAU, +~2% new-user retention). Duolingo's streak system is at very large scale (10M+ users with 365-day streaks).

### Cited Findings
**Duolingo (streaks + notifications)**
- Q4/FY2025 letter: 52.7M DAU, up 30% YoY from 40.5M; 2026 DAU growth guided at ~20% — [Duolingo investor letter](https://investors.duolingo.com/node/11661/html)
- Q3 2025: surpassed 50M DAU, DAU +36% YoY — [Duolingo press release](https://duolingo.gcs-web.com/news-releases/news-release-details/duolingo-surpasses-50-million-daily-active-users-grows-dau-36)
- More than 10M users have a 365-day streak (disclosed at a January 2026 conference fireside chat, not in a shareholder letter) — [PocketGamer.biz](https://www.pocketgamer.biz/more-than-10-million-duolingo-users-have-a-365-day-streak)
- Q2 2026 letter: one-time "Streak Revival" event in June revived 15.4M learners' streaks, including nearly 8M with no active streak; "current user retention rate" at an all-time high of 84% (as reported in search summary of the letter) — [Duolingo investor static file](https://investors.duolingo.com/static-files/961ce633-3cee-49d0-bd7a-2c63731d45fb)
- Reminders come from a pool of pre-written templates personalized by language and current streak; new templates are tested on a small group first; formerly chosen at random, now chosen by a bandit whose reward is the learner completing a lesson — [Duolingo blog](https://blog.duolingo.com/hi-its-duo-the-ai-behind-the-meme/)
- Novelty effect: brand-new notifications are more persuasive but the effect fades with repetition, so the bandit demotes recently seen reminders, with spacing modeled on the same forgetting curve Duolingo uses for vocabulary — [Duolingo blog](https://blog.duolingo.com/hi-its-duo-the-ai-behind-the-meme/)
- Templates are scored only against notifications eligible for the same type of learner (some only for streak-wager users, some only sent on Mondays) — this is the "sleeping" (conditional eligibility) part — [Duolingo blog](https://blog.duolingo.com/hi-its-duo-the-ai-behind-the-meme/); paper: Yancey & Settles, KDD 2020, "A Sleeping, Recovering Bandit Algorithm for Optimizing Recurring Notifications" (Recovering Difference Softmax) — [paper PDF](https://research.Duolingo.com/papers/yancey.kdd20.pdf)
- Results (2020): +0.5% DAU, +0.4% lessons completed, ~+2% new-user retention — [Eugene Yan summary of Yancey & Settles 2020](https://eugeneyan.com/writing/push/)
- Released dataset: ~200M practice-reminder notifications over ~35 days with template and whether user converted within 2 hours — [Duolingo Research](https://research.duolingo.com/)

**Noom (weight loss, psychology-based)**
- Daily lessons based on CBT principles, food/weight tracking, a personal coach, coach-led peer groups ("Noom Circles"), recipes; Noom Med adds clinician + care coordinator + coach doing progress check-ins and GLP-1 prescription; GLP-1 plans priced ~$79–$129/month (time-sensitive, Noom-published) — [Noom vs LifeMD (Noom blog)](https://www.noom.com/blog/weight-management/noom-vs-lifemd/); [Noom GLP-1Rx](https://www.noom.com/med/glp-1rx/?question=true)
- Company claim: building habits with Noom may help users lose 37% more weight on a GLP-1 (internal analysis, not peer reviewed) — [Noom](https://www.noom.com/?p=26027790)
- Noom-funded RCT (announced 2026): 86.7% of Noom participants retained at 68 weeks vs 86.6% control (trial retention, not organic app retention) — [Noom news](https://www.noom.com/in-the-news/noom-members-kept-losing-weight-a-full-year-after-the-program-ended-largest-ever-noom-randomized-clinical-trial-shows/)
- 2023 cross-sectional survey: 75% maintained >=5% weight loss at 1 year; 49% maintained 10% — [PubMed 37810531 / Obesity Science & Practice](https://pubmed.ncbi.nlm.nih.gov/37810531/)
- Older (2016, secondhand): 35,921 users over ~9 months, 77.9% reported weight loss (Scientific Reports) — reported only via [AOL/secondary article](https://www.aol.com/nutritionists-users-lot-feelings-opinions-171600324.html); Noom also publishes "people who use Noom the most lose the most" — [Noom](https://www.noom.com/in-the-news/people-who-use-noom-the-most-also-lose-the-most-weight/)

**Fitbod (adaptive training plans)**
- Each muscle group carries a recovery % (0–100) based on recent logged training; muscles may take up to 7 days to recover; next workout prioritizes fresher muscles; wearables (Fitbit, Apple Health, Strava) adjust recovery; user can override manually — [Fitbod muscle recovery](https://fitbod.me/blog/muscle-recovery/); [Fitbod help: How Fitbod creates your workout](https://help.fitbod.me/hc/en-us/articles/360004429814-How-Fitbod-Creates-Your-Workout)
- Plan adapts on fitness level, performance history, recovery, equipment, and goals (company material; "4x faster progression" claims unverified) — [Fitbod algorithm](https://fitbod.me/blog/fitbod-algorithm)

**Finch (self-care pet)**
- Users set personal wellness goals; completing one earns energy for a virtual bird; includes mood check-ins, habit tracking, breathing, journaling; free core, ~$9.99/month premium — [Make Tech Easier review](https://maketecheasier.com/finch-habit-tracking-app/); [App Store](https://apps.apple.com/app/id1528595748)
- Explicitly non-punitive: no scolding/shaming for unfinished goals — [Engadget](https://www.engadget.com/apps/this-self-care-virtual-pet-is-helping-me-get-my-act-together-160027169.html)

**HealthifyMe / Ria (India)**
- Ria launched 2017, trained on 150M tracked meals and 10M coach-client message exchanges; Ria 2.0 is generative, multimodal, multilingual; Dec 2025 update added live voice and camera-based food input. Runs inside HealthifyMe's own app (no source says WhatsApp) — [Deccan Herald](https://www.deccanherald.com/business/healthifyme-launches-health-assistant-ria-2029037); [TechCrunch Dec 2025](https://techcrunch.com/2025/12/02/healthify-upgrades-its-ai-assistant-ria-with-real-time-conversation-capabilities)

**Category-level retention (baseline)**
- Popular unguided mental-health apps (2019): median 15-day retention 3.9%, 30-day 3.3%; almost all loss happens in the first two weeks; peer-support (8.9%), tracker (6.1%) and mindfulness (4.7%) apps retained best at day 30 — [Baumel et al., JMIR 2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC6740166)
- Meditation apps: ~90% attrition from app use after one week in naturalistic populations — [JMIR mHealth 2026 (Medito)](https://mhealth.jmir.org/2026/1/e79366)

### Inferences
- Week 1–2 is where nearly all churn happens, so Wi's goal onboarding plus the first two weekly check-ins are the critical retention window.
- Duolingo's lifts from better notification selection are small percentages at huge scale. For Wi, *what* each nudge says and *when* it is sent matter less than having a plan the user actually wants and a reply-able conversational check-in.
- Fitbod's recovery model shows "plan adaptation" as state-based regeneration: next-session content is recomputed from logged state rather than following a fixed calendar. Wi can do the same per goal (e.g., system-design topic coverage %, weight trend).
- Finch and the streak-repair research (Section 4) suggest non-punitive framing after misses.

### Gaps
- No primary-source data found in this pass for Rocky.ai, coach.me, Habitica, Headspace, BetterUp AI coaching, MyFitnessPal plan/retention mechanics; searches returned nothing usable. Noom's color-coded food system status in 2026 unconfirmed.
- Duolingo's KDD paper text could not be extracted (PDF image/403 on ACM); lift numbers come via Eugene Yan's summary. Exact eligibility rules (e.g., when Duolingo stops reminding inactive users) not confirmed.

## 2. How general AI assistants handle recurring / long-running tasks (limits, cadence, proactivity)

### Takeaway
All major assistants now have scheduled prompts, but they are capped (3–15 active in ChatGPT, 10 in Gemini scheduled actions, 50 in Gemini Spark) and are "run this prompt at time T" primitives, not goal objects with plan/progress state. Proactivity (ChatGPT Pulse) is a daily digest of cards, not a coach that tracks commitments. That leaves an opening for a goal-native agent.

### Cited Findings
- ChatGPT scheduled tasks: active-task caps per plan currently 3 (Free/Go), 5 (Plus), 10 (Business/Edu), 15 (Pro/Enterprise); at the cap you must pause/delete; tasks also consume plan usage limits; caps have changed over time — [OpenAI Help: Scheduled tasks in ChatGPT](https://help.openai.com/en/articles/10291617-scheduled-tasks-in-chatgpt)
- Users complain about Plus's 5-task limit and ask for 10+ — [OpenAI community feature request](https://community.openai.com/t/feature-request-increase-plus-scheduled-task-limit/1394769); [community thread](https://community.openai.com/t/recurring-task-limitations-are-counterintuitive/1391695.md)
- ChatGPT Pulse (launched 25 Sep 2025, Pro on mobile first, Plus "soon"): runs overnight research from memory, chat history, feedback and connectors (Gmail, Calendar), delivers ~5–10 visual cards next morning; thumbs up/down steering; users can request topics; OpenAI says it needs to get more efficient before wider rollout — [OpenAI: Introducing ChatGPT Pulse](https://openai.com/index/introducing-chatgpt-pulse/); [TechCrunch](https://techcrunch.com/2025/09/25/openai-launches-chatgpt-pulse-to-proactively-write-you-morning-briefs); [Bloomberg](https://www.bloomberg.com/news/articles/2025-09-25/chatgpt-feature-offers-users-a-personalized-daily-briefing)
- Gemini scheduled actions: up to 10 active at a time; pause/resume/delete; available on Google AI Pro/Ultra and qualifying Workspace plans — [Google Help: Schedule actions in Gemini Apps](https://support.google.com/gemini/answer/16316416?hl=en-GB); [Google blog](https://blog.google/products-and-platforms/products/gemini/scheduled-actions-gemini-app/)
- Gemini Spark schedules: up to 50 active schedules — [Google Help: Gemini Spark schedules](https://support.google.com/gemini/answer/17094710)
- Claude Cowork scheduled tasks (launched ~25 Feb 2026): all paid plans; each run is its own Cowork session; run remotely even when the computer sleeps (unless they need local files); managed from sidebar; local tasks auto-migrate to cloud on several plans — [Claude Help Center](https://support.claude.com/en/articles/13854387-schedule-recurring-tasks-in-claude-cowork); [TechRadar](https://www.techradar.com/pro/claude-cowork-can-now-handle-all-your-recurring-work-tasks); [Impress Watch (launch date)](https://www.watch.impress.co.jp/docs/news/2088847.html)
- Manus scheduled tasks: any task can be scheduled, limit depends on plan; "Scheduled Tasks 2.0" (May 2026) keeps recurring runs attached to the same task context (instructions, files, history), available to all users — [Manus docs](https://www.manus.im/docs/features/scheduled-tasks); [Manus blog](https://manus.im/en/blog/manus-schedules)

### Inferences
- The industry pattern is a "scheduled prompt" that re-runs without durable goal state. Manus 2.0 shows the shift toward recurring runs that keep context. Wi's design should go further: one goal record (plan, milestones, metrics, check-in cadence, history) that every check-in reads and updates.
- Hard caps (5–15) are cost controls. Wi needs its own per-user cap and budget (cf. Wi's $5/day LLM cap) so check-ins are cheap: template/fast-tier for routine pings, larger model only for weekly plan reviews.
- Pulse uses thumbs feedback to steer proactive content, which is a cheap explicit feedback loop Wi can copy with WhatsApp buttons.

### Gaps
- No usable sources found for Lindy recurring agents, Pi, Replika or Character.AI proactive check-ins (search returned nothing). Whether Pulse is now on Plus/Free as of Dec 2026 was not confirmed.

## 3. WhatsApp / messaging-based health and coaching bots

### Takeaway
WhatsApp bots reach huge numbers fast in India (MyGov Corona Helpdesk ~17–25M users), but published evidence for WhatsApp *coaching* is thin. The one recent Indian study found AI-personalized WhatsApp messages no better overall than static ones.

### Cited Findings
- MyGov Corona Helpdesk (built by Haptik, majority-owned by Reliance Jio, with MyGov/MoHFW, Mar 2020): 1.7 crore users in 10 days; >2 crore in ~2 weeks; later >25M users and >36M queries — [Digit](https://www.digit.in/?p=93604); [Deccan Herald](https://www.deccanherald.com/india/whatsapp-chatbot-mygov-corona-helpdesk-sees-over-2-crore-users-821652.html); [IndiaAI case study](https://indiaai.gov.in/case-study/india-s-ai-enabled-covid-19-helpdesk-to-suppress-misinformation); [TechCrunch 2020](https://techcrunch.com/2020/03/21/india-whatsapp-mygov-corona-helpdesk-bot/)
- WHO Health Alert on WhatsApp (Praekelt.org + Turn.io, Mar 2020) passed 10M users in three days — [WHO](https://www.who.int/News-Room/Feature-Stories/Detail/Who-Health-Alert-Brings-Covid-19-Facts-To-Billions-Via-Whatsapp); [Devex](https://www.devex.com/news/how-whatsapp-became-the-tool-of-choice-for-whos-covid-19-messaging-97910)
- ASHABot (Microsoft Research, early 2024): LLM-powered, experts-in-the-loop WhatsApp chatbot for community health workers in India — [Microsoft Research](https://www.microsoft.com/en-us/research/?p=1141120)
- mDiabetes, rural Karnataka (JMIR 2025): 1,048 adults; control got static WhatsApp prevention messages; intervention got messages twice a week personalized by reinforcement learning from user feedback. Both improved diabetes-prevention behaviors with similar effectiveness; a preprint reported AI was better for physical activity. Design is quasi-experimental pre-post in the published version, randomized per preprint — [JMIR 2025](https://www.jmir.org/2025/1/e79283); [PMC](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12717508/)
- mDiab (India; Chennai, Bengaluru, Delhi): RCT of app + weekly health-coach calls for weight loss (protocol; outcome not retrieved) — [Research protocol PMC5743924](https://pmc.ncbi.nlm.nih.gov/articles/PMC5743924)

### Inferences
- Messaging wins on reach and zero install friction; the Karnataka result suggests clever personalization of broadcast messages adds little. The value is more likely in two-way check-ins (user reports progress, bot adapts) than in better one-way nudges.
- Twice-weekly cadence was used for a long-running prevention program without reported fatigue issues; that is a reasonable default for slow goals (weight), versus daily for skill drills.

### Gaps
- No primary data found on Jio-specific consumer health bots, HealthifyMe WhatsApp usage, or WhatsApp-native coaching retention curves. WhatsApp Business policy constraints (24h customer-service window, paid template messages for proactive pings) were not researched here but strongly affect check-in design.

## 4. Behavior-change science foundations

### Takeaway
The best-supported ingredients for digital coaching are goal setting + self-monitoring + feedback (control-theory cluster), plus if-then implementation intentions (d = 0.65). Prompts work but habituate fast, so they should be sparse and tailored (HeartSteps: +66% steps initially, effect decays). Habits take a median ~59–66 days with huge variance (4–335 days), so plans must span months. SMART goals are over-used; open/challenging goals are a valid alternative. Broken streaks hurt persistence unless repairable.

### Cited Findings
**BCT Taxonomy v1**
- 93 BCTs in 16 hierarchical clusters, built by Delphi with 14 experts rating 124 BCTs from six classification systems; cluster 1 "Goals and planning" (goal setting behavior/outcome, problem solving, action planning, ...), cluster 2 "Feedback and monitoring" — [Michie et al. 2013, Ann Behav Med 46(1):81–95](https://pubmed.ncbi.nlm.nih.gov/23512568/); [BCTT summary](https://sph.uth.edu/research/centers/cchi/assets/docs/Behavior%20Change%20Technique%20Taxonomy%20(BCTT)%20Summary%20ENGLISH.pdf)
- Digital interventions for NCD risk factors: strong evidence that feedback and monitoring, goal setting, social support and credible source increase effectiveness — [PMC8365685](https://pmc.ncbi.nlm.nih.gov/articles/PMC8365685)
- Self-monitoring combined with other control-theory BCTs (goal setting, feedback) is more effective for physical activity and healthy eating (Michie et al. 2009, cited) — [PMC7429262](https://pmc.ncbi.nlm.nih.gov/articles/PMC7429262)
- Caveat: meta-review found no BCT consistently related to better outcomes; a meta-regression found goal setting, social incentive and graded tasks helped while inconsistent self-monitoring did not — [UCL kax029](https://discovery-pp.ucl.ac.uk/id/eprint/1571786/8/kax029.pdf); [White Rose obr.13258](https://eprints.whiterose.ac.uk/174303/1/obr.13258.pdf)

**Implementation intentions**
- Gollwitzer & Sheeran 2006 meta-analysis: 94 independent tests (>8,000 participants), d = 0.65 on goal attainment vs goal-intention-only controls — [Konstanz record](https://kops.uni-konstanz.de/entities/publication/2e749bfb-8533-437c-8203-7e788c910c5f); [NCI construct page](https://cancercontrol.cancer.gov/brp/research/constructs/implementation-intentions); [Frontiers review](https://www.frontiersin.org/articles/10.3389/fnhum.2015.00395/full)

**JITAI framework**
- Nahum-Shani et al. 2018 (Ann Behav Med): JITAI elements = distal outcome, proximal outcomes, decision points (when a decision is made), intervention options, tailoring variables (person info used to decide when/how), decision rules (which option, to whom, when) — [PMC5364076](https://pmc.ncbi.nlm.nih.gov/articles/PMC5364076); [OUP](https://academic.oup.com/abm/article/52/6/446/4733473)
- Newer work treats a tailoring variable as including assessment times, decision times and cutoffs, chosen empirically — [arXiv 2506.03054](https://arxiv.org/pdf/2506.03054v3)

**Micro-randomized trials / HeartSteps**
- HeartSteps MRT (42 days): suggestions randomized at 5 daily decision points (morning commute, lunch, mid-afternoon, evening commute, after dinner); proximal outcome = steps in next 30 min; ~2 suggestions/day targeted to limit burden and habituation — [PMC6401341](https://pmc.ncbi.nlm.nih.gov/articles/PMC6401341); [PubMed 30192907](https://pubmed.ncbi.nlm.nih.gov/30192907/)
- Any suggestion vs none initially +66% (167 steps) in the 30-min window, diminishing over time; averaged over study, walking suggestions +24% (59 steps); anti-sedentary suggestions no detectable effect. A separate abstract reports a 14% (35 steps, p=.06) average for any suggestion — the analysis framing differs — [PubMed 30192907](https://pubmed.ncbi.nlm.nih.gov/30192907/)
- Workplace well-being app MRT: sending a tailored push notification increased proximal app engagement — [PMC6293241 "To prompt or not to prompt?"](https://pmc.ncbi.nlm.nih.gov/articles/PMC6293241)

**Notification frequency / fatigue**
- Pinterest: cut notification volume 6–24% while CTR rose 11–31% and engagement 1–3%; core users got fewer emails with no DAU loss, marginal users got more and engaged more; unsubscribe effects measured with 4-week delay — [Eugene Yan summary of Zhao et al. 2018](https://eugeneyan.com/writing/push/)
- Twitter: personalized push caps raised DAU 0.62% (iOS)/0.39% (Android) with insignificant reachability loss; labels collected over 2 months to capture desensitization — [Eugene Yan summary](https://eugeneyan.com/writing/push/)
- Patient-education apps: effectiveness reported as 78% when >= 1 push notification/week (narrative review, no meta-analysis) — [PubMed 32281936](https://pubmed.ncbi.nlm.nih.gov/32281936/)
- Individualized-content reminders had positive adherence effects across health domains; mean adherence 56% — [PMC9092233](https://pmc.ncbi.nlm.nih.gov/articles/PMC9092233)
- Most push-interruption studies are observational, small, uncontrolled — [JMIR mHealth 2018 e10123](https://mhealth.jmir.org/2018/11/e10123)

**Streaks / loss aversion**
- Silverman & Barasch 2023 (J Consumer Research): people treat keeping a streak as a goal in itself; highlighting a broken streak reduces persistence; the effect weakens if the streak can be repaired and is stronger when the user feels personally responsible for the break — [CU Boulder](https://www.colorado.edu/business/faculty-research/2023/04/19/or-track-how-broken-streaks-affect-consumer-decisions); [INSEAD Knowledge](https://knowledge.insead.edu/marketing/consumer-streaks-are-motivating-key-keeping-them-alive)
- "What-the-hell effect": after a lapse, people may abandon the goal entirely; reserves/buffers help (Sharif & Shu, OBHDP 2019) — [UCLA PDF](https://anderson-review.ucla.edu/wp-content/uploads/2021/03/Sharif-Shu_EmergencyReserveFailure_OBHDP2019.pdf)

**SMART goals**
- Swann et al. (Health Psychology Review 2023, 17(2):211–226): SMART is not based on theory, not consistent with evidence, ignores goal type; likely gives sub-optimal outcomes; critique favors considering open goals ("how many times can I exercise this week?") and challenging goals — [PubMed 35094640](https://pubmed.ncbi.nlm.nih.gov/35094640/); 2026 ESSA expert statement also flags over-reliance on SMART — [PubMed 41507513](https://pubmed.ncbi.nlm.nih.gov/41507513/)

**Habit formation time**
- Lally et al. 2010: median 66 days to 95% of automaticity plateau, range 18–254, among 39 well-modelled participants — [BPS Research Digest](https://www.bps.org.uk/research-digest/how-make-habit-stick)
- Singh et al. 2024 systematic review (20 studies, 2,601 participants): medians 59–66 days, means 106–154 days, individual range 4–335 days; refutes the "21 days" myth — [PMC11641623](https://pmc.ncbi.nlm.nih.gov/articles/PMC11641623/); [PubMed 39685110](https://pubmed.ncbi.nlm.nih.gov/39685110/)

### Inferences
- Map to Wi: goal setting + action planning (goal intake/plan), self-monitoring (user reports in check-ins), feedback on behavior (weekly summary), prompts/cues (scheduled pings), graded tasks (progressive plan), problem solving (when user misses: ask about the barrier and replan), and implementation intentions ("When <cue>, I will <action>").
- JITAI framing for Wi: decision points = scheduled check-in slots per goal; tailoring variables = recent response/no-response, progress vs plan, calendar busyness, time zone/quiet hours; options = send/skip/shorten/replan; rules = for example, skip if the user already reported today, back off after N ignored pings.
- Default to about 1 prompt per goal per day at most for daily-practice goals and 1–2 per week for slow goals, with novelty rotation and backoff, so per-user load stays bounded across multiple goals.
- Plans should be framed over at least 8–10 weeks, with explicit "rest/skip day" allowances (streak repair, emergency reserves) so that a missed day does not trigger abandonment.

### Gaps
- Did not retrieve primary effect sizes for SMART-vs-open goals, nor any dose-response meta-analysis of notification frequency and habituation for health apps (search found none). HeartSteps v2/v3 (bandit-based) results not retrieved.

## 5. Common failure modes (drop-off, over-notification, rigid plans, week-2 churn)

### Takeaway
Most attrition happens in the first 1–2 weeks. Nudge effects decay with repetition. Broken streaks and visible failure drive abandonment. More notifications are not better for engaged users, but can help marginal users.

### Cited Findings
- Retention at day 15 (3.9%) ~= day 30 (3.3%): nearly all loss in first two weeks — [Baumel et al. 2019](https://pmc.ncbi.nlm.nih.gov/articles/PMC6740166)
- ~90% attrition from meditation-app use after one week in naturalistic use — [JMIR mHealth 2026](https://mhealth.jmir.org/2026/1/e79366)
- mHealth use tends to decline over time; tools often abandoned — [JMIR 2024 e50508](https://jmir.org/2024/1/e50508/PDF)
- Suggestion effects decline over the study (habituation) — [HeartSteps, PubMed 30192907](https://pubmed.ncbi.nlm.nih.gov/30192907/)
- Novelty of notification copy fades with repetition — [Duolingo blog](https://blog.duolingo.com/hi-its-duo-the-ai-behind-the-meme/)
- Highlighting broken streaks lowers persistence; repair options help — [CU Boulder / Silverman & Barasch 2023](https://www.colorado.edu/business/faculty-research/2023/04/19/or-track-how-broken-streaks-affect-consumer-decisions)
- Reducing volume for engaged users kept DAU flat and raised CTR — [Eugene Yan / Pinterest](https://eugeneyan.com/writing/push/)
- Rigidity counter-example: Fitbod recomputes each workout from recovery state and logged performance instead of a fixed plan — [Fitbod help](https://help.fitbod.me/hc/en-us/articles/360004429814-How-Fitbod-Creates-Your-Workout)

### Inferences
- Wi should treat "no reply to 2–3 consecutive check-ins" as a signal to back off and send one low-effort "pause / adjust / drop this goal?" message (fits Wi's existing [Finish it][Drop it] open-items buttons), not to escalate.
- Week-1/Week-2 check-ins should include a quick win and a plan right-sizing question ("too much / about right / too little").

### Gaps
- No public week-by-week drop-off curves for Noom, Fitbod, Finch or AI coaching apps were found; no public data on churn for LLM-based coaching bots specifically.
