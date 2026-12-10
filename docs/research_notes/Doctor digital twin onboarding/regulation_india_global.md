# Regulation, law and professional ethics for an AI digital twin of an Indian doctor (India, with US/EU comparisons)

Scope: an AI "twin" of a real, registered Indian doctor (Dr Shashi) that answers consumer health questions on WhatsApp and leads people to paid consultations with that doctor, operated by Wi. Current as of 10 December 2026. **These are research notes, not legal advice.** Every item marked "lawyer to confirm" needs Indian health/IT counsel before launch.

Status labels used: **[IN FORCE]**, **[IN FORCE – PHASED]**, **[DRAFT/PROPOSED]**, **[ABEYANCE]**, **[NON-BINDING]**, **[UNCERTAIN]**.

Source-quality note: several primary Indian documents (the MoHFW Telemedicine Guidelines PDF and the NMC October 2026 advertising notice) could not be fetched in this session (403/504 errors). Where a finding comes from the regulation text as I know it, not from a page read in this session, it says "(from regulation text; not re-fetched)". Those items need checking against the official PDF.

---

## 1. Telemedicine Practice Guidelines 2020: what counts as teleconsultation and what AI may do

### Takeaway
The Telemedicine Practice Guidelines 2020 **[IN FORCE]** are part of the 2002 IMC conduct regulations (Appendix 5). They say AI/ML platforms **may not counsel patients or prescribe**; only a registered medical practitioner (RMP) may, by speaking to the patient directly. A twin that gives *individualised* health advice in the doctor's name is therefore very likely to count as AI "counselling" and to be prohibited. A twin that only gives general health information or education, does triage and intake, and books a consultation with the real doctor is the defensible design.

### Cited Findings
- The Guidelines were issued on 25 March 2020 by the Board of Governors (which then ran the MCI) with NITI Aayog. They were added to the IMC (Professional Conduct, Etiquette and Ethics) Regulations 2002 as **Appendix 5**, so they bind every RMP as professional-conduct rules — [gauravphogat.com status explainer](https://gauravphogat.com/glossary/nmc-professional-conduct-regulations/); official PDF: [MoHFW Telemedicine.pdf](https://www.mohfw.gov.in/pdf/Telemedicine.pdf) (mirror: [covid19dashboard.mohfw.gov.in](https://covid19dashboard.mohfw.gov.in/pdf/Telemedicine.pdf))
- AI clause: "Technology platforms based on Artificial Intelligence/Machine Learning are not allowed to counsel the patients or prescribe any medicines to a patient. Only a RMP is entitled to counsel or prescribe and has to directly communicate with the patient." AI/ML may be used to *assist* an RMP. The IBA summary: AI/ML platforms "are not permitted for consultations or the prescribing of medicines via telemedicine, although they may assist the registered medical practitioner". A platform in breach can be blacklisted by the Board/NMC — [IBA: India's new telemedicine guidelines](https://www.ibanet.org/article/15234243-b534-45f6-b303-4919cfe9a2dc); clause wording from regulation text, not re-fetched: [MoHFW PDF](https://www.mohfw.gov.in/pdf/Telemedicine.pdf)
- Platform duties, from the regulation text (not re-fetched); see the platform section of the [MoHFW PDF](https://www.mohfw.gov.in/pdf/Telemedicine.pdf):
  - The platform must do due diligence that consulting doctors are registered.
  - It must show each doctor's name, qualification, registration number and contact details.
  - It must have a mechanism for customers to raise queries or grievances.
  - The NMC/Board may blacklist a non-compliant platform, and RMPs may then not use it.
- Teleconsultation purposes defined by the Guidelines are (a) health education, (b) counselling, and (c) prescription of medicines. "Health education" (general information on health promotion and disease prevention) is listed separately from "counselling" (specific advice to a patient), which is the RMP's role. From regulation text, not re-fetched: [MoHFW PDF](https://www.mohfw.gov.in/pdf/Telemedicine.pdf)
- First consult and follow-up rules (from regulation text, not re-fetched): [MoHFW PDF](https://www.mohfw.gov.in/pdf/Telemedicine.pdf)
  - A "first consult" means the patient has not seen this RMP before, or has not seen them for more than 6 months, or is consulting about a different condition.
  - The RMP uses professional judgment on whether teleconsultation is appropriate, and may move the patient to an in-person visit.
  - Prescribing depends on the mode of consult.
- Drug lists (from regulation text, not re-fetched): [MoHFW PDF](https://www.mohfw.gov.in/pdf/Telemedicine.pdf)
  - **List O**: OTC / safe drugs such as paracetamol and ORS. Can be prescribed in any mode.
  - **List A**: relatively safe drugs. Can be prescribed on a video first consult, or as re-fills.
  - **List B**: add-on drugs for an existing condition, prescribed in follow-up.
  - **Prohibited**: e.g. Schedule X and NDPS narcotic/psychotropic drugs. Cannot be prescribed by telemedicine.
- Identity, consent and minors (from regulation text, not re-fetched): [MoHFW PDF](https://www.mohfw.gov.in/pdf/Telemedicine.pdf)
  - The RMP must identify themselves to the patient, and prescriptions must carry the registration number.
  - The RMP must verify the patient's name, age and address.
  - Consent is implied when the patient starts the teleconsult. Explicit consent is needed when the RMP or a health worker starts it.
  - A minor may be consulted only with an adult whose identity is established.
- Emergencies: the RMP must give first-aid / immediate advice and refer the patient to in-person or emergency care. Records: the RMP must keep teleconsult records (logs, messages, prescriptions). The 2002 regulations separately require patient records to be kept for 3 years (Reg. 1.3.1). From regulation text, not re-fetched: [MoHFW PDF](https://www.mohfw.gov.in/pdf/Telemedicine.pdf)
- Telemedicine misconduct includes **soliciting patients for telemedicine through advertisements or inducements**. RMPs must follow the same ethics as in-person practice. They may charge an appropriate fee and must give a receipt. From regulation text, not re-fetched: [MoHFW PDF](https://www.mohfw.gov.in/pdf/Telemedicine.pdf)
- There is no telemedicine *statute* in India; the Guidelines are the main instrument — [CMS Expert Guide: digital health and telemedicine – India](https://cms.law/en/int/expert-guides/cms-expert-guide-to-digital-health-apps-and-telemedicine/india)

### Inferences
- If the twin answers "my 3-year-old has fever 102, what should I give?" as Dr Shashi, that is functionally AI counselling, and possibly prescribing if it names a drug or dose. It falls inside the prohibited zone. It is also a problem for Dr Shashi personally, because the Guidelines bind her as an RMP and the output carries her name.
- Lower-risk design: the twin gives **general, non-individualised education** in the doctor's style (e.g. "here is what the doctor usually explains about fever"). It does **intake and red-flag triage**, sends emergencies to 108/112 or the ER, and **books a real consult**. All individual advice and any drug names or doses come only from Dr Shashi in the paid consult. Wi then acts as a "technology platform" under the Guidelines and should meet the platform duties: show her name, qualification and registration number, keep a grievance channel, and verify registration (e.g. via NMC's register or ABDM's HPR).
- The paid consult itself must follow first-consult rules. WhatsApp text-only first consults restrict what she can prescribe, so a video option is useful.

### Gaps
- I could not fetch the official PDF in this session (403/504). Clause numbers and exact wording above should be checked against the primary text by counsel.
- I found no NMC clarification (2020–2026) on whether "general health information by an AI in a doctor's persona" counts as "counselling". **Lawyer to confirm.**
- I did not confirm whether NMC has started any revision of the 2020 Guidelines in 2025–26.

---

## 2. Professional conduct: NMC 2023 Regulations (abeyance), 2002 IMC Code, Oct 2026 NMC advertising guidelines – advertising, endorsement, soliciting, name/photo use, fee-splitting/revenue share

### Takeaway
The 2002 IMC Regulations are the operative ethics code **[IN FORCE]**. The NMC RMP (Professional Conduct) Regulations 2023 are **[ABEYANCE]** since 23 Aug 2023. On 6 Oct 2026 the NMC issued *Guidelines on Ethical Advertising and Public Communication* **[IN FORCE, per secondary sources]**. These explicitly cover AI and messaging apps. They:
- bar AI-fabricated patient content and AI promotional campaigns for commercial interest;
- require AI-origin disclosure;
- bar paid rankings and referral payments;
- make doctors responsible for what intermediaries publish in their name.

The biggest professional risk is that the twin itself is a form of self-promotion or soliciting, and that any per-patient revenue split looks like a commission or fee-splitting.

### Cited Findings
- **Status:** the 2023 RMP Regulations were notified on 2 Aug 2023 and held in abeyance by notification dated 23 Aug 2023 "till further Gazette Notification". The 2002 IMC Regulations continue to apply — [Legality Simplified](https://legalitysimplified.com/?p=36875); [gauravphogat.com explainer](https://gauravphogat.com/glossary/nmc-professional-conduct-regulations/)
- **2002 Code on advertising** — it bars doctors from soliciting patients or advertising. Formal announcements (opening a practice, change of address) and a modest signboard are allowed — [ichelonconsulting summary](https://ichelonconsulting.com/insights/nmc-2026-ethics-code-complete-guide-doctors); primary text: [IMC Regulations 2002 (NMC)](https://www.nmc.org.in/rules-regulations/code-of-medical-ethics-regulations-2002/)
- 2002 Code wording (from regulation text, not re-fetched; check at [NMC 2002 Regulations](https://www.nmc.org.in/rules-regulations/code-of-medical-ethics-regulations-2002/)):
  - **Reg. 6.1:** soliciting patients directly or indirectly, by a physician, group or institution, is unethical.
  - **Reg. 6.1.1:** a physician must not use their name as the subject of advertising or publicity that invites attention to their skill, qualifications or achievements, or that results in self-aggrandisement.
  - **Reg. 6.4 (rebates and commission):** a physician must not give, solicit or receive any gift, gratuity, commission or bonus for referring, recommending or procuring a patient. Fee-splitting is also prohibited.
  - **Reg. 1.4.2:** the registration number must be displayed on prescriptions, certificates and receipts.
- **NMC Guidelines on Ethical Advertising and Public Communication**:
  - Issued by the Ethics and Medical Registration Board as Notice R-13014/01/2024-Ethics on **6 Oct 2026**, effective immediately. To be read with the 2002 Regulations and the NMC Act 2019 — [gauravphogat.com](https://gauravphogat.com/glossary/nmc-professional-conduct-regulations/); [Medical Dialogues](https://medicaldialogues.in/health-news/nmc/nmc-issues-ethical-advertising-public-communication-guidelines-for-doctors-hospitals-details-180731)
  - Official link reported as [nmc.org.in/whats-new/download/1874](https://nmc.org.in/whats-new/download/1874) — [Policy Edge](https://www.policyedge.in/p/nmc-restricts-misleading-medical-ads-paid-rankings-and-ai-generated-testimonials)
  - Dates vary slightly across outlets (6 vs 7 Oct) — [webindia123](https://news.webindia123.com/news/articles/India/20261008/4508228.html)
  - A revision was reported in late Nov 2026 — [MediaNews4U "NMC revises ethical advertising guidelines"](https://www.medianews4u.com/nmc-revises-ethical-advertising-guidelines-what-it-means-for-healthcare-marketers/) **[UNCERTAIN – what changed was not checked]**
- What the 2026 Guidelines say about AI and scope:
  - They define AI and bring AI-generated promotion within the framework.
  - The Board "prohibited AI-generated promotional campaigns for furtherance of commercial interests".
  - Doctors may not use AI to create or manipulate a patient's image, testimonial, voice or clinical information.
  - Material AI content needs "appropriate disclosure".
  - Scope covers social media, websites, **WhatsApp, Telegram** and other messaging, podcasts and influencer marketing.
  - Sources: [Medical Dialogues – AI promotional campaigns barred](https://medicaldialogues.in/health-news/nmc/doctors-hospitals-cannot-use-ai-generated-promotional-campaigns-for-commercial-interest-nmc-180796); [Medical Dialogues – AI testimonials barred](https://medicaldialogues.in/amp/health-news/nmc/nmc-bars-ai-generated-patient-testimonials-180811); [MedBound Times](https://www.medboundtimes.com/india/nmc-social-media-ai-promotion-guidelines-doctors-2026)
  - Policy Edge reads the rules as **not a blanket ban** on AI-generated healthcare communication. AI may not fabricate patient experiences, images, voices or outcomes. Where AI promotional content is allowed, its origin must be identified — [Policy Edge](https://www.policyedge.in/p/nmc-restricts-misleading-medical-ads-paid-rankings-and-ai-generated-testimonials)
- Other provisions of the 2026 Guidelines (clause numbers as summarised by [gauravphogat.com](https://gauravphogat.com/glossary/nmc-professional-conduct-regulations/)):
  - Promotional testimonials are barred even with patient consent (cl. 8.1(ii), 6.2).
  - Superiority or guaranteed-outcome claims are barred (8.1(iii), 8.3).
  - Doctors may not endorse drugs or devices (8.1(iv)).
  - Referral fees and gifts are barred (8.1(vii)).
  - Commercial relationships in public health communication must be disclosed (8.1(xi)).
  - Buying or manipulating followers, reviews or rankings is barred (8.1(xii)).
  - The doctor's name, qualifications and registration number must appear on posts (Expl. III to cl. 3.2).
  - Fear-based messaging that drives tests or procedures is barred (8.1(i)).
- Platforms and intermediaries under the 2026 Guidelines:
  - Healthcare platforms hosting doctors must keep transparent listings. Paid ranking is prohibited.
  - **Doctors remain responsible even when material is published through an agency or intermediary.**
  - Payment arrangements tied to procuring or referring individual patients are barred.
  - Discounts and coupons must not solicit patients.
  - Source: [Policy Edge](https://www.policyedge.in/p/nmc-restricts-misleading-medical-ads-paid-rankings-and-ai-generated-testimonials)
- Penalties under the 2026 Guidelines are graded: warning with ethics training, then censure, then a monetary penalty, then suspension. Removal from the register follows repeated breaches, after a show-cause notice (cl. 10.1–10.2). State Medical Councils act — [gauravphogat.com](https://gauravphogat.com/glossary/nmc-professional-conduct-regulations/); [Policy Edge](https://www.policyedge.in/p/nmc-restricts-misleading-medical-ads-paid-rankings-and-ai-generated-testimonials)
- The 2026 Guidelines cite Writ Petition (Civil) No. 1160/2023 as background — [NMC Advertising Guidelines 2026 summary (medgrowthengine)](https://medgrowthengine.ai/nmc-advertising-guidelines-hospitals-india/) (secondary, low authority)

### Inferences
- **Name/photo/voice in a twin:** marketing a twin that "is Dr Shashi" risks breaching 2002 Reg. 6.1.1 (using one's name for publicity and self-aggrandisement) and the 2026 AI-promotion rules. To reduce risk:
  - Position the twin as a **factual, labelled information service** that is not promotional. Avoid superiority claims ("best paediatrician"), testimonials and outcome claims.
  - Show her name, qualifications and registration number.
  - Label every message and the profile as AI.
- **Never use AI to synthesise patient stories** or "case histories" as testimonials. Anonymised educational cases need consent and must not be promotional.
- **Revenue model:**
  - A per-booking commission *paid by the doctor to Wi*, or Wi paying her per referred patient, looks like the "commission for procuring patients" or fee-splitting barred by Reg. 6.4 and cl. 8.1(vii).
  - Safer structures to discuss with counsel: a flat platform/SaaS fee the doctor pays Wi that does not depend on patient volume; or a separate fee Wi charges patients for the platform service, shown openly, with the doctor's professional fee paid to her in full and receipted. **Lawyer to confirm.**
  - Licensing fees for her likeness (see §6) must be kept separate from patient flow.
- Wi must not run paid ranking or "featured doctor" placements, and must not offer discounts that solicit patients.

### Gaps
- The full text of the 6 Oct 2026 notice and its reported November revision was not read in this session. AI-avatar/digital-twin specifics, if any, are unverified.
- I found no NMC ruling on AI "digital twins" or doctor chatbots specifically.
- Whether the 2023 Regulations (which had more permissive rules on social media and platform fees) will be revived is unknown.

---

## 3. AI-specific health guidance and software-as-a-medical-device (ICMR, CDSCO)

### Takeaway
ICMR's 2023 AI ethics guidelines are **[NON-BINDING]**. They push human oversight, accountability, consent and transparency. CDSCO **finalised** its Medical Device Software guidance on 21 Jul 2026 **[IN FORCE as guidance under MDR 2017]**. It expressly covers AI/ML software with a medical purpose. A twin that only gives general information and books appointments probably falls outside "medical purpose". One that diagnoses, triages for treatment decisions or recommends treatment risks being device software and needing a CDSCO licence.

### Cited Findings
- **CDSCO Medical Device Software guidance**:
  - Draft issued 21 Oct 2025. It split SiMD from SaMD and classified SaMD by intended use under the MDR 2017 First Schedule — [Nishith Desai](https://nishithdesai.com/research-and-articles/hotline/pharma-healthcare-update/the-next-frontier-in-medtech-regulation-dissecting-cdscos-draft-guidance-on-medical-device-software-15465); [India Briefing](https://www.india-briefing.com/news/cdsco-draft-guidance-medical-software-40691.html)
  - Final guidance issued **21 Jul 2026** (Doc No. CDSCO/MD/GD/MDSW/01/2026). "Medical device software" (MDSW) covers any software with a medical purpose, including SaMD, SiMD and AI-enabled medical software. It uses risk classes A–D and sets lifecycle considerations specific to AI/ML MDSW — [Nishith Desai – From code to compliance](https://www.nishithdesai.com/research-and-articles/hotline/pharma-healthcare-update/from-code-to-compliance-decoding-indias-medical-device-software-guidance-15623); [Emergo by UL](https://www.emergobyul.com/news/india-cdsco-finalizes-guidance-medical-device-software?linkId=987899634); [NatLawReview](https://natlawreview.com/article/code-compliance-decoding-indias-medical-device-software-guidance)
  - Commentators say the guidance explains how the existing MDR 2017 applies rather than creating new law — [Cyril Amarchand blog](https://corporate.cyrilamarchandblogs.com/2026/01/medical-device-as-software-has-cdsco-guidance-changed-the-rules/)
- Press framing: "AI diagnostic software now needs medical device licence" — [the420.in](https://the420.in/?p=109883) (secondary, low authority)
- **ICMR Ethical Guidelines for Application of AI in Biomedical Research and Healthcare (March 2023)** are non-binding ethical principles. They include autonomy and human oversight, safety and risk minimisation, trustworthiness, data privacy, accountability and liability, inclusiveness, and transparency. They apply to everyone developing or deploying AI for health. From the document, not re-fetched: [ICMR guidelines PDF](https://main.icmr.nic.in/sites/default/files/upload_documents/Ethical_Guidelines_AI_Healthcare_2023.pdf)

### Inferences
- Classification turns on **intended use and claims**. Avoid marketing or functions such as "diagnoses", "tells you what condition you have", "recommends treatment" or "symptom checker". Keep the twin to general education, administrative intake and booking, plus a fixed emergency-escalation rule. This keeps it nearer "non-medical-purpose" software.
- Under the TPG (§1), an *AI assisting the RMP* is allowed. A doctor-facing intake summary that Dr Shashi reviews before the consult is a lower-risk pattern for both TPG and CDSCO.

### Gaps
- I did not read the final CDSCO guidance itself. Whether it lists "wellness", "general information" or "administrative" software as out of scope, and the exact AI clauses, are unconfirmed. **Regulatory consultant / lawyer to confirm classification.**
- I found no NMC AI-in-practice guidance for 2024–2026 beyond the advertising guidelines.

---

## 4. Data protection and platform law: DPDP Act 2023 + DPDP Rules 2025, IT Rules, Digital India Act, ABDM

### Takeaway
The DPDP Rules were notified on 13/14 Nov 2025 with **phased commencement** **[IN FORCE – PHASED]**. The Data Protection Board provisions are live. The main data-fiduciary duties (notice, consent, security, breach reporting, children's verifiable parental consent) start at the end of an ~18-month runway, around May 2027. Build for them now. Health data has no separate "sensitive" category in the DPDP Act. The healthcare carve-out from the children's rules covers clinical establishments and healthcare professionals *for providing health services*. It may not cover Wi's AI twin.

### Cited Findings
- **Notification and phasing:**
  - The DPDP Rules 2025 were notified in Nov 2025. Sources give 13 or 14 Nov; check the Gazette — [PIB document](https://static.pib.gov.in/WriteReadData/specificdocs/documents/2025/nov/doc20251117695301.pdf); [Tribune](https://www.tribuneindia.com/news/business/govt-notifies-digital-personal-data-protection-rules-rollout-in-phases-specified-obligations-for-data-fiduciaries)
  - Rollout is in three phases. Rules 1, 2 and 17–21 (Data Protection Board) took effect immediately. Consent-manager registration follows later. The overall compliance timeline is about 18 months — [Mondaq](https://www.mondaq.com/india/data-protection/1775140/from-draft-to-reality-key-changes-in-indias-dpdp-rules-2025); [SCC Online](https://www.scconline.com/blog/post/2025/12/26/digital-personal-data-protection-rules-2025-key-highlights/); [AZB](https://www.azbpartners.com/?p=87811); [Baker Botts](https://ourtake.bakerbotts.com/post/102lund/india-notifies-final-rules-for-digital-data-protection-act)
- **Children:**
  - Rule 10 requires *verifiable* parental consent for children (under 18 under the Act), through reliable age/identity checks.
  - The Fourth Schedule Part A exempts clinical and mental-health establishments and healthcare professionals from s.9(1) and s.9(3) (parental consent; tracking/behavioural monitoring). The exemption is limited to defined purposes such as providing health services — [Mondaq](https://www.mondaq.com/india/data-protection/1775140/from-draft-to-reality-key-changes-in-indias-dpdp-rules-2025); [SCC Online](https://www.scconline.com/blog/post/2025/12/26/digital-personal-data-protection-rules-2025-key-highlights/)
- Penalties under the DPDP Act schedule go up to ₹250 crore per breach, e.g. for failing to keep reasonable security safeguards. From Act text, not re-fetched: [DPDP Act 2023 (MeitY)](https://www.meity.gov.in/static/uploads/2024/06/2bf1f0e9f04e6fb4f8fef35e82c42aa5.pdf)
- **IT Rules:**
  - The IT (Intermediary Guidelines and Digital Media Ethics Code) Rules 2021 apply to Wi as an intermediary or publisher of AI content.
  - MeitY proposed amendments in Oct 2025 to label "synthetically generated information". My understanding is that these were finalised in early 2026, but **[UNCERTAIN – not verified in this session]**.
  - The proposed **Digital India Act** has not been enacted as far as I know **[UNCERTAIN/DRAFT]**.
  - Reference: [MeitY IT Rules page](https://www.meity.gov.in/)
- **ABDM:** the Healthcare Professionals Registry (HPR) lets a platform verify a doctor's registration. ABDM integration is voluntary for private platforms — [ABDM](https://abdm.gov.in/) (not re-fetched)

### Inferences
- Wi will be a "data fiduciary" processing health data from WhatsApp chats. Plan for the following:
  - Itemised notice and specific consent before the first health question.
  - Purpose limitation, e.g. using chats to train or improve the twin needs separate consent.
  - Deletion when the purpose ends.
  - Breach reporting to the Board and to users.
  - A grievance officer.
  - Meta/WhatsApp as a processor, and cross-border transfer checks. Under DPDP s.16, transfers are allowed except to blacklisted countries.
- **Children:** since the exemption may not reach an AI platform, the simplest compliant approach is to **block under-18 users from using the twin directly**. Allow a parent to ask about their child, with the parent as the data principal, and route paediatric cases to a consult. This also matches the TPG rule that a minor consults only with an adult present.
- **Anonymising case histories** for the twin's knowledge base: DPDP does not apply to truly anonymised data, but re-identification risk in small specialties is real. Get the doctor's patients' consent, or use only her published or general teaching material.

### Gaps
- Exact phase dates (e.g. whether core obligations start on 13 or 14 May 2027) were not confirmed from the Gazette.
- The status of the 2025–26 IT Rules synthetic-content amendment was not verified. **Lawyer to confirm.**
- Whether Wi or the doctor is the data fiduciary for consult records (possibly joint) needs counsel.

---

## 5. Liability: Consumer Protection Act, medical negligence, platform vs doctor; Drugs and Magic Remedies Act

### Takeaway
Medical negligence is actionable as "deficiency in service" under the Consumer Protection Act 2019 **[IN FORCE]**, which covers online transactions. Whether a *platform* is liable for a doctor's negligence is **unsettled**. A platform that generates the advice itself, through an AI twin, is going beyond "connecting" and is likely to be treated as a service provider. Twin output could expose **both** Wi (as service provider/advertiser) and Dr Shashi (professionally, since it carries her name).

### Cited Findings
- There is no telemedicine statute. Medical negligence is a deficiency in service under the CPA. The 2019 Act's definition of "consumer" includes transactions "offline or online through electronic means" — [CMS Expert Guide](https://cms.law/en/int/expert-guides/cms-expert-guide-to-digital-health-apps-and-telemedicine/india); [PMC: Medico-legal aspects of telemedicine in India](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC10448835/)
- Platform liability for doctors' negligence "remains unanswered". Platforms say they only connect people, but consumer law may override this where platforms go beyond a simple connecting role. Consumer commissions have begun receiving telemedicine complaints — [NUJS Law Review (Bhattacharya)](https://nujslawreview.org/wp-content/uploads/2022/11/15.2-Bhattacharya-3.pdf); [Khurana & Khurana](https://www.khuranaandkhurana.com/regulatory-issues-in-telemedicine-platform-models)
- A critical analysis of the CPA 2019 from doctors' perspective, including pecuniary jurisdiction (District Commission up to ₹1 crore by amount paid) — [IJME comment](https://ijme.in/articles/comment-the-consumer-protection-act-2019-a-critical-analysis-from-a-medical-practitioners-perspective/?galley=print)
- Medical services were brought under consumer law by *IMA v V.P. Shantha* (SC 1995). In *Bar of Indian Lawyers v D.K. Gandhi* (SC, May 2024), the Court excluded advocates and said *V.P. Shantha* needs reconsideration by a larger bench **[UNCERTAIN – larger-bench outcome not checked]**. Case references from memory, not fetched; **lawyer to confirm**.
- The **Drugs and Magic Remedies (Objectionable Advertisements) Act 1954** bans advertisements suggesting a drug cures or treats scheduled diseases and conditions (e.g. diabetes, cancer, obesity, sexual disorders). This matters if the twin promotes products. From Act text, not re-fetched: [India Code – DMR Act](https://www.indiacode.nic.in/handle/123456789/1412)

### Inferences
- Contract allocation between Wi and the doctor should cover the following (**lawyer to draft**):
  - Wi is responsible for the twin's software, guardrails and hosting.
  - The doctor is responsible for content she approves and for the paid consults.
  - Mutual indemnities.
  - Professional indemnity insurance for her that covers teleconsults; ask the insurer whether AI-twin content is excluded.
  - Tech E&O and cyber cover for Wi.
- Indemnities do not bind patients or State Medical Councils. The real protection is product design: no individual advice from the twin, a clear "AI, not Dr X" label, and a fast route to the human.
- The twin must not name or endorse specific branded products, supplements or "remedies".

### Gaps
- I found no reported Indian judgment on liability for AI-generated health advice, or on AI chatbots specifically.
- I did not verify whether the CCPA's 2023 endorsement guidance for health and wellness influencers applies to a doctor twin. It likely does if the twin recommends products. **Lawyer to confirm.**

---

## 6. Personality / publicity rights: name, likeness and voice of the doctor

### Takeaway
Delhi HC has granted a long run of (mostly interim, ex parte) injunctions in 2024–2026 protecting **name, image, likeness, voice and persona against AI clones, deepfakes and chatbots**. Using Dr Shashi's persona without clear, written, scoped consent is a legal risk. With consent, the contract terms decide what Wi may do.

### Cited Findings
- **Ankur Warikoo (26 May 2025):** an order protecting name, likeness, image and voice against AI and deepfake use — [Delhi HC order](https://delhihighcourt.nic.in/app/downloadOrderbByDate/CS%28COMM%29/514/2025/26-05-2025)
- **Rajat Sharma:** an ex parte order in Dec 2024, later a permanent bar on deepfakes — [Bar & Bench](https://www.barandbench.com/news/delhi-high-court-bars-misuse-of-ai-deepfakes-infringing-rajat-sharmas-personality-rights)
- **R. Madhavan (22 Dec 2025):** interim relief against AI deepfakes and unauthorised commercial use of name, image, likeness and voice — [Hogan Lovells AI case tracker](https://digital-client-solutions.hoganlovells.com/resources/ai-litigation-case-law-tracker/case/ranganathan-madhavan-v-g-filmz-studioz/decision/43)
- **Jubin Nautiyal (Feb 2026):** AI platforms restrained from AI voice models, **digital avatars** and imitations — [Bar & Bench](https://www.barandbench.com/news/delhi-high-court-protects-personality-rights-of-singer-jubin-nautiyal)
- **Sonakshi Sinha:** a John Doe order covering AI tools "including chatbots" — [LiveLaw](https://www.livelaw.in/amp/high-court/delhi-high-court/delhi-high-court-protects-personality-rights-of-actress-sonakshi-sinha-orders-takedown-of-obscene-ai-content-527523)
- **Aman Gupta (2026)** — [LiveLaw](https://www.livelaw.in/amp/high-court/delhi-high-court/delhi-high-court-protects-entrepreneur-aman-guptas-personality-rights-orders-takedown-of-ai-obscene-content-533620)
- **Yuvraj Singh (2026)** — [LiveLaw](https://www.livelaw.in/high-court/delhi-high-court/delhi-high-court-protects-cricketer-yuvraj-singhs-personality-rights-against-ai-misuse-orders-take-down-of-deepfakes-543872)
- Most of these are interim orders. They protect celebrities, and the reasoning rests on goodwill and commercial value of persona — [search-result summaries above; orders not read in full]

### Inferences
- A non-celebrity doctor has weaker "celebrity" standing, but privacy (*Puttaswamy*), passing off and DPDP (voice and face are personal data) still apply. Consent is essential either way.
- Contract terms for the doctor licence (**lawyer to draft**):
  - A written, specific, revocable licence of name, photo, voice and style, limited to the twin on Wi's channels.
  - No voice cloning unless separately agreed.
  - The doctor approves the knowledge base and the guardrail/persona prompt.
  - A right to review transcripts or samples.
  - A kill-switch, takedown SLA and deletion of the model, voice and persona data on termination.
  - No sublicensing.
  - The twin is always labelled AI.
  - Liability and indemnity split.
  - She warrants a valid NMC/SMC registration and tells Wi of any suspension.
  - The licence fee is fixed and not per-patient (see §2 fee-splitting).
  - Each side's data-protection role.
  - Insurance.
  - Exclusivity, if any.

### Gaps
- No Indian case involves a professional (doctor or lawyer) licensing their own persona to an AI. Enforceability of particular clauses needs counsel.

---

## 7. US and EU comparisons

### Takeaway
The US regulates by function and state law. FDA's Jan 2026 CDS revision is aimed at clinicians and does not address patient-facing chatbots; existing device policies still apply. States are moving fast on AI disclosure and bans on AI posing as a professional. The EU AI Act's chatbot transparency duty (Art. 50(1)) **applies from 2 Aug 2026**. High-risk obligations for AI medical devices were pushed to **Aug 2028** by the Digital Omnibus. The common theme is that the AI must say it is an AI, must not pose as a licensed clinician, and must have a human path.

### Cited Findings
- **FDA CDS guidance:**
  - Revised final guidance issued Jan 2026, superseding 2022. FDA's page lists a 29 Jan 2026 version superseding 6 Jan — [FDA CDS guidance page](https://www.fda.gov/regulatory-information/search-fda-guidance-documents/clinical-decision-support-software)
  - It remains HCP-focused, with no new policy for patient chatbots or symptom checkers. Device policies still apply to patient-facing device functions — [Covington](https://www.cov.com/en/news-and-insights/insights/2026/01/5-key-takeaways-from-fdas-revised-clinical-decision-support-cds-software-guidance)
  - It expands enforcement discretion, including for some generative-AI features — [Orrick](https://www.orrick.com/en/insights/2026/01/fda-eases-oversight-for-ai-enabled-clinical-decision-support-software-and-wearables); [Polsinelli](https://www.polsinelli.com/food-drug-device/publications/new-year-digital-health-fda-updates-guidance-documents)
- **Illinois WOPR Act (HB 1806, Aug 2025):** bans AI from providing therapy or making therapeutic decisions. Fines up to $10,000. Administrative and supplementary AI support is allowed — [Holland & Knight](https://hklaw.com/en/insights/publications/2025/08/new-illinois-law-restricts-use-of-ai-in-mental-health-therapy); [Axios](https://www.axios.com/local/chicago/2025/08/06/illinois-ai-therapy-ban-mental-health-regulation)
- Nevada passed a similar law earlier — [DeepLearning.AI The Batch](https://www.deeplearning.ai/the-batch/illinois-follows-nevada-prohibiting-certain-uses-of-chatbots-unless-used-by-licensed-therapists)
- **California:**
  - AB 3030 (effective 1 Jan 2025) requires disclosure when generative AI is used in patient clinical communications, plus instructions for reaching a human — [Health Journalism](https://healthjournalism.org/blog/2025/08/states-crack-down-on-ai-for-behavioral-health-care)
  - The disclaimer is exempt when a licensed provider reviews the message (from statute, not re-fetched).
  - AB 489 bars AI from implying it is a licensed health professional. I believe it was signed in Oct 2025 **[UNCERTAIN – status not confirmed in this session]** — [Health Journalism](https://healthjournalism.org/blog/2025/08/states-crack-down-on-ai-for-behavioral-health-care)
- State activity across the US (Texas, Utah and others) — [LexisNexis State Net](https://www.lexisnexis.com/community/insights/legal/capitol-journal/b/state-net/posts/state-legislatures-continue-to-tackle-ai-use-in-healthcare)
  - Texas: TRAIGA (HB 149, effective 1 Jan 2026) requires health-care providers to disclose AI use to patients.
  - Utah: HB 452 (2025) requires disclosure for mental-health chatbots and its AI Policy Act requires disclosure for regulated occupations.
  - These Texas and Utah specifics are from memory and were not verified in this session **[UNCERTAIN]**.
- **FTC:** Operation AI Comply (Sept 2024), including DoNotPay's "robot lawyer" claims, and 6(b) orders to AI companion-chatbot firms (Sept 2025). From memory, not fetched **[UNCERTAIN – verify at ftc.gov]**.
- **EU AI Act:**
  - Art. 50(1) (tell people they are talking to an AI) is untouched by the Digital Omnibus and applies from **2 Aug 2026**.
  - High-risk dates moved: stand-alone (Annex III) systems to 2 Dec 2027; AI in products regulated under Annex I, such as MDR medical devices, to 2 Aug 2028.
  - The Omnibus is reported as Regulation (EU) 2026/1744, in force 27 Jul 2026 **[confirm in OJ]**.
  - The Art. 50(2) marking grace date conflicts between sources (2 Dec 2026 vs 2 Feb 2027).
  - Sources: [CMS](https://cms.law/en/gbr/publication/The-EU-s-Digital-Omnibus-on-AI-What-the-Provisional-Agreement-Really-Changes); [Gibson Dunn](https://www.gibsondunn.com/eu-ai-act-omnibus-agreement); [vLex](https://vlex.com/vid/yes-august-2-still-1131227875); [Taylor Wessing](https://www.taylorwessing.com/de/global-data-hub/2026/the-digital-omnibus-proposal/gdh---the-digital-omnibus-changes-to-the-ai-act); [Ropes & Gray on Art. 50](https://www.ropesgray.com/en/insights/viewpoints/2026/08/102nfqm/you-talkin-to-me-operationalising-the-eu-ai-acts-transparency-obligations)
- **EU MDR 2017/745 Rule 11:** software that gives information used for diagnostic or therapeutic decisions is at least Class IIa, which makes it high-risk under the AI Act via Annex I. GDPR Art. 9 treats health data as special-category. From regulation text, not re-fetched: [EUR-Lex MDR](https://eur-lex.europa.eu/eli/reg/2017/745/oj)

### Inferences
- If Wi ever serves EU or US users, the WhatsApp twin needs Art. 50 AI disclosure (EU). A health-advice twin would also likely trigger MDR Class IIa or higher plus AI Act high-risk obligations (EU), or state disclosure and anti-impersonation laws (CA, TX, UT), and an outright ban on mental-health "therapy" twins in IL and NV. Geo-restrict to India at launch.
- The India TPG rule (AI may not counsel) is in practice **stricter** than US federal rules. It matches the direction of the Illinois and California laws.

### Gaps
- California AB 489, Texas and Utah specifics, and FTC actions were not verified against primary sources in this session.
- FDA's planned FY26 revision of its mobile medical apps policy, which may cover patient-facing AI, has unknown status.

---

## 8. Practical guardrails used by industry, and the resulting onboarding checklist for Dr Shashi

### Takeaway
The guardrails below follow from the sources above. They are the minimum for an Indian launch, and every one of them traces to a rule.

### Cited Findings
- AI may only *assist* the RMP. It may not counsel or prescribe, and the RMP must talk directly to the patient — [IBA](https://www.ibanet.org/article/15234243-b534-45f6-b303-4919cfe9a2dc)
- AI-origin disclosure, no fabricated testimonials or voices, and the doctor's name, qualification and registration number on communications — [Policy Edge](https://www.policyedge.in/p/nmc-restricts-misleading-medical-ads-paid-rankings-and-ai-generated-testimonials); [gauravphogat.com](https://gauravphogat.com/glossary/nmc-professional-conduct-regulations/)
- AI disclosure plus a path to a human clinician (California AB 3030) — [Health Journalism](https://healthjournalism.org/blog/2025/08/states-crack-down-on-ai-for-behavioral-health-care)
- AI must not pose as a licensed professional (California AB 489, Illinois WOPR) — [Holland & Knight](https://hklaw.com/en/insights/publications/2025/08/new-illinois-law-restricts-use-of-ai-in-mental-health-therapy)
- Verifiable parental consent for children (DPDP Rule 10) — [SCC Online](https://www.scconline.com/blog/post/2025/12/26/digital-personal-data-protection-rules-2025-key-highlights/)
- Chatbot disclosure from 2 Aug 2026 (EU Art. 50) — [vLex](https://vlex.com/vid/yes-august-2-still-1131227875)

### Inferences (recommended guardrails, to be confirmed by counsel)
1. **Identity label:**
   - The first message, the profile name and every reply footer say something like "AI assistant trained on Dr Shashi's public guidance — not Dr Shashi, and not a medical consultation."
   - Never use first-person "I examined / I recommend for you".
   - Never clone her voice for outputs unless separately licensed and labelled.
2. **No diagnosis, no prescribing, no dosing, no drug or brand names for the individual.** Give general education only, and refuse individual-specific questions with a handoff to "book Dr Shashi".
3. **Emergency escalation:** a deterministic red-flag classifier (chest pain, stroke signs, breathing difficulty, suicidal ideation, pregnancy bleeding, infant fever, poisoning) sends people to 112/108 and the nearest ER, and stops the chat. Note that, per Wi's own repo policy, extraction should use a narrow LLM call rather than regex.
4. **Age gate:** 18+ only for direct use. Questions about children come via the parent and lead to a consult.
5. **Mental health:** route to a human or helpline only (e.g. Tele-MANAS 14416). Do not run a "therapy twin".
6. **Doctor control:** she approves the knowledge base and persona prompt. A periodic transcript sample goes to her. She has a kill-switch.
7. **Records:** keep twin transcripts and consult records under a defined retention (2002 Reg. 1.3.1: 3 years for patient records). Reconcile this with DPDP's delete-when-purpose-ends rule.
8. **Consent and privacy:** DPDP-style notice and consent before health data is collected, separate opt-in for using chats to improve the model, a grievance officer, and a breach plan.
9. **Commercial terms:**
   - A flat licence or SaaS fee, with no per-patient commission and no paid ranking.
   - The consult fee is shown openly and receipted by the doctor with her registration number.
   - No discounts or coupons used to solicit patients.
   - No testimonials, no superiority claims, no product endorsements.
10. **Platform duties under the TPG:** verify her registration (NMC IMR / State Medical Council / ABDM HPR), list her credentials, keep a grievance channel, and make first consults by video when prescribing may be needed.
11. **Geo-fence to India** until EU/US analysis is done.

### Gaps
- I found no published Indian industry code for AI doctor twins, and no NMC precedent on one. The startup should consider asking its State Medical Council or the NMC Ethics Board for written clarification, or get a formal legal opinion before launch.
