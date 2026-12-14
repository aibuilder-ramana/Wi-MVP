# Human psychology and cognitive principles for Wi's UI (evidence notes)

Product context: Wi is a consumer AI assistant. People describe a personal problem (health, money, travel, work) in chat. Wi answers, tracks it as a "problem" with a status, a plan and reminders, and suggests vetted experts. Each expert has a free AI twin chat and paid bookable calls. Visitors who have not signed up get 3 free messages, then Google sign-in.

Note on method: about 19 web searches, mostly abstracts, publisher pages and NN/g or Spiegel pages. I did not read full papers. Where a number came only from a secondary source, it is marked. Items recalled from memory and not checked in this session are in the Gaps sections.

---

## 1. Hick's law, Fitts's law, working memory (Miller/Cowan), cognitive load, progressive disclosure: how many items per screen?

### Takeaway
No law gives a "magic number" for navigation items. Working memory holds about 4 chunks (Cowan), not 7. Hick's law matters most when options are unfamiliar and unordered. In practice, Wi should offer about 3–4 suggestion chips or primary choices at a time, group or chunk longer lists, and make tap targets at least 44–48 px.

### Cited Findings
- Miller's "7±2" (1956) was "meant more as a rough estimate and a rhetorical device than as a real capacity limit" — [Cowan review, PMC4486516](https://pmc.ncbi.nlm.nih.gov/articles/PMC4486516)
- Cowan (2001, *Behavioral and Brain Sciences*) found working memory capacity is "about four chunks on the average", well below 7±2. Later work puts it at 3–5 chunks in adults — [PubMed 11515286](https://pubmed.ncbi.nlm.nih.gov/11515286/); [Cowan 2010, PMC2864034](https://pmc.ncbi.nlm.nih.gov/articles/PMC2864034)
- Hick's law: decision time rises with the number of choices. NN/g says that combining it with other techniques (grouping, ordering) keeps long menus usable. Users scan rather than compare every option, which weakens the effect in real UIs. Logical order matters most for randomly arranged lists — [NN/g video: Hick's Law & long menus](https://www.nngroup.com/videos/hicks-law-long-menus/); [IxDF on Hick's law](https://ixdf.org/literature/article/hick-s-law-making-the-choice-easier-for-users)
- Fitts's law: small targets take longer to hit because they need more precision. NN/g recommends touch targets of at least about 1 cm × 1 cm. Apple's guideline is 44×44 pt. Google Material's is 48×48 dp with 8 dp spacing. WCAG 2.5.5 (AAA) asks for 44×44 CSS px — [NN/g touch target size](https://www.nngroup.com/articles/touch-target-size/); [Google Android accessibility](https://support.google.com/accessibility/android/answer/7101858); [W3C target size](https://www.w3.org/WAI/GL/mobile-a11y-tf/wiki/Proposed_SC_Target_Size)

### Inferences
- Suggestion chips under a Wi answer: show 3–4 at most. That fits the ~4-chunk working-memory limit, and each chip still has room for a 44–48 px target on a phone.
- Problem list and sidebar: group by status (Active / Waiting on you / Done). Grouping is chunking. A long list of problems is fine if it is grouped and ordered, because users scan it rather than deliberate over it.
- Progressive disclosure: put the short answer first and the plan, sources and expert options behind "Show plan" or "See experts". This keeps the first screen within working-memory limits.
- Primary CTAs (Book, Chat with twin, Sign in with Google) should be large, full-width on mobile, and close to the thumb zone (Fitts).

### Gaps
- I did not retrieve Sweller's Cognitive Load Theory (intrinsic/extraneous/germane load) papers in this session, so it has no citation here. Its application to UI is conceptual, not measured.
- No source found that gives an evidence-based optimum for the number of top-level navigation items. "5–7 nav items" rules of thumb are folklore.
- I did not retrieve NN/g's progressive-disclosure article (Nielsen 2006). It should be cited from nngroup.com/articles/progressive-disclosure/ after a check.

---

## 2. Gestalt, visual hierarchy, scanning patterns (F-pattern, layer-cake): layout of answers, sidebars, cards

### Takeaway
NN/g eye-tracking shows that users scan rather than read. With no structure they fall into an F-pattern (top-left heavy). With clear headings they use the "layer-cake" pattern, which NN/g calls "by far the most effective way to scan pages". Wi's longer answers need bolded headings and front-loaded first words, not paragraphs of text.

### Cited Findings
- Layer-cake pattern: fixations land mostly on headings and subheadings, with occasional deliberate fixations on body text. It was first documented by NN/g in 2004 — [NN/g Layer-cake pattern](https://www.nngroup.com/articles/layer-cake-pattern-scanning/)
- F-pattern: gaze concentrates on the top and left of text. NN/g says it is "alive and well" on desktop and mobile. It is the default when nothing guides the eye, and NN/g treats it as a symptom of poorly structured content. It is mirrored for right-to-left languages — [NN/g F-shaped pattern](https://www.nngroup.com/articles/f-shaped-pattern-reading-web-content/)
- NN/g also lists the spotted pattern (looking for keywords, numbers, links) and the commitment pattern (reading everything when highly motivated) — [NN/g text scanning patterns](https://nngroup.com/articles/text-scanning-patterns-eyetracking/)

### Inferences
- Answer layout: one-line bottom line first, then 2–4 short headed sections (What to do now / Why / When to see an expert). Start bullets with the information-carrying word.
- People with a worrying health or money problem may switch to the commitment pattern and read everything. Structure still helps them, and skimmers are not penalised.
- Spotted pattern: put numbers (₹ price, dates, deadlines) in a consistent, visually distinct style so they are found quickly.
- Gestalt common region and proximity: put each expert's name, credential, rating, price and CTA inside one card container, and keep problem status, plan and reminders inside one "problem" region. Use the same card style for the same kind of object (similarity) so an AI-twin card never looks like a human-booking card.

### Gaps
- I did not retrieve primary Gestalt sources (Wertheimer; Palmer 1992 on common region) or NN/g's Gestalt articles in this session. The Gestalt points above are standard design practice, not measured effects.
- Z-pattern has little eye-tracking evidence. It is a designer heuristic, not an NN/g finding.

---

## 3. Aesthetic-usability effect and first impressions (Lindgaard 2006; Tuch/Google 2012)

### Takeaway
Users judge visual appeal within 17–50 ms, and those snap judgments hold up after longer viewing. Simple (low visual complexity), conventional-looking (high prototypicality) designs are rated most appealing. Attractive interfaces are perceived as more usable, though the causal direction is debated.

### Cited Findings
- Lindgaard, Fernandes, Dudek & Brown (2006, *Behaviour & Information Technology* 25(2)): visual-appeal ratings after 50 ms correlated highly with ratings after 500 ms. The authors concluded that appeal is judged within 50 ms — [Taylor & Francis abstract](https://tandfonline.com/doi/abs/10.1080/01449290500330448); [Nature news coverage](https://www.nature.com/news/2006/060109/full/news060109-13.html)
- Tuch, Presslaber, Stöcklin, Opwis & Bargas-Avila (2012, *IJHCS* 70(11)), a Google study: visual complexity and prototypicality affect aesthetic judgment even at 17 ms. Sites with low complexity and high prototypicality were rated most appealing. High complexity lowers beauty ratings even when the design is familiar — [Google Research paper](https://research.google/pubs/pub38315/); [Google blog, 2012](https://research.google/blog/users-love-simple-and-familiar-designs-why-websites-need-to-make-a-great-first-impression/)
- A later replication (Boom 2013) found that the prototypicality effect stays stable as viewing time grows, which contradicts part of Tuch et al.'s timing model — [Univ. Twente essay](https://essay.utwente.nl/essays/64013)
- Kurosu & Kashimura (1995, CHI, Hitachi ATM layouts): perceived usability was more strongly affected by aesthetics than by actual usability. Tractinsky et al. (2000, *Interacting with Computers*) replicated this in Israel ("what is beautiful is usable") — [CHI'95 paper](https://chi1995.chistatic.hosting.acm.org/proceedings/shortppr/mk_bdy.htm); [Tractinsky 2000](https://academic.oup.com/iwc/article-abstract/13/2/127/898608)
- Contested: Monk & Lelos argue that Tractinsky's manipulation shows "usable is beautiful" rather than the reverse, and Hassenzahl also challenged it — [Monk & Lelos 2007](https://www-users.york.ac.uk/~am1/HOIT07MonkLelos.pdf)

### Inferences
- Wi's landing page and chat should look like a familiar chat app (high prototypicality: ChatGPT/WhatsApp conventions) with low visual complexity: one input box, few colours, plenty of whitespace. Novel layouts cost first-impression appeal.
- Visual polish buys some tolerance for AI errors, but it should not be used to hide limitations. See section 9 on calibrated trust.

### Gaps
- No effect sizes retrieved for the aesthetic-usability correlation (the r values from Tractinsky).

---

## 4. Peak-end rule, Zeigarnik/Ovsiankina, goal-gradient, endowed progress

### Takeaway
How people remember an experience is driven by its most intense moment and its end. Progress toward a goal speeds up effort near the finish, and giving people unearned "head-start" progress raises completion (34% vs 19% in a field study). The popular Zeigarnik claim (unfinished tasks are remembered better) largely fails to replicate. The related Ovsiankina effect (an urge to resume interrupted tasks) does hold, and that is the better basis for showing "open problems".

### Cited Findings
- Peak-end: Kahneman, Fredrickson, Schreiber & Redelmeier (1993) found that peak discomfort plus end discomfort accounted for 94% of the variance in retrospective evaluations (as quoted in secondary summaries) — [Kahneman et al. 1993 PDF](https://ius.uzh.ch/dam/jcr:5ae9adc9-61ec-4174-b37c-4b752f36c23b/Kahnemann%20et%20al.%20-%20When%20More%20Pain%20is%20Preferred%20to%20Less%20(1993).pdf); [Wikipedia: Peak-end rule](https://en.wikipedia.org/wiki/Peak%E2%80%93end_rule)
- Redelmeier, Katz & Kahneman (2003, *Pain*), a randomised trial with 682 patients: adding a milder final period to a colonoscopy, which meant more total discomfort, improved how patients remembered it — [Redelmeier et al. 2003 PDF](https://sparq.stanford.edu/sites/g/files/sbiybj19021/files/media/file/redelmeier_et_al._2003_-_memories_of_colonoscopy.pdf)
- Goal-gradient: Kivetz, Urminsky & Zheng (2006, *JMR* 43:39–58). Café customers bought coffee more often as they neared a free reward. A 12-stamp card with 2 pre-filled "bonus" stamps was completed faster than a plain 10-stamp card (median 10 vs 15 days) — [Columbia Business School paper](https://business.columbia.edu/sites/default/files-efs/pubfiles/1200/goalgradient.pdf)
- Endowed progress: Nunes & Drèze (2006, *JCR*), car-wash loyalty cards. An 8-stamp card with 0 stamps vs a 10-stamp card with 2 stamps pre-filled (the same 8 purchases needed) gave redemption of 19% vs 34% over about 9 months (n = 300 cards) — [Nunes & Drèze PDF](https://msbfile03.usc.edu/digitalmeasures/jnunes/intellcont/Endowed%20Progress%20Effect-1.pdf)
- Zeigarnik/Ovsiankina meta-analysis: Ghibellini & Meier (2025, *Humanities & Social Sciences Communications*). The memory advantage for unfinished tasks "lacks universal validity" and is hard to replicate, while the Ovsiankina urge to resume "reflects a general tendency". Secondary sources report an interrupted-to-completed recall ratio of about 0.99 across 37 studies and a resumption rate of about 67% against a 50% baseline. These numbers are unverified against the paper — [IDEAS/RePEc record](https://ideas.repec.org/a/pal/palcom/v12y2025i1d10.1057_s41599-025-05000-w.html); [Univ. Bern PDF](https://www.kog.psy.unibe.ch/e48276/e1785865/s41599-025-05000-w1_ger.pdf)

### Inferences
- Problem status steps: show a short step bar (e.g. Understood → Plan → In progress → Resolved). Pre-complete the first step once Wi has understood the problem ("Step 1 of 4 done: Wi understands your situation"). That is endowed progress, and it is honest because real work was done.
- Goal-gradient: make the last steps visible and short. "1 step left: book the call" should be prominent near completion.
- Open problems: frame them as resumable ("Pick up where you left off: tax notice, 2 of 4 steps") rather than relying on a nagging "you didn't finish" memory effect. The Ovsiankina evidence supports offering resumption. Too many open loops may create anxiety, so cap the visible "waiting on you" items.
- Peak-end: design the end of each flow on purpose. A resolved problem should get a warm closure moment (summary of what was achieved, a "Marked resolved" confirmation), and a booking should end with a clear confirmation plus the WhatsApp reminder promise. Reduce friction at the peak-stress moment, which is usually describing a scary health or money issue: an immediate calm acknowledgement, with no forms.

### Gaps
- I could not verify the cold-hand experiment figure (often quoted as 69% choosing the longer trial) in this session.
- No digital-product studies retrieved that measure the peak-end effect on app ratings or retention.

---

## 5. Trust and credibility: Stanford, Fogg's Prominence-Interpretation, NN/g, social proof, reviews, badges, price transparency

### Takeaway
Credibility is judged from what users notice (prominence) and how they read it (interpretation). Visual design, upfront disclosure (prices, who's behind it), current content and links to outside proof are the stable trust factors. For ratings, purchase likelihood peaks at about 4.0–4.7 stars and falls as ratings approach 5.0, so perfect scores look fake.

### Cited Findings
- Fogg (2003, CHI Extended Abstracts, pp. 722–723), Prominence-Interpretation Theory: an element affects credibility only if it is both noticed and interpreted. If either step fails, it has no effect — [Stanford credibility publications](https://credibility.stanford.edu/publications.html); [NN/g on P-I theory](https://www.nngroup.com/articles/prominence-interpretation-theory/)
- The Stanford web credibility studies had over 2,500 participants (2,684 in one large study) rating sites. The exact figure differs between sources, and I could not confirm the often-quoted "46.1% cited design look" — [Stanford Web Credibility research](https://credibility.stanford.edu/research)
- NN/g's 4 trustworthiness factors (Nielsen 1999, reconfirmed in later studies): design quality, upfront disclosure (costs, contact info), comprehensive and current content, and connection to the rest of the web (third-party proof). Typos and hard navigation "communicate disregard for the users" — [NN/g Trustworthy design](https://nngroup.com/articles/trustworthy-design/); [NN/g Communicating trustworthiness](https://www.nngroup.com/articles/communicating-trustworthiness/)
- Spiegel Research Center (Northwestern, with PowerReviews; over 100,000 SKUs and 15M page views): purchase likelihood "typically peaks at ratings in the 4.0–4.7 range, and then begins to decrease as ratings approach 5.0". An earlier 2015 study put the peak at 4.2–4.5. Shoppers distrust reviews that are too positive, and negative reviews add credibility — [Spiegel: How online reviews influence sales](https://spiegel.medill.northwestern.edu/How-Online-Reviews-Influence-Sales); [Spiegel whitepaper PDF](https://spiegel.medill.northwestern.edu/wp-content/uploads/sites/2/2021/04/Online-Reviews-Whitepaper.pdf); [Spiegel: 4.5 stars better than 5](https://spiegel.medill.northwestern.edu/wp-content/uploads/sites/2/2021/04/Spiegel-research-reveals-4.5-stars-are-better-than-5-The-Medill-IMC-Spiegel-Research-Center.pdf)
- Spiegel also reports that showing the first few reviews gives the largest lift in conversion, with diminishing returns after that. I recalled this from the whitepaper but did not re-verify the exact percentages in this session — [Spiegel whitepaper](https://spiegel.medill.northwestern.edu/wp-content/uploads/sites/2/2021/04/Online-Reviews-Whitepaper.pdf)
- Price transparency: a 2026 hospitality study found itemised and transparent prices reduced perceived complexity and improved fairness and booking intention (stated intent, not behaviour). An industry survey (Travelport, 10,000 travellers) ranked price transparency highly. Both are weaker evidence — [UNLV/Airbnb transparency](https://www.unlv.edu/news/article/airbnb-transparency-effect-impact-pricing-consumer-behavior); [Travelport](https://www.travelport.com/blog/buy-cheap-buy-twice)

### Inferences
- Expert cards (prominence plus interpretation): put the verification badge right next to the name, with an explanation ("Verified by Wi: licence checked, ID checked"). A badge that is not explained can be noticed but not interpreted, so it does nothing.
- Show the actual review count with the rating ("4.6 · 38 reviews") and do not hide negative reviews. Avoid making a 5.0/5 average prominent for experts with few reviews. Consider "New on Wi" instead of a 5.0 from 2 reviews.
- Upfront disclosure: show the ₹ price per session, its length and the cancellation policy on the card, before the user taps Book.
- Connectedness: link to credentials outside Wi (registration numbers, LinkedIn) where possible.
- Credibility hygiene: no typos in microcopy, and show the date and recency of sources in answers ("current content").

### Gaps
- I did not retrieve the full list of the 10 Stanford Web Credibility Guidelines in this session (e.g. "show that there's a real organization", "highlight expertise", "make it easy to contact you", "avoid errors"). They should be checked at credibility.stanford.edu/guidelines before citing.
- No controlled evidence retrieved on verification badges specifically (e.g. Airbnb or Upwork badge A/B tests).
- No study retrieved on review effects for professional services (doctors, lawyers, financial advisers), as opposed to retail products.

---

## 6. Choice overload: how many experts to show

### Takeaway
The famous jam study (30% vs 3% purchase) is real but contested. A 2010 meta-analysis found a mean effect of about zero. The 2015 Chernev meta-analysis found that overload does appear under specific conditions: complex options, difficult decisions, uncertain preferences, and a goal of minimising effort. Those conditions describe Wi's users choosing an expert for an unfamiliar health or money problem. Show a small curated set (about 3) with one clearly recommended.

### Cited Findings
- Iyengar & Lepper (2000, *JPSP*), at a Draeger's supermarket: 24 flavours drew more people to stop (60% vs 40%), but only 3% bought, against 30% with 6 flavours — [Iyengar & Lepper 2000 PDF](https://faculty.washington.edu/jdb/345/345%20Articles/Iyengar%20&%20Lepper%20(2000).pdf); [APA Monitor](https://www.apa.org/monitor/jun04/toomany)
- Scheibehenne, Greifeneder & Todd (2010), a meta-analysis: "mean effect size of virtually zero". Later replication attempts of jam and chocolate studies found no effect — [Scheibehenne et al. 2010 PDF](https://abcwest.cogs.indiana.edu/pmwiki/pdf/scheibehenne.options.2010.pdf); [CSMonitor](https://csmonitor.com/layout/set/amphtml/Business/Donald-Marron/2012/0719/The-Paradox-of-Choice-A-theory-loses-favor)
- Chernev, Böckenholt & Goodman (2015, *JCP* 25(2):333–358): 99 observations, N = 7,202. Four moderators (choice-set complexity, decision-task difficulty, preference uncertainty, effort-minimising goal) increase overload and explain about 68% of residual variance. Once moderators are included, the assortment-size effect is significant — [Kellogg](https://www.kellogg.northwestern.edu/academics-research/research/detail/2015/when-product-assortment-leads-to-choice-overload-a-conceptual/); [Kellogg Insight](https://insight.kellogg.northwestern.edu/article/what-predicts-consumer-choice-overload)
- A 2024 review lists further moderators and future directions — [PMC11111947](https://pmc.ncbi.nlm.nih.gov/articles/PMC11111947/)

### Inferences
- Wi users fit the high-overload conditions: unfamiliar domain, high stakes, and options (experts) that differ on several attributes. Default to 1 recommended expert plus up to 2 alternatives, with "See more experts" behind progressive disclosure.
- Lower complexity, which is a moderator: give each card the same 4–5 attributes in the same order (specialty match, credential, rating/count, ₹ price, next slot) so experts can be compared at a glance.
- Lower preference uncertainty: explain why this expert was matched ("Specialises in NRI tax notices"). That turns comparison into a yes/no on one recommendation.
- Overload measures include choice deferral. Watch "saw experts but booked no one" as the metric that would reveal overload.

### Gaps
- No study found that gives an optimal number for service-provider or expert listings specifically. "3" is an inference from the moderators plus the working-memory limit, not a measured result.

---

## 7. Sign-up and paywall timing: reciprocity, IKEA effect, sunk cost, loss aversion, "value before ask"

### Takeaway
Forcing account creation is a well-documented cause of drop-off: 18% of US shoppers have abandoned a checkout over it (Baymard). Letting people get value before signing up raised Duolingo's DAU by about 20% (company-reported). Wi's "3 free messages, then sign in" follows this, and the wall should be framed as saving what the user has already built, not as a gate.

### Cited Findings
- Baymard: 18% of US online shoppers abandoned an order because the site wanted them to create an account (survey of 1,026 US adults). Other sources cite 19–26% from different surveys — [Baymard: cart abandonment](https://baymard.com/blog/cart-abandonment-rate); [Baymard: reduce abandonment](https://baymard.com/learn/reduce-cart-abandonment); [Amazon Pay summary of Baymard](https://pay.amazon.com/blog/the-baymard-report-series-how-forcing-sign-ups-drives-down-sales)
- Duolingo (company-reported, not peer-reviewed): letting users take a lesson before sign-up increased sign-ups "significantly". Moving the sign-up wall later gave about a 20% DAU increase. Adding a soft "Later" option, instead of a red "Discard my progress" button, gave another 8.2% DAU. Hard walls performed significantly worse without earlier soft walls — [First Round Review interview with Duolingo growth lead](https://review.firstround.com/the-tenets-of-a-b-testing-from-duolingos-master-growth-hacker); [Taplytics summary](https://taplytics.com/blog/duolingo-ab-test-onboarding)
- IKEA effect: Norton, Mochon & Ariely (2012, *JCP* 22(3)). People value things they built themselves more (Wikipedia summary: willingness to pay about 63% more; not checked against the paper). The effect appeared only when the task was completed successfully, and disappeared if the creation was destroyed or left unfinished — [Harvard DASH paper](https://dash.harvard.edu/bitstream/handle/1/12136084/norton%20mochon%20ariely%20third%20round[1].pdf); [Wikipedia: IKEA effect](https://en.wikipedia.org/wiki/IKEA_effect)

### Inferences
- Wall framing: after 3 messages the user has described their problem, which is their own "built" artefact. Frame sign-in as keeping it: "Save your problem and plan, and get reminders — continue with Google". The IKEA evidence suggests value attaches to completed work, so make sure that by message 3 Wi has delivered a visible artefact (a problem card with a first plan) and not a half-answer.
- Loss aversion (framing as keeping vs losing): keep it gentle. Duolingo's experience suggests a punitive "Discard my progress" framing did worse than a soft option. Avoid threats like "you'll lose everything".
- Soft before hard: consider a dismissible nudge at message 2 ("Sign in to save this — or keep going"), then the hard wall after message 3. This matches Duolingo's soft-then-hard pattern.
- Reciprocity: a genuinely useful free answer before the ask is the "gift". Show the value delivered (e.g. "Wi built your 3-step plan") just above the sign-in button.
- Google-only sign-in is one tap, which lowers the cost Baymard measured. Say what Wi will and won't access ("We only use your name and email").

### Gaps
- Regan (1971) and other reciprocity studies were not verified in this session. Reciprocity evidence for digital "free value then ask" comes from practitioner accounts, not controlled trials.
- No peer-reviewed study retrieved that compares message-count limits (e.g. 3 vs 5 free messages) for AI chat sign-up conversion.
- Sunk-cost: no evidence retrieved that is specific to sign-up walls. Its use here would be inference only.

---

## 8. Anxiety reduction for health and money topics: tone, colour, calm UI, reassurance, privacy cues

### Takeaway
Evidence here is thin and mostly recent, small-sample, or preprint. What exists suggests that warm, non-pushy, choice-oriented language helps, that overclaiming humanness backfires, and that too many reminders put people off. Anxious users weight emotional trust more heavily, and less anxious users weight reliability.

### Cited Findings
- University of Surrey study (published in *Lingua*) of a generative-AI NHS receptionist for cervical screening booking: patients responded well to friendliness and choice-oriented language. Over-messaging, pushy reminders and blurred human-AI boundaries put them off. "Chat as if I am a real person" read as suspicious — [Surrey press release](https://www.surrey.ac.uk/news/pushy-nhs-chatbots-risk-putting-patients-screening-appointments-researchers-warn); [EurekAlert](https://www.eurekalert.org/news-releases/1131653)
- Interviews on GenAI for social-anxiety support: users with severe anxiety valued emotional trust, and a comforting tone "significantly bolster[ed]" it. Users with milder symptoms prioritised technical reliability (qualitative, arXiv preprint) — [arXiv 2501.15628](https://arxiv.org/pdf/2501.15628)
- Empathy can backfire: empathetic cues can raise perceived warmth but lower perceived sincerity (JYU, 2026) — [JYU paper](https://jyx.jyu.fi/bitstreams/3cd7035f-61be-445c-a8dc-35f55d53ed0c/download)

### Inferences
- Microcopy: acknowledge the problem briefly, then move straight to concrete next steps. Long effusive empathy risks sounding insincere. Offer choices ("Want a quick checklist, or talk to a specialist?") rather than directives.
- Reminders: respect frequency limits and let the user set cadence. The Surrey findings specifically flag pushy reminders. Relevant to Wi's WhatsApp reminders and nudges.
- Never claim to be human, or near-human, in AI twin chats. See section 9.
- Privacy cues near the input on health and money threads ("Only you can see this problem") follow NN/g's upfront-disclosure principle (section 5).
- Calm UI: fewer saturated alert colours, and keep red for real urgency (e.g. medical red flags), consistent with the low-complexity finding (section 3).

### Gaps
- No controlled study retrieved on colour (e.g. blue/green "calm" palettes) and anxiety in digital health. Colour-emotion claims in design blogs are weakly supported. Treat them as unproven.
- No quantitative study retrieved on privacy microcopy that measures disclosure or trust in health apps.

---

## 9. AI transparency labelling (AI twin labels), trust calibration, user reactions

### Takeaway
Disclosing AI reliably lowers reported trust and conversion. In one field experiment, disclosing a chatbot before the conversation cut purchases by more than 79.7%. The penalty shrinks when the AI's sources are shown, when it is framed as "AI-assisted", when disclosure comes later or in context, and when users have AI experience. Wi must label AI twins (ethically, and regulation is moving this way), so the design task is to label clearly while limiting the trust penalty.

### Cited Findings
- Luo, Tong, Fang & Qu (2019, *Marketing Science* 38(6):937–947), a field experiment with more than 6,200 customers of a financial-services firm: disclosing the chatbot before the conversation cut purchase rates by more than 79.7%. Customers saw a disclosed bot as less knowledgeable and less empathetic and were curt with it. Undisclosed bots performed like proficient human workers. Late disclosure and prior AI experience reduced the penalty — [INFORMS PDF](https://pubsonline.informs.org/doi/pdf/10.1287/mksc.2019.1192); [EurekAlert](https://www.eurekalert.org/news-releases/692627)
- Altay & Gilardi (2024, *PNAS Nexus*), N = 4,976, preregistered: labelling headlines "AI-generated" lowered perceived accuracy and sharing intention whether or not the headline was true or human-written — [PNAS Nexus](https://academic.oup.com/pnasnexus/article/3/10/pgae403/7795946)
- In news, the penalty for an AI-generated label is "greatly diminished when the list of sources used is shown". "AI-assisted" is judged more credible than "AI-generated" — [Oxford ORA paper](https://ora.ox.ac.uk/objects/uuid:5f3db236-dd1c-4822-aa02-ce2d03fc61f7/files/s9306t097c); [arXiv 2506.16202](https://arxiv.org/pdf/2506.16202.pdf)
- AI labels tend to lower reported trust more than they change actual reliance on the advice (secondary vendor summary; weak) — [The Decision Lab](https://thedecisionlab.com/guides/does-labeling-advice-as-ai-generated-change-trust)
- Overclaiming humanness backfires in health booking (Surrey, section 8) — [Surrey](https://www.surrey.ac.uk/news/pushy-nhs-chatbots-risk-putting-patients-screening-appointments-researchers-warn)

### Inferences
- AI twin label: make it permanent and plain, with an expert anchor: "AI twin of Dr. X — trained on Dr. X's guidance, reviewed by Dr. X" (the "AI-assisted, human-backed" framing). Do not hide the label to avoid the penalty. That would be deceptive, and the Surrey finding shows that blurred boundaries cost trust anyway.
- Ease the penalty with things the evidence supports: show sources and grounding in twin and Wi answers, and show the human path (Book the real Dr. X) right next to the twin, so the AI is the free preview of a human rather than a replacement.
- Timing nuance: Luo et al.'s penalty was for disclosure before the conversation. For Wi, the label must still be visible from the start (ethics), but the first message should show competence immediately (a relevant, specific answer) before any long AI disclaimer text.
- Trust calibration: label uncertainty in answers ("I'm not sure — this is one for a doctor") to hand off to experts. This also serves the business model.

### Gaps
- No study retrieved specifically on "AI twin / digital twin of a named professional" disclosure. This is a new format, and the inferences above extrapolate from chatbot and news-label studies.
- No India-specific study on AI disclosure attitudes retrieved.

---

## 10. Default effects, anchoring in pricing display (₹ per session), microcopy

### Takeaway
Defaults are among the strongest choice-architecture tools (meta-analytic d = 0.68), but they vary widely between studies. Evidence for price anchoring and decoys on real pricing pages is weak and mixed. Upfront, plain ₹ pricing is better supported for trust than anchor tricks.

### Cited Findings
- Jachimowicz, Duncan, Weber & Johnson (2019, *Behavioural Public Policy* 3(2):159–186): 58 studies, n = 73,675, overall default effect d = 0.68 (95% CI 0.53–0.83). Stronger in consumer domains and weaker in environmental ones. Wide heterogeneity, including null and two negative results — [Princeton record](https://collaborate.princeton.edu/en/publications/when-and-why-defaults-influence-decisions-a-meta-analysis-of-defa/); [RePEc](https://ideas.repec.org/a/cup/bpubpo/v3y2019i02p159-186_00.html)
- The broader nudge literature is contested. Critics argue that the Mertens et al. (2022) pooled d = 0.45 is inflated by publication bias — [Maier et al. PNAS letter, PMC9351519](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC9351519/); [Gelman et al. letter](https://sites.stat.columbia.edu/gelman/research/published/PNAS_letter_Nudge-meta-analysis.pdf)
- Decoy effect: first shown by Huber, Payne & Puto (1982, *JCR*). A 2024 hospitality study found decoy pricing did not increase selection of more expensive bundles. Field anchoring results are mixed — [QUT explainer](https://www.qut.edu.au/insights/business/the-decoy-effect-how-you-are-influenced-to-choose-without-really-knowing-it); [Emerald IHR 2024](https://www.emerald.com/insight/content/doi/10.1108/IHR-04-2024-0023/full/html); [Jung et al. 2016, Haas](https://haas.berkeley.edu/wp-content/uploads/Jung2016.pdf)
- A vendor A/B test (financial services) found that adding upfront prices gave +0.9% conversion, not statistically significant — [Optimizely field notes](https://www.optimizely.com/de/field-notes/articles/experimentation-use-cases-financial-services-offer-page)

### Inferences
- Defaults Wi can use ethically: reminders on by default with an easy off switch, the default call length shown first (e.g. 30 min), and the next free slot pre-selected. Avoid defaults that spend money, like auto-adding paid extras. In consumer domains defaults work strongly, which also means misuse would erode trust.
- Price display: show the plain total "₹1,500 · 30-min video call" on the card. If showing a session-length ladder (15/30/60 min), list the middle option as the default rather than relying on a decoy. The free AI twin chat already works as a natural low anchor ("Free" next to "₹1,500 call"). Frame it as a preview, not as a cheaper substitute.
- Microcopy for CTAs: use specific verbs with outcomes ("Book a 30-min call with Dr. X — ₹1,500"), not "Proceed". Stating the price on the button is upfront disclosure (section 5).

### Gaps
- No controlled study retrieved on per-session pricing display for professional services (e.g. per-minute vs per-session framing, or ₹ round vs charm pricing in India).
- The 2014 *JMR* decoy replication papers were mentioned in search results but not retrieved.
- I did not retrieve microcopy-specific experimental evidence (e.g. button-text A/B tests from peer-reviewed sources). Most published button-copy wins are vendor anecdotes.
