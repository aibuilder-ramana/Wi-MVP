# Business models and commercial mechanics for AI expert twins and expert marketplaces (doctors, India)

Researched 2026-12-10. Every number below has an inline source. Figures from vendor blogs, competitor blogs or clone-software sellers are marked **(unverified/estimate)**. About 18 tool calls; several gaps are listed per section.

## 1. Twin platforms and paid-expert-call platforms: revenue models, splits, platform fees

### Takeaway
There are two kinds of twin platform. Delphi and Coachvox charge the expert a SaaS subscription and take no documented cut of what the expert earns. Stan's AI Twin is creator-commerce: it lets the creator charge buyers a subscription, a one-time fee, or nothing. Paid-call marketplaces take a percentage instead: Topmate 10% (own link) or 20% (marketplace-sourced), plus 2%; Clarity.fm 15%; Intro.co 25–30% (unverified). No twin platform publishes a revenue share on twin-driven bookings. On the open market, a platform that brings in the buyer is charged about 20%, and a platform that only processes the payment is charged about 10–15%.

### Cited Findings
**Delphi (AI clones / "Digital Minds")**
- Current plans: Free $0 (up to 1M training words; chat or voice with anyone on the network); Scaler $5,000/yr (10 integrations, custom embed branding, Pro Voice, 12M words, Slack/Telegram, up to 20 product recommendations, contact import, access groups, 3 collaborators); Scaler + API $10,000/yr; Immortal at custom pricing (adds SMS/WhatsApp and white-label). Builder and monthly Scaler are no longer sold; legacy Builder can add Pro Voice for $150/mo. — [Delphi help: Plans & Pricing](https://intercom.help/delphi-ai/en/articles/17827395-plans-pricing)
- Delphi has **no built-in payments**. The pricing page does not mention Stripe, a revenue share or platform fees. Creators can put the clone behind their own membership or paywall (embed on a members-only site, Scaler and above). — [Delphi help: Plans & Pricing](https://intercom.help/delphi-ai/en/articles/17827395-plans-pricing)
- Older third-party listings quote Builder at $79/mo, Scaler at $299/mo, and an "85% revenue share". A Sept-2026 review says the only recurring payout Delphi documents is a referral program paying 30% of a referred creator's subscription for 24 months, and gives a 15% platform share under a "Small Business Program". These claims conflict with each other and could not be confirmed on Delphi's own pages. — [creatoreconomytools listing](https://creatoreconomytools.com/tool/delphi); [Foundry review (403 on fetch; snippet only)](https://www.builtbyfoundry.io/blog/delphi-review-2026-4-tiers-0-ways-to-charge)
- The Delphi CEO says some creators earn "multiple seven-figure annual revenues" from clones and that sessions can run up to 6 hours. He names two monetisation paths: paywalled clone access, and a free tier that drives sales of the creator's existing products. Anecdotal, company-sourced. — [TBPN digest, 2025-06-24](https://tbpn-digest.vercel.app/story/2025-06-24/delphi-ceo-on-digital-clones-that-scale-personal-expertise-coaches-and-authors-generating-7-figure-revenues)

**Coachvox AI**
- About $99/mo for creators; one listing cites $3,000/mo for enterprise. Creators charge for AI access through Stripe (subscription model). The clone can route users to a call-booking link, a course checkout or a product page. — [B12 directory](https://www.b12.io/ai-directory/coachvox); [Coachvox: 6 ways to get paid](https://coachvox.ai/?p=5082); [Coachvox: creators making money](https://coachvox.ai/?p=4393) (vendor marketing)

**Sensay**
- Listed as a general chatbot builder: starter plan $14.99/mo, 10 knowledge-base entries, 50 conversations/month. No creator-monetisation or revenue-share product found. — [Capterra](https://www.capterra.com/p/10032467/Sensay/)

**Stan Store "AI Twin" (beta)**
- Creators can charge for twin access as a "recurring subscription fee, a one-time payment, or offer for FREE". The help page mentions no message caps, fees or upsell to 1:1 calls. — [Stan help: AI Twin](https://help.stan.store/article/424-ai-twin-product-type-beta)

**Topmate (India-based paid calls and digital products)**
- 10% commission on sales through the creator's own link. 20% when the marketplace or search brings in a new buyer. Transaction charge of at least 2% for INR (3–6% in other currencies). No monthly or sign-up fee. Custom rates for very high-volume creators. — [Topmate fees](https://topmate.io/fees)
- Buyer fee is paid on top of the price and is not taken from the creator: INR ₹0 up to ₹100, ₹5 for ₹101–199, ₹10 for ₹200 and above. Worked example: a ₹1,000 session nets the creator ₹880 via own link and ₹780 via marketplace. — [Topmate fees](https://topmate.io/fees)
- A cross-border payments competitor claims Indian buyers paying creators abroad face a 16–18% effective cost (vendor with a commercial interest). — [EximPe](https://eximpe.com/blog/others/topmate-io-the-complete-guide-to-getting-started-earning-money-avoiding-pitfalls)

**Clarity.fm**
- Takes 15% of the call fee. Experts set their own per-minute rate. — [Clarity.fm Become an Expert](https://clarity.fm/expert); [Clarity help on rates](https://clarity.fm/help/articles/23/how-are-rates-for-experts-determined-on-clarity)

**Intro.co**
- 25–30% platform fee **(unverified; competitor blogs only)**. — [Talkspresso](https://talkspresso.com/blog/intro-co-alternative-experts); [GrowthMentor](https://www.growthmentor.com/blog/intro-co-alternatives)

### Inferences
- Benchmarks for Wi's take: about 10–15% when the expert brings the user (Topmate own-link, Clarity), and about 20–30% when the platform finds the user (Topmate marketplace, Intro). Wi's twin creates the demand and does the qualifying, which fits the "platform-sourced" band. For a doctor in India, though, NMC rules make a percentage-of-fee model risky (see section 4).
- Delphi shows that the twin itself can be sold as SaaS to the expert, with no revenue share. For Dr Shashi, the opposite deal could work: Wi provides the twin free and earns only on bookings, or through a flat fee.

### Gaps
- Personal.ai, Superpeer (shut down or pivoted; not checked), and Character.ai creator monetisation were not researched within the call budget.
- No primary source for Intro.co's fee, and no confirmation of the 85% Delphi revenue-share claim.

## 2. Indian doctor consultation platforms: fees, commissions, payout, models

### Takeaway
In India, online GP consults usually cost ₹199–₹900 and specialists about ₹500–₹1,000+. The one primary commission figure found is Practo's own contract: the doctor gets the lower of 70% of the fee or the fee minus ₹50, an implied take of at least 30%. Other platforms (Lybrate, older reporting) charge patients a convenience fee on top or sell doctor listing subscriptions. mfine takes an undisclosed commission per lead.

### Cited Findings
- **Practo Prime online consult (QTIPL) terms:** the practitioner receives "the lower of (a) 70% of the consultation charge or (b) the charge minus Rs 50" (cl. 4.2). No extra fee for follow-ups within 7 days (4.3). Doctors must reply within 2 hours (10am–8pm) for standard consults and within 5 minutes once a consult is accepted (2.8–2.10). Doctors may not communicate with users through other platforms (2.19). Company data is QTIPL's exclusive property (2.24). Either party can terminate on 7 business days' notice; a material breach not cured within 30 business days allows immediate termination (6.2). The practitioner gives broad indemnity, including for e-prescriptions (2.30, 2.11). — [Practo Prime online terms](https://www.practo.com/company/prime-online-terms)
- Practo says consults start at ₹199 (private audio). — [Practo consult](https://www.practo.com/consult/amp)
- Third-party estimate of a 15–25% Practo commission **(unverified; clone-software vendor)**. Trustpilot users claim Prime takes 75–80% (unverified user claims). — [Miracuves](https://miracuves.com/blog/practo-clone-revenue-model.md); [Trustburn](https://trustburn.com/reviews/practo)
- Practo Prime is open only to clinics and hospitals, not individual doctors. Third-party price estimate ₹2,000–10,000/mo per listing **(unverified)**. Practo Profile listing is free, and an older Practo FAQ says Practo does not charge for appointments received via Practo.com. Ray clinic software costs about ₹999–1,999/mo (aggregator listings). — [Practo Prime](https://www.practo.com/providers/prime); [Practo Ray](https://www.practo.com/ray); [G2 Ray pricing](https://www.g2.com/products/ray-by-practo/pricing)
- **Apollo 24|7:** online consult "starts at Rs.200", and the fee varies by doctor, specialty and experience. Sample listings: GP ₹349 (5 yrs), GP ₹559, GP/Internal Medicine ₹899 (10 yrs), cardiologist about ₹670 (snapshot listings). — [Apollo 24|7 FAQ](https://www.apollo247.com/faq); [Apollo online doctors](https://www.apollo247.com/doctors?consultMode=ONLINE)
- PharmEasy online consult starts at ₹199. — [PharmEasy](https://pharmeasy.in/online-doctor-consultation)
- **Lybrate (older reporting):** the doctor sets the fee and keeps 100% of it. Lybrate adds an "internet handling fee" for the patient and also sells listing subscriptions to doctors. — [Entrepreneur India](https://entrepreneur.com/en-in/technology/how-lybrate-is-democratising-healthcare-in-india/250758); [Dealroom](https://dealroom.co/companies/lybrate/)
- **mfine:** takes an undisclosed commission on every new lead (online or physical visit) and shares part of it with the partner hospital. Consults priced ₹500–800. — [Inc42](https://inc42.com/startups/can-mfines-hospital-network-bridge-the-gaps-in-indias-healthcare-delivery-systems/)

### Inferences
- A specialist consult on Wi at about ₹500–1,000 is in line with the market. At a 15–20% take, Wi would earn about ₹75–200 per booking. (Estimate.)
- The Lybrate model avoids taking a cut from the doctor's fee. Instead the patient pays the doctor's full fee plus a separate platform or convenience fee. This is the structure most compatible with NMC fee-splitting rules and is worth considering for Dr Shashi.
- Practo's contract terms are a useful template for what doctors already accept: response SLAs, a free follow-up window, invoicing duties, indemnity, and short-notice termination.

### Gaps
- No public figures on Tata 1mg or Eka Care doctor payouts or commissions. No 2026 Practo specialty fee data. No Topmate figures for typical Indian doctor or health creators.

## 3. Twin-to-booking funnel evidence

### Takeaway
I found **no published, measured conversion rate** from free AI-twin chat to a paid human session. The evidence is vendor claims and anecdotes. Wi will need to measure this itself.

### Cited Findings
- Delphi's CEO describes the free tier as deepening audience bonds and driving sales of existing products, with no figures. — [TBPN digest](https://tbpn-digest.vercel.app/story/2025-06-24/delphi-ceo-on-digital-clones-that-scale-personal-expertise-coaches-and-authors-generating-7-figure-revenues)
- Coachvox says clones can route people to booking links, checkouts or product pages, and that many creators use the clone to add value for existing clients. No conversion figures (vendor marketing). — [Coachvox](https://coachvox.ai/?p=5082)
- Paid-chat anecdote (not an AI twin): a coach charged £2/message with a cap of 5 replies a day and got 210 paid messages in month 1, but only on top of two years of audience building. Expected income for a creator with 2,000 followers is about £50–150 over 3 months. — [Lilach Bullock](https://www.lilachbullock.com/earn-while-you-chat-platforms-how-they-work/)
- Unattributed vendor case study: a leadership coach saw a "30% uptick in paid bookings" after adding an AI clone, with no baseline given **(unverified)**. — [Steno.ai blog](https://www.steno.ai/blog/coaching-ceiling-is-real)
- Twin access pricing: Delphi legacy creator plans were $29–79/mo (SaaS paid by the creator). Stan's twin can be sold as a subscription or one-time fee, or given free. Steno suggests $30–50/mo per user for clone access. — [creatoreconomytools](https://creatoreconomytools.com/tool/delphi); [Stan](https://help.stan.store/article/424-ai-twin-product-type-beta); [Steno.ai](https://www.steno.ai/blog/coaching-ceiling-is-real)

### Inferences
- Freemium limits: no public examples of message caps on twin chat from Delphi or Coachvox, apart from the paid-chat anecdote (5 replies a day). Wi will have to choose a cap itself, for example N free messages and then a prompt to book.
- Charging users for twin chat with a doctor's twin is commercially weak in India, where a ₹199–500 consult is cheap. Free twin chat feeding paid calls is the more natural funnel. (Inference.)

### Gaps
- No conversion benchmarks (chat→booking %). No examples of Indian doctors earning from twins.

## 4. Contract terms and NMC constraints

### Takeaway
Twin platforms generally say the expert owns the content and the clone, and the platform takes a limited, revocable hosting licence with export or deletion on request. Doctor platforms (Practo) take ownership of platform data and impose SLAs, indemnity, non-circumvention and short-notice termination. In India, NMC rules ban doctors from fee-splitting or commissions and from procuring patients through online forums or agents. A percentage-of-consult-fee model is therefore a regulatory risk (to be covered in detail by the separate regulation research).

### Cited Findings
- Delphi help centre: users keep full ownership of uploaded content and can export or delete data when they unsubscribe. — [Delphi: data security & ownership](https://intercom.help/delphi-ai/en/articles/11526195-data-security-ownership)
- Delphi terms as quoted in a Substack comment: the company gets "a limited, non-exclusive, revocable license to host and maintain clones", with no ownership rights conveyed (secondhand, unverified). — [Department of Product comments](https://departmentofproduct.substack.com/p/briefing-ga4-simplified-spotify-leaks/comments)
- A Delphi co-founder blog says Delphi manually verifies every user who creates a clone and deletes all associated data on request. — [Delphi blog: digital identity protection](https://delphi-blog-delphi.vercel.app/blog/2024/08/digital-identity-protection)
- Delphi: after cancellation, the clone and its content stay on the network under the Free plan. Deletion is not automatic. — [Delphi Plans & Pricing](https://intercom.help/delphi-ai/en/articles/17827395-plans-pricing)
- Practo doctor terms: non-circumvention (cl. 2.19), platform data owned by QTIPL (2.24), 1-year post-termination confidentiality, 7-day termination for convenience, indemnity by the practitioner (2.30). — [Practo Prime online terms](https://www.practo.com/company/prime-online-terms)
- **NMC RMP (Professional Conduct) Regulations 2023, Section 9:** "RMP shall not use online forums or agents for procuring patients". Doctors shall not "directly or indirectly participate in any act of division, transfer, assignment" of fees, which amounts to a complete ban on fee-splitting and commissions. Penalty: licence suspension of up to 3 months. In force from 2 Aug 2023. — [Medical Dialogues, 12 Aug 2023](https://medicaldialogues.in/health-news/nmc/attn-doctors-using-online-forums-agents-to-procure-patients-can-lead-to-3-months-suspension-115744)
- **Status caveat:** the NMC site lists a Professional Conduct (Amendment) Regulation dated 23.08.2023 that puts the 02.08.2023 regulation **in abeyance**. Its current status needs checking. — [NMC rules page](https://www.nmc.org.in/rules-regulations/national-medical-commission-registered-medical-practitioner-professional-conduct-regulations-2023-reg/)
- Reporting notes that many platforms send patients to listed doctors "in return for a fixed charge or percentage of the fee", which is the practice the NMC targets. — [Medical Dialogues: NMC crackdown](https://medicaldialogues.in/news/health/doctors/nmc-orders-crackdown-on-referral-fee-commissions-and-online-procurement-of-patients-94297); [The South First](https://thesouthfirst.com/health/nmc-bars-patient-referral-commissions-restricts-discounts-and-paid-rankings/)

### Inferences
- For Dr Shashi, the safer structures are: (a) a flat SaaS or tooling fee paid by the doctor (Delphi-style), not tied to patient volume; or (b) the patient pays the doctor's full fee plus a separate Wi platform or convenience fee (Lybrate-style). A percentage commission on each consult, like Practo's 30%, is common in the market but looks like the fee-splitting the NMC prohibits. Confirm with the regulation research.
- Twin contract terms to offer, based on the benchmarks above:
  - the doctor owns the twin persona and training content, and Wi has a non-exclusive, revocable hosting licence;
  - the doctor approves the persona and knowledge base before launch;
  - takedown or deletion within a fixed period on request;
  - clear "AI twin of Dr X" attribution;
  - no exclusivity, or narrow exclusivity only;
  - termination at short notice (Practo uses 7 days);
  - mutual indemnity, with Wi responsible for twin outputs and the doctor responsible for clinical advice given on calls.

  These are inferences, not sourced norms for twins specifically.

### Gaps
- No published twin-specific contracts covering approval rights, likeness or voice rights, or indemnity for AI outputs. No Indian precedent for a doctor's AI twin deal. Current status of NMC 2023 abeyance not verified.
