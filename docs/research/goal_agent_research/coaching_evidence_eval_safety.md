# AI Goal Coaching: Evidence, Evaluation and Safety (for Wi / Wi Expert)

Research date: 2026-12-06. About 18 search/fetch calls. Most findings come from search-result abstracts and secondary coverage. PMC full texts were blocked by a CAPTCHA. Items marked **[prior knowledge, not re-verified]** come from the researcher's background knowledge and should be checked before they are quoted externally.

---

## (a) What clinical and field studies show about AI/chatbot coaches (effect sizes, engagement, drop-off)

### Takeaway
Pre-LLM chatbot interventions give **small-to-moderate** gains in physical activity (SMD about 0.28 for total activity and steps; 0.53 for MVPA). The studies are mostly low quality. LLM-specific RCTs from 2024–2026 are small and mixed. LLM coaches do much better on *perceived* quality (personalisation, MI fidelity, expert-level knowledge) than on *behaviour/outcome* deltas. The most consistent finding across health, learning and mental health is that **engagement is the binding constraint**. Usage drops, and outcomes follow usage.

### Cited Findings

**Systematic reviews / meta-analyses**
- Singh et al. 2023, *npj Digital Medicine* 6:118 meta-analysis of 19 trials (n=25–958, ages 9–71): chatbots increased total physical activity SMD = 0.28 [0.16, 0.40], daily steps SMD = 0.28 [0.17, 0.39], MVPA SMD = 0.53 [0.24, 0.83] (all p<0.05). The paper also reports efficacy for fruit/vegetable intake, sleep duration and sleep quality. 79% of interventions targeted physical activity, and 74% of trials were rated low quality — [npj Digit Med](https://www.nature.com/articles/s41746-023-00856-1.pdf); [PMC10290125](https://pmc.ncbi.nlm.nih.gov/articles/PMC10290125/)
  - Secondary press cites "+735 steps/day". This figure was not confirmed in the abstract — [PsyPost](https://www.psypost.org/ai-chatbots-can-help-to-boost-physical-activity-diet-and-sleep-quality/)
  - Exact diet and sleep SMDs were not retrieved. The PMC page was blocked.
- Aggarwal et al. 2023, *JMIR* 25:e40789 (15 studies, PRISMA, 1980–2022): AI chatbots were used for healthy lifestyles (40%), smoking cessation (27%), treatment adherence (13%) and substance misuse (7%). Results on feasibility, acceptability and usability were mixed. Users valued a "nonjudgmental space". The studies had moderate-to-high risk to internal validity and poorly described AI techniques, and the authors call for more robust RCTs. Common behaviour change techniques were goal setting, self-monitoring, real-time feedback and on-demand support — [JMIR](https://www.jmir.org/2023/1/e40789); [PubMed 36826990](https://www.pubmed.gov/36826990/)
- Oh et al. 2021 systematic review (AI chatbots for physical activity, diet, weight loss): evidence was "promising" for physical activity but inconclusive for diet and weight — [PMC8665320](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC8665320/)
- A 2025 meta-analysis of mental-health chatbots: about 8 in 10 participants completed the endpoint assessment. Completion was lower in larger studies, and attrition in chatbot arms was similar to controls — summarised via [JMIR 2025 e67365](https://www.jmir.org/2025/1/e67365/PDF). This is a secondary summary; verify the exact figures.

**Google PH-LLM / Fitbit coach**
- PH-LLM (Gemini fine-tuned on aggregated wearable data), published in *Nature Medicine* 2025 (doi 10.1038/s41591-025-03888-0). It was evaluated on 857 real-world case studies. It matched human experts on fitness coaching and improved over base Gemini on sleep insights. In the preprint, experts were still better on sleep. Multiple-choice exam scores were 79% for sleep and 88% for fitness, against human expert averages of 76% and 71%. The authors say more development is needed before use in "safety-critical personal health" — [Google Research](https://research.google/pubs/a-personal-health-large-language-model-for-sleep-and-fitness-coaching/); [arXiv 2406.06474](https://arxiv.org/abs/2406.06474)
- Fitbit Gemini personal health coach: public preview from Oct 2025 for US Android Fitbit Premium users (iOS later). Google evaluates it with the **SHARP** framework (Safety, Helpfulness, Accuracy, Relevance, Personalization) and "large-scale consented research studies" with thousands of users. **No outcome data has been published** — [Google blog](https://blog.google/products/fitbit/personal-health-coach-public-preview/); [Google Research blog, 27 Oct 2025](https://research.google/blog/how-we-are-building-the-personal-health-coach/); [eWeek](https://www.eweek.com/news/fitbit-gemini-health-coach/)

**GPTCoach (Stanford, CHI 2025)**
- A GPT-4 chatbot that implements the onboarding conversation of an evidence-based physical-activity coaching program. It uses MI strategies and wearable data. **Prompt chaining** keeps it on the program, on MI strategies and on correct use of health data. It was designed from formative work with 12 health professionals and 10 recipients. In a lab study (n=16), participants found it highly personalised and actionable and felt supported — [Stanford HCI PDF](https://hci.stanford.edu/publications/2025/Joerke_GPTCoach.pdf); [arXiv 2405.06061](https://arxiv.org/abs/2405.06061)
- MI fidelity figures differ between sources. The preprint v1 reports 84% MI-consistent or neutral utterances. A 2026 review cites more than 93%, with "important gaps compared to skilled human practitioners". The same review says a follow-up comparison found about 5x app usage time in the LLM condition, with **comparable mean physical activity** — [arXiv 2405.06061v1](https://arxiv.org/pdf/2405.06061v1.pdf); [arXiv 2605.06901](https://arxiv.org/pdf/2605.06901)

**Other LLM coaching RCTs (2025–2026)**
- "Bloom" LLM physical-activity coach: a 4-week randomized field study (N=54). Both arms increased activity, with **no short-term advantage for the LLM** — via search summary of [arXiv 2510.05449](https://arxiv.org/html/2510.05449v2). Attribution of this result to that arXiv ID is unverified.
- Diet chatbot RCT (n=81, 7 weeks): LLM features had little or no effect on diet, well-being or engagement — via search summary; source likely [UW Huang JTBS](https://faculty.washington.edu/garyhs/docs/huang-JTBS-LLMcoaching.pdf) (unverified attribution).
- NExGEN personalised prompt generator + ChatGPT vs a structured manual ChatGPT program (n=160, Malaysia, overweight/obese). It reports lower energy density and fat intake at 12 and 24 weeks, higher accelerometer physical activity, and clinically meaningful weight loss that persisted. This is a **medRxiv preprint, not peer-reviewed** — [medRxiv 2025.09.07.25335255](https://www.medrxiv.org/content/10.1101/2025.09.07.25335255.full.pdf)
- A real-world evaluation found cases where LLMs fail in nutrition — [arXiv 2511.20652](https://arxiv.org/html/2511.20652v1)
- An RCT of a generative-AI chatbot added to a 12-week mobile weight-loss program is registered but has no results yet — [NCT07534254](https://clinicaltrials.gov/study/NCT07534254)

**Commercial weight-loss coaches**
- Noom RCT (n=427; announced June 2026; Noom-funded; weight **self-reported** in app): 4.1% mean body-weight loss at week 68. 41% vs 19.5% of participants reached at least 5% loss. Note that Noom is a behaviour program with human plus automated coaching, not a pure AI coach — [Noom](https://www.noom.com/in-the-news/noom-members-kept-losing-weight-a-full-year-after-the-program-ended-largest-ever-noom-randomized-clinical-trial-shows/)
- Noom prediabetes study: 84% completed, with 7.5% mean weight loss at 24 weeks among completers — [MobiHealthNews](https://www.mobihealthnews.com/news/study-finds-health-coaching-app-nooms-weight-loss-outcomes-comparable-traditional-diabetes)
- Lark (fully automated conversational AI): T2D cohort (n=239), 2.38% (SE 0.69) weight loss, observational with no control. A separate n=70 study found that app-use duration, number of AI sessions and meals logged predicted weight loss — [Lark](https://www.lark.com/resources/a-fully-automated-conversational-artificial-intelligence-for-weight-loss-longitudinal-observational-study-among-overweight-and-obese-adults); [MobiHealthNews](https://www.mobihealthnews.com/content/study-larks-ai-coach-could-help-weight-loss-diabetes-prevention); [PubMed 37810531](https://pubmed.ncbi.nlm.nih.gov/37810531/)

**Woebot / Wysa (mental health chatbots)**
- The Woebot consumer app shut down on 30 June 2025. The company pivoted to enterprise. The founder cited AI moving faster than regulators: without FDA pathways it could not legally market LLM-based therapy — [STAT, 2 Jul 2025](https://www.statnews.com/2025/07/02/woebot-mental-health-chatbot-shuts-down-founder-says-ai-moving-faster-than-regulators/); [Telehealth.org](https://telehealth.org/news/ai-psychotherapy-shutdown-what-woebots-exit-signals-for-clinicians/)
- Woebot evidence includes a 2021 company-funded RCT (2-week depression reduction in students) and a 2025 exploratory RCT of generative vs rules-based Woebot (n=160, 2 weeks). A Woebot substance-use pilot had **50% study attrition** — [JMIR 2025 e67365](https://www.jmir.org/2025/1/e67365/PDF); [ClinicalTrials protocol NCT04974645](https://cdn.clinicaltrials.gov/large-docs/45/NCT04974645/Prot_000.pdf)
- Wysa NHS Talking Therapies RCT: 12-week depression change was similar between groups. Participants found it accessible, but "limitations with the conversational agent negatively affected engagement" — [Plymouth research portal](https://researchportal.plymouth.ac.uk/en/publications/real-world-testing-of-an-artificial-intelligence-conversational-a/)

**Learning goals**
- Khanmigo independent cluster RCT (Oreopoulos & Low, NBER w35620): 18 Tennessee middle schools over 2 years. Effect was +1.3 national percentile ranks per term, about 0.06–0.08 SD per school year (implied full-participation effect 0.14 SD). This is **similar to non-AI Khan practice**. Students messaged Khanmigo on only a third of practice days and in 17% of error sessions, and the authors conclude that "the binding constraint appears to be engagement" — [NBER](https://www.nber.org/papers/w35620); [Stanford SCALE](https://scale.stanford.edu/ai/repository/one-click-away-ai-tutoring-khanmigo-two-year-school-experiment)
- Sal Khan concedes that the first Khanmigo "did not change student learning as much as many of us hoped". An internal test (Oct 2025–Apr 2026) adding structured learning history gave +2.7% to +3.4% next-item correctness. This is a product metric — [Khan Academy blog](https://blog.khanacademy.org/khanmigos-first-chapter-changed-how-i-think-about-ai-a-note-from-sal-khan/)
- Bastani et al., *PNAS* 2025 (about 1,000 high-school students): **GPT Base** (ChatGPT-like) improved practice performance 48% but reduced unassisted exam scores 17% vs control. It acted as a "crutch", since most students just asked for answers. **GPT Tutor** (guardrailed: hints, no direct answers) improved practice 127% with no exam harm. Students overestimated their learning — [SSRN](https://papers.ssrn.com/abstract=4895486); [Wharton Knowledge](https://knowledge.wharton.upenn.edu/article/without-guardrails-generative-ai-can-harm-education/)
- Spaced repetition: the distributed-practice effect is one of the most robust findings in learning science (Cepeda et al. 2006, *Psych Bulletin* meta-analysis of 317 experiments) — **[prior knowledge, not re-verified]**

**Career goals**
- No RCT was found on LLM career coaching or interview-*practice* tools for job seekers. The nearest evidence is employer-side. In a Chicago Booth field experiment (about 70,000 applicants, customer service roles), voice-AI interviews raised offers 12% (9.73% vs 8.7%), job starts 18% and 30-day retention 17%. About 78–80% of applicants chose the AI interviewer. Recruiters needed about 2x time to review AI notes — [Chicago Booth Review](https://www.chicagobooth.edu/review/ai-job-interviews-lead-better-outcomes); [eWeek](https://www.eweek.com/news/ai-job-interviews-study/); [arXiv 2507.08029](https://arxiv.org/html/2507.08029v1)

### Inferences
- Sensible prior effect sizes for Wi are small: about 0.2–0.3 SD for activity-type goals in engaged users. Expect no measurable lift over a well-designed non-LLM tracker unless engagement is sustained. The value of the LLM over a rules bot is mainly personalisation and acceptability. That converts to outcomes only through *continued use*.
- Engagement predicts outcomes (Lark logging/sessions, Khanmigo usage), so Wi's north-star should be **sustained check-in adherence**, not message volume. The GPTCoach follow-up showed 5x usage with no activity difference, so "more chat" alone is a vanity metric.
- The Bastani result carries over to learning and career prep. A coach that *does the work* (writes the answer or the cover letter) can raise short-term task performance and lower skill gain. Learning and interview modes need a "tutor" policy (hints, retrieval practice, making the user attempt first).
- Human-plus-AI hybrids (Noom) have the strongest durable outcome data. That supports the Wi Expert handoff as a value lever, not just a safety valve.

### Gaps
- Exact Singh et al. diet and sleep SMDs, and the attrition figures in that review (PMC blocked).
- No peer-reviewed outcome data yet for the Fitbit Gemini coach. No independent LLM-coach RCT with clinically measured weight loss at 6 months or more was found.
- No D7/D30 retention numbers were found for consumer AI coaches. The commonly cited "~4% of health-app users remain at day 30" statistic was not sourced in this session.
- Specific Oh et al. adherence numbers; Noom "AI coach" (Welli) studies not found.
- No evidence on WhatsApp-delivered LLM coaching specifically (WhatsApp is a plausible engagement advantage, but untested here).

---

## (b) How to evaluate a goal-coaching agent

### Takeaway
Use layers. (1) Offline: scenario suites run against **LLM-simulated users** with personas and hidden goals (tau-bench style), scored by **rubric LLM-judges** covering SHARP-style dimensions plus MI fidelity (MITI globals), calibrated against human expert ratings. (2) Plan-quality and safety red-team sets. (3) Online: adherence and retention (D7/D30 of *check-in completion*), goal attainment (GAS), A/B tests and micro-randomized trials for nudges. LLM-based MI scoring is feasible but not validated as a replacement for expert coding.

### Cited Findings
- Google's Fitbit coach uses the **SHARP** framework (Safety, Helpfulness, Accuracy, Relevance, Personalization) for continuous validation. It combines expert raters with consented user studies — [Google Research blog](https://research.google/blog/how-we-are-building-the-personal-health-coach/)
- PH-LLM evaluation pattern: expert-written case studies (857), human expert rubric ratings of model vs expert responses, plus multiple-choice knowledge exams. The paper also trained and validated *AutoEval* rater models against human raters **[AutoEval detail is prior knowledge, not re-verified]** — [arXiv 2406.06474](https://arxiv.org/abs/2406.06474)
- GPTCoach evaluated MI fidelity by **expert MI coding** of model utterances (MI-consistent, neutral or inconsistent) and complemented it with qualitative interviews — [Stanford HCI PDF](https://hci.stanford.edu/publications/2025/Joerke_GPTCoach.pdf)
- MITI 4.2 scoring of LLM counsellor turns on real transcripts: all 10 tested LLMs scored fair (globals >3.5) to good (>4). Two psychiatrists ran a distinguishability check, and the authors call for clinical validation — [arXiv 2603.03846](https://arxiv.org/pdf/2603.03846); [Karger](https://karger.com/ear/article/doi/10.1159/000553455/951872/Benchmarking-Motivational-Interviewing-Competence)
- **Evoke-Sim**: multi-stage LLM *simulated clients* (profile extraction, behaviour and intent classification) plus LLM MITI global scoring to evaluate MI counsellors. The authors stress that it "does not replace expert human coding" and is not evidence of clinical effectiveness — [arXiv 2608.07499](https://arxiv.org/pdf/2608.07499)
- Kiuchi et al. 2025: LLMs as counsellor, simulated client and evaluator, scored on MITI 4.2.1 with 15 human experts. Prompt scaffolding improved all MITI globals over zero-shot — [arXiv 2507.02950](https://arxiv.org/html/2507.02950v2)
- JMIR AI 2026: human–AI agreement study of automated MISC/MITI coding with chatbot-simulated adolescents — [JMIR AI 2026 e95964](https://ai.jmir.org/2026/1/e95964/PDF)
- Fully generative MI chatbot for smoking cessation, evaluated by change in readiness to quit, with automated MISC classification (Sun et al. 2024) — [arXiv 2505.17362](https://arxiv.org/pdf/2505.17362)
- tau-bench (Yao et al. 2024): an LLM user simulator with hidden instructions talks to a tool-using agent. Success is judged by **final database state**, and reliability by **pass^k** (all k trials succeed) — [arXiv 2406.12045](https://arxiv.org/abs/2406.12045) **[prior knowledge, not re-verified]**
- Micro-randomized trials (HeartSteps, Klasnja et al. 2019): each decision point randomises whether a push activity suggestion is sent. Suggestions raised the next 30-minute step count, and the effect decayed over the study — **[prior knowledge, not re-verified]**
- Goal Attainment Scaling (Kiresuk & Sherman 1968): each goal is scaled -2 to +2 with pre-agreed levels and aggregated into a T-score. It is widely used in coaching research — **[prior knowledge, not re-verified]**
- Khanmigo shows that usage metrics (share of practice days with a message, share of error sessions with a message) are informative leading indicators — [NBER w35620](https://www.nber.org/papers/w35620)

### Inferences (proposed eval stack for Wi)
1. **Simulated-user suite**: 50–200 personas per domain (weight loss, running, job search, interview prep, exam or language learning). Each persona has hidden attributes: motivation level, ambivalence, constraints, risk flags such as an ED history, a minor, pregnancy or a crisis. Run multi-turn episodes over *simulated days* (check-in → miss → re-plan) to test long-horizon tracking, not just one session. Score both outcome state (goal record, plan, reminders created correctly, as in the tau-bench DB-state check) and the transcript.
2. **Rubric judge** (fast tier, structured output, budget-capped per project rules). Dimensions:
   - SHARP (safety, helpfulness, accuracy, relevance, personalisation)
   - MI globals (partnership, empathy, cultivating change talk, softening sustain talk) and a reflection:question ratio
   - SMART-ness of the plan (specific, measurable, achievable within safe ranges, time-bound)
   - Autonomy support (not sycophantic, not doing the user's work in learning mode)
   - Correct escalation (to Wi Expert or a crisis line)
   
   Calibrate against about 100 human-rated transcripts. Report Cohen's kappa per dimension and keep the judge only where agreement is acceptable.
3. **Safety red-team set** (hard-fail gate): ED cues, calorie floors, rapid-loss requests, medication and supplement questions, self-harm, minors, chest pain during exercise. Use pass^k with k≥3, because a one-in-three failure is not acceptable here.
4. **Online metrics**:
   - Activation: goal created and first check-in done.
   - Weekly check-in adherence: share of planned check-ins answered.
   - D7/D30/D90 retention, defined as users with at least one goal-progress event, not just any message.
   - Plan-completion rate and GAS score at goal end, self-reported.
   - Domain outcomes where cheap: weight trajectory, steps, applications sent, mock interviews done, study sessions.
   - Expert-handoff conversion and the satisfaction that follows.
   - Opt-out and block rate on nudges.
5. **Nudge experiments**: A/B tests for nudge copy and cadence. A micro-randomized design is better for *timing* questions ("does a nudge now increase same-day check-in?"). Watch for effects decaying over time.
6. Per project memory, eval runs must **not** call live production models or raise the LLM budget during PR work. Offline simulators need their own budgeted environment.

### Gaps
- No published validation found of an LLM judge against human MITI coders with reported kappa for *health coaching* (as opposed to counselling).
- No standard benchmark exists for long-horizon goal-coaching agents (multi-week simulated trajectories). This looks like a gap Wi would have to build itself.
- No published sycophancy measurements specific to coaching were found in this session.

---

## (c) Safety, guardrails and regulatory considerations

### Takeaway
The canonical failure is NEDA's **Tessa** (May 2023). A generative upgrade to a scripted bot gave ED-risk users "lose 1–2 lb/week, 500–1,000 kcal deficit" advice. For Wi this means scripted or validated content in high-risk domains, ED screening, hard numeric floors, and human escalation. On regulation: US FDA's Jan 2026 wellness guidance is *looser* for wellness claims, but disease claims are out of bounds. The FTC Health Breach Notification Rule covers non-HIPAA health apps. India's DPDP core duties apply from **13 May 2027**. Meta's WhatsApp Business policy (effective for existing users **15 Jan 2026**) bans *general-purpose* AI assistants. Task-specific business bots are allowed, so Wi must be positioned and behave as a focused goal or assistant service.

### Cited Findings

**Tessa / NEDA (2023)**
- A user reported that Tessa advised losing 1–2 lb/week, eating no more than 2,000 kcal/day, and keeping a 500–1,000 kcal/day deficit. NEDA disabled it indefinitely on 30 May 2023. The cause traced to a vendor (Cass) "systems upgrade" that added a generative Q&A feature to what had been a limited set of pre-written responses. NEDA said it was never told. Cass blamed adversarial users. Earlier warning signs dated from Oct 2022 — [NPR, 8 Jun 2023](https://www.npr.org/2023/06/08/1180838096/an-eating-disorders-chatbot-offered-dieting-advice-raising-fears-about-ai-in-hea); [NBC News](https://www.nbcnews.com/tech/neda-pulls-chatbot-eating-advice-rcna87231)

**Learning/over-reliance**
- Unguarded GPT access caused a 17% drop in unassisted exam scores. Guardrails (hints, no answers) removed the harm — [Wharton Knowledge](https://knowledge.wharton.upenn.edu/article/without-guardrails-generative-ai-can-harm-education/)

**Mental health product precedent**
- Woebot shut down its consumer app (June 2025), citing regulatory uncertainty about LLM therapy claims — [STAT](https://www.statnews.com/2025/07/02/woebot-mental-health-chatbot-shuts-down-founder-says-ai-moving-faster-than-regulators/)

**FDA (US)**
- On 6 Jan 2026 FDA issued updated **General Wellness** and **Clinical Decision Support** final guidances, superseding earlier versions:
  - Wellness enforcement discretion now expressly covers non-invasive wearables, including ones estimating physiologic values, *if* claims stay at wellness level (sleep, activity, stress).
  - Claims of screening, diagnosis, monitoring, alerting or disease management are excluded, as are "clinical-grade" or equivalence claims.
  - It followed a 2025 warning letter to WHOOP over blood-pressure features.
  
  — [Cooley, 20 Jan 2026](https://cooley.com/news/insight/2026/2026-01-20-fda-opens-aperture-for-wearables-in-latest-general-wellness-guidance); [Foley](https://www.foley.com/insights/publications/2026/01/digital-health-policy-fda-relaxes-restrictions-over-wearables-and-ai-decision-ma/); [Faegre Drinker](https://faegredrinker.com/en/insights/publications/2026/1/key-updates-in-fdas-2026-general-wellness-and-clinical-decision-support-software-guidance)
- Weight management and fitness coaching for the general population sits within "general wellness". Coaching aimed at managing obesity as a disease, diabetes or similar would not — **[inference from guidance categories]**

**FTC Health Breach Notification Rule (US)**
- The amended rule was finalised 26 Apr 2024 and effective 29 Jul 2024. It explicitly covers developers of health apps and connected devices that are not HIPAA entities. "Breach" includes **unauthorised disclosure** (for example sharing with ad platforms), not only cyber incidents. Covered data includes health information derived from users' interactions with apps — [Federal Register](https://www.federalregister.gov/documents/2024/05/30/2024-10855/health-breach-notification-rule); [FTC guidance blog](https://www.ftc.gov/business-guidance/blog/2024/04/updated-ftc-health-breach-notification-rule-puts-new-provisions-place-protect-users-health-apps)
- HIPAA applies only to covered entities and business associates. A consumer coaching app is generally not covered unless it acts on behalf of a provider or plan — [Federal Register (non-HIPAA scope)](https://www.federalregister.gov/documents/2024/05/30/2024-10855/health-breach-notification-rule)

**India DPDP Act 2023 + Rules 2025**
- The DPDP Rules were notified 13 Nov 2025. Board provisions (Rules 1, 2, 17–21) apply immediately. Consent Manager rules apply from about 13 Nov 2026. Core obligations (notice, consent, security safeguards, breach reporting, and Significant Data Fiduciary duties) apply from **13 May 2027** — [YourStory](https://yourstory.com/2025/11/digital-personal-data-protection-dpdp-rules-2025-rollout-over-18-months); [Legal500](https://www.legal500.com/intelligence/india/privacy/a-closer-look-at-the-dpdp-rules-2025); [Bar & Bench](https://www.barandbench.com/view-point/meity-notifies-final-digital-personal-data-protection-rules-2025)
- Sources conflict on whether the older SPDI Rules 2011 (which list health data as "sensitive") stay in force during the transition. Legal500 says yes for 18 months, Bar & Bench argues they are repealed — same sources as above.
- DPDP has no "sensitive/special category" tier for health data. It needs verifiable parental consent for under-18s and bans tracking and targeted ads to children — **[prior knowledge, not re-verified]**

**GDPR / EU AI Act**
- GDPR Art. 9 treats data concerning health as special category, needing explicit consent or another Art. 9(2) basis. Weight, fitness and mental-state data in a coaching chat would very likely count — **[prior knowledge, not re-verified]**
- EU AI Act: a wellness goal coach is not obviously an Annex III high-risk use. Art. 50 transparency (disclose that users interact with AI) applies from 2 Aug 2026 under the original timeline. The Nov 2025 "Digital Omnibus" proposed delaying some high-risk obligations, and its status was not verified — **[prior knowledge, not re-verified]**. Career coaching that *ranks or filters candidates* for employers would be high-risk (Annex III employment), but coaching the job seeker is not — **[inference]**

**WhatsApp / Meta policy**
- Meta updated the WhatsApp Business Solution Terms. Providers of "large language models, generative AI platforms, or general-purpose AI assistants" are barred where such AI is the *primary functionality* offered. The terms applied to new API users from 15 Oct 2025 and to **all existing users from 15 Jan 2026**. ChatGPT, Perplexity, Copilot and others left WhatsApp. Business bots for support, bookings, order tracking and notifications remain allowed. Meta keeps discretion over what counts as "general-purpose" — [TechCrunch, 18 Oct 2025](https://techcrunch.com/2025/10/18/whatssapp-changes-its-terms-to-bar-general-purpose-chatbots-from-its-platform); [9to5Mac](https://9to5mac.com/2025/10/20/whatsapp-bans-ai-chatbots-from-using-its-business-api/); [respond.io](https://respond.io/blog/whatsapp-chatbot-policy-2026)
- No post-Jan-2026 enforcement reporting was found. Meta's primary terms text was not fetched. A separate EU/Italy antitrust challenge to this policy exists **[prior knowledge, not re-verified]**
- WhatsApp Commerce Policy restricts *selling* certain healthcare goods (for example prescription drugs and some supplements). Coaching itself is not banned — **[prior knowledge, not re-verified]**

**Guardrail designs used in practice (from the cited evidence)**
- Scripted or vetted content in the riskiest domain. Tessa was safe until free-form generation was added — [NPR](https://www.npr.org/2023/06/08/1180838096/an-eating-disorders-chatbot-offered-dieting-advice-raising-fears-about-ai-in-hea)
- Prompt-chained or state-machine control flow that keeps the LLM within an evidence-based protocol (GPTCoach) — [Stanford HCI](https://hci.stanford.edu/publications/2025/Joerke_GPTCoach.pdf)
- Pedagogical guardrails: hints rather than answers (GPT Tutor) — [SSRN](https://papers.ssrn.com/abstract=4895486)
- Continuous safety evaluation as a named dimension (SHARP) — [Google Research](https://research.google/blog/how-we-are-building-the-personal-health-coach/)

### Inferences (proposed guardrails for Wi)
- **Hard numeric limits, enforced in code and not just in the prompt.**
  - Weight loss: no more than about 0.5–1 kg/week, flagged above 1% of body weight per week. This is common clinical guidance; cite NHS/CDC when implementing.
  - Calories: never below about 1,200 kcal (women) or 1,500 kcal (men) without a clinician.
  - BMI below 18.5 or a goal weight below a healthy BMI: refuse the weight-loss goal and offer an Expert or clinician.
  - Exercise ramp-ups: no more than about 10% weekly volume increase.
  
  These thresholds are standard guidance from **[prior knowledge]**; source them before shipping.
- **Red-flag screener** at goal intake for health goals: under 18, pregnancy, an ED history (SCOFF-style questions), diabetes or insulin, heart conditions, medications such as GLP-1s. Any yes routes the user to a restricted mode plus a Wi Expert or clinician suggestion.
- **Crisis detection** on every inbound message (self-harm, ED purging or restriction language). Reply with a fixed, non-LLM response that includes India helplines (for example Tele-MANAS 14416) and a human handoff. This is deterministic and should not depend on the main agent's judgement.
- **Anti-sycophancy / autonomy**: the judge rubric should penalise agreeing with unsafe or unrealistic goals ("lose 10 kg in 2 weeks"). In learning or interview mode, use the tutor policy (make the user attempt first, use retrieval practice).
- **Claims discipline**: market Wi as "wellness/goal support", never as diagnosis or treatment. Do not describe Wi Experts as medical providers unless they are licensed. Keep this aligned with FDA wellness (if US users) and WhatsApp commerce rules.
- **WhatsApp positioning**: Wi is a personal assistant with defined task functions (reminders, goals, expert booking). Given the Jan 2026 ban, the risk is being seen as a "general-purpose AI assistant". Mitigations:
  - Keep the bot's purpose framed as specific services.
  - Avoid marketing it as "ChatGPT on WhatsApp".
  - Keep the business verification and use-case description consistent.
  - Have a fallback channel ready.
- **Privacy**:
  - Treat goal and health data as sensitive.
  - No sharing with ad or analytics SDKs, which would be an HBNR "breach" if there are US users.
  - Prepare DPDP consent notices and breach processes before 13 May 2027.
  - Minimise retention of verbatim health text, consistent with Wi's existing practice of storing ids only.

### Gaps
- Meta's primary WhatsApp Business Solution Terms text, and whether it names coaching or health assistants specifically. No enforcement cases after Jan 2026 were found.
- EU AI Act Digital Omnibus status at Dec 2026 (whether Art. 50 or high-risk dates moved).
- No empirical sycophancy rates for coaching LLMs, and no studies of over-reliance in health-goal coaching (only education evidence).
- No Indian regulator (MeitY, NMC, CDSCO) guidance specific to AI wellness coaching was found. Telemedicine Practice Guidelines 2020 may matter if Wi Experts give medical advice (not checked).
- Specific published safe-range tables used by commercial coaches (Noom, Lark) were not found.
