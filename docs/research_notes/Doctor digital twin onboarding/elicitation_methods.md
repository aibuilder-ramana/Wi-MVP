# Knowledge-elicitation methods for capturing a clinician's tacit reasoning (for an AI twin)

Researched 2026-12-10. Every claim below has an inline source. Anything I could not verify against a source is listed under Gaps, not stated as fact.

## 1. Which elicitation methods work best for clinical reasoning (CTA, CDM, ACTA, think-aloud, case-based, repertory grids, laddering, vignettes)?

### Takeaway
The strongest practical method is incident- and case-based Cognitive Task Analysis. Use the Critical Decision Method (CDM) on real past cases, the ACTA knowledge audit for cues, shortcuts and novice errors, and a simulation (vignette) interview where the case is revealed one step at a time. For diagnostic reasoning specifically, add concurrent think-aloud on fresh vignettes. Retrospective accounts drift toward rationalisation, and concurrent think-aloud is more faithful. Laddering is the most productive structured technique in a medical diagnostic domain. Unstructured "explain how you do it" interviews and plain protocol analysis are the least efficient.

### Cited Findings
**CTA effectiveness**
- A meta-analysis found the overall effect of CTA-based instruction is large (Hedges's g = 0.871). Effect sizes vary a lot with the CTA method and the training context, and the evidence base is small. — [Tofel-Grehl & Feldon, CTA-based training meta-analysis](https://digitalcommons.usu.edu/itls_facpub/384); [Human Factors record](https://journals.sagepub.com/doi/10.1177/0018720812451994)

**Critical Decision Method (Klein, Calderwood & MacGregor, 1989)**
- CDM is a variant of Flanagan's critical incident technique. It adds probes for the basis of perceptual and conceptual discriminations, typicality judgments and critical cues. It was built for settings with time pressure, a lot of information and changing conditions. — [Klein et al. 1989 / DTIC](https://apps.dtic.mil/sti/pdfs/ADA199076.pdf); [SAGE encyclopedia entry](https://sk.sagepub.com/ency/edvol/embed/the-sage-encyclopedia-of-educational-technology/chpt/critical-decision-method)
- The interview reviews one incident in several "sweeps": incident selection and recall, timeline verification and decision-point identification, progressive deepening, and "what-if" queries. — [eScholarship CDM description](https://escholarship.org/content/qt0vx9s07v/qt0vx9s07v.pdf?t=qwi2og); [CDM slides](https://www.slideshare.net/ESS/critical-decision-method-cdm)
- AHRQ's health-IT toolkit gives the CDM procedure in 9 steps:
  1. Define the scenario (usually non-routine).
  2. Pre-define the probes.
  3. Choose SMEs who were the primary decision makers.
  4. Get the account from beginning to end.
  5. Build a timeline of events and of thoughts.
  6. Split it with the SME into about 4–5 phases or decision points.
  7. Probe each phase.
  8. Transcribe the audio.
  9. Build tables of probes and answers.

  It lists an audio recorder as required. Its limits are that the method needs a skilled interviewer and rests on verbal accounts, which may not match the actual cognition. — [AHRQ Critical Decision Method](https://digital.ahrq.gov/health-it-tools-and-resources/evaluation-resources/workflow-assessment-health-it-toolkit/all-workflow-tools/critical-decision-method)

**Applied CTA (Militello & Hutton, 1998)**
- ACTA is a streamlined CTA for practitioners who are not cognitive psychologists. It has four parts: a task diagram, a knowledge audit, a simulation interview and a cognitive demands table. — [Navy tech report NPRDC-TN-98-4 / DTIC](https://apps.dtic.mil/sti/pdfs/ADA335225.pdf); [ALNAP summary](https://library.alnap.org/node/67352)
- **Task diagram:** ask the expert "Can you break this task down into less than six, but more than three steps?" Then ask which steps need difficult judgments, assessments or problem-solving, and focus the rest of the work on those. — [Commoncog summary of ACTA](https://commoncog.com/an-easier-method-for-extracting-tacit-knowledge/)
- **Knowledge-audit probes.**
  - Basic: Past & Future, Big Picture, Noticing, Job Smarts, Opportunities/Improvising, Self-Monitoring.
  - Optional: Anomalies ("something that should have happened but didn't"), Equipment Difficulties.
  - Method: for each probe, get a specific example, dig into the critical cues and strategies, then ask what errors a less experienced person would make. Drop the low-yield probes after a few interviews. — [Commoncog](https://commoncog.com/an-easier-method-for-extracting-tacit-knowledge/)
- **Simulation interview:**
  - Present a challenging scenario one event at a time and say "imagine you are the [role] in the incident".
  - For each event, probe situation assessment, actions, critical cues and potential errors.
  - Fidelity of the simulation is not important.
  - Interview several experts, and compare experts with novices on the same scenario. — [Commoncog](https://commoncog.com/an-easier-method-for-extracting-tacit-knowledge/)
- ACTA has been customised for emergency medical care, in the design of a device. — [arXiv 2108.05622](https://arxiv.org/pdf/2108.05622)

**Think-aloud: concurrent vs retrospective**
- Ericsson & Simon treat verbal reports as data. They argue that a clear think-aloud instruction ("say everything that goes through your mind") does not change the cognitive process. They also hold that concurrent protocols are more valid than retrospective reports, especially for long tasks. — [Ericsson & Simon 1980](https://www3.nd.edu/~ghaeffel/Ericsson&Simon(1980).pdf); [PMC review](https://pmc.ncbi.nlm.nih.gov/articles/PMC6099082)
- **Contradiction:** Russo et al. found that concurrent think-aloud changed accuracy on 2 of 4 tasks and made responses slower (reactivity). They also found that retrospective protocols showed "substantial forgetting or fabrication" in all tasks. — [Russo, Johnson & Stephens 1989, Memory & Cognition](https://link.springer.com/content/pdf/10.3758/BF03202637.pdf)
- Kuusela & Paul found concurrent protocols outperformed retrospective ones overall. Retrospective protocols gave more statements about the final choice. — [PubMed 10997234](https://pubmed.ncbi.nlm.nih.gov/10997234/)
- Post-hoc rationalisation can happen unintentionally, so collect both concurrent and retrospective reports where you can. — [PMC review](https://pmc.ncbi.nlm.nih.gov/articles/PMC6099082)
- Ericsson's chapter in the Cambridge Handbook of Expertise recommends capturing expert thought through concurrent verbalisation during performance on representative tasks. — [Cambridge Handbook chapter](https://www.cambridge.org/core/books/cambridge-handbook-of-expertise-and-expert-performance/capturing-expert-thought-with-protocol-analysis-concurrent-verbalizations-of-thinking-during-experts-performance-on-representative-tasks/B37730C7F26C5A839A0D0F2FAD2387B0)

**Clinical reasoning: think-aloud, illness scripts, vignettes**
- Think-aloud makes clinical reasoning explicit. It shows reasoning as a repeating cycle of gathering and analysing data until a diagnosis forms. — [PMC6346281](https://pmc.ncbi.nlm.nih.gov/articles/PMC6346281)
- Illness-script theory: expert knowledge compiles into list-like scripts of enabling conditions, the fault or mechanism, and consequences (signs and symptoms). These scripts are matched against cues. Think-aloud on 20 patient problems showed that expert nurses' knowledge could be described as scripts. — [Illness scripts in nursing, PMC9290845](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC9290845/)
- A vignette exam used 12 cases (6 simple, 6 complex), and faculty think-aloud helped build its scoring rubric. — [PMC search result, clinical vignettes](https://pmc.ncbi.nlm.nih.gov/articles/PMC4597940)
- In a three-case study of medical students, the cognitive actions used mattered more than the categories of diagnostic knowledge for reaching a correct solution. — [BMC Med Educ](https://bmcmededuc.biomedcentral.com/articles/10.1186/s12909-022-03990-8/tables/2)

**Structured techniques (repertory grid, laddering, card sort)**
- Burton, Shadbolt, Rugg & Hedgecock compared structured interview, protocol analysis, card sort and laddered grid, using 8 experts in each of two domains. Protocol analysis was the least efficient technique, despite being widely used. — [Southampton eprint 252310](https://eprints.soton.ac.uk/252310/)
- Corbridge et al. (1994) compared laddering with three other techniques in a **medical diagnostic** domain and found laddering the most productive. — [Bond Univ record](https://research.bond.edu.au/en/publications/laddering-technique-and-tool-use-in-knowledge-acquisition/)
- The core knowledge-acquisition toolkit has stayed stable since the late 1980s: protocol analysis, laddering and repertory grids. — [Shadbolt, O'Hara & Crow 1999](https://eprints.soton.ac.uk/252281/1/shadbolt-ohara-crow_experimental_evaluation.pdf)

### Inferences
- For a doctor twin, the three methods each cover a different part of the job:
  - **CDM on 5–10 of his own memorable or hard cases** gives cues, red flags and decision points.
  - **ACTA simulation interviews with vignettes revealed step by step** give questioning order. "What do you ask next, and why?" is the same as revealing the case one event at a time.
  - **Laddering** ("why does that matter?" / "what kinds of X are there?") builds the taxonomy of differentials and the "if X then ask Y" structure.
- Time pressure in a consult makes concurrent think-aloud on fresh vignettes worth doing. Retrospective "how do you approach chest pain" answers will be cleaned-up textbook versions, not his real practice.
- The ACTA "what would a novice get wrong" probe maps directly onto red flags and safety-netting.
- Communication style is not covered by classic CTA. It is best captured from recordings or transcripts of real (consented) or role-played consults, not from interviews. See section 4 for inferring knowledge from behaviour.

### Gaps
- I did not verify the verbatim CDM probe table from Klein et al. 1989 or from Crandall, Klein & Hoffman's *Working Minds* (2006). Commonly quoted probes are cues, goals, options, basis of choice, experience, analogues, aiding, time pressure and hypotheticals. Check them against the book before using the wording.
- I found no head-to-head study that compares CDM, ACTA and think-aloud specifically for diagnostic reasoning in physicians.
- I did not retrieve dual-process (System 1/2) evidence specific to elicitation.

## 2. Experts omit ~70% of what they know. How to counter it?

### Takeaway
The roughly 70% figure is real but rests on a small set of surgical CTA studies. Unaided experts omit about 50–75% of the steps and decisions novices need, because the knowledge is automated. CTA cuts omissions to about 30%. Interviewing 3–4 experts captures most of the rest. For one doctor's twin, which can't add other doctors, the remedy is many concrete cases plus structured probes, and getting him to review drafts made from other sources.

### Cited Findings
- Clark, Pugh, Yates, Inaba, Green & Sullivan (2012) compared 3 methods for capturing surgeons' descriptions of a task. In free recall, experts unintentionally omitted almost 70% of the information novices need. — [PubMed 24667500](https://pubmed.ncbi.nlm.nih.gov/24667500/); [Springer / Perspect Med Educ](https://link.springer.com/article/10.1007/s40037-013-0100-1)
- Other estimates:
  - Experienced surgeons can omit 50–75% of their knowledge when teaching trainees.
  - Trainees may omit at least 50% of steps and decision points.
  - Feldon & Clark (2006): experts omit about 70% of the decisions they make.

  — [search summary of Clark/Sullivan lineage: UVA PDF](https://faculty.med.virginia.edu/facultyaffairs/files/2016/04/2015-6-9b-1.pdf); [PMC6581213](https://pmc.ncbi.nlm.nih.gov/articles/PMC6581213)
- In Clark et al.'s femoral-shunt study, unaided trauma surgeons omitted 68.75% of steps on average. With a CTA interview of one surgeon, omissions fell to about 30%. — [Bartholio dissertation, pp.18–19](https://www.slideshare.net/CraigBartholio/bartholio-craig-dissertation-for-upload-2nd-v)
- **How many experts.** In a central venous catheter study against a gold standard built from 6 experts:
  - expert 1 gave about 63% of the knowledge,
  - expert 2 added about 16%,
  - expert 3 added about 8%.

  Chao & Salvendy (1994) found one expert gives 27–40% and concluded that 3 experts were needed, using a 10% marginal-utility cutoff. Crispen (2010) found 3–4 experts optimal for cricothyrotomy (the dissertation is inconsistent on which). — [Bartholio dissertation](https://www.slideshare.net/CraigBartholio/bartholio-craig-dissertation-for-upload-2nd-v)
- The cause is automaticity, and CTA is the remedy that extracts automated knowledge. — [PubMed 24667500](https://pubmed.ncbi.nlm.nih.gov/24667500/)
- A three-expert design is common practice: structured interviews whose edited summaries are combined into a "gold standard". — [Flynn 2012 dissertation](https://scholarcommons.sc.edu/etd/1026)
- Hoffman's "Pentapod Principle" argues for robust ways to decide who counts as an expert before eliciting from them. — [Journal of Expertise](https://www.journalofexpertise.org/articles/volume6_issue3/JoE_6_3_Hoffman.pdf)

### Inferences
- With one doctor, mimic the "multiple experts" effect with multiple passes and multiple sources:
  - Do CDM on real cases, then ACTA probes, then vignette think-aloud.
  - Draft a case flow from guidelines or a second clinician, and have him correct it. Correcting a draft surfaces things that free recall misses.
  - Ask him for "what a junior would miss" in every case.
- Show him the twin's outputs on test cases, then do CDM-style probing on the places where he disagrees. Each disagreement exposes an omitted cue.
- Expect the first session to give roughly two-thirds of the knowledge at best (per the CVC data). Budget at least 2–3 follow-up sessions.

### Gaps
- The 70% figure comes from surgical procedures, which are psychomotor plus decision tasks. I found no equivalent omission measurement for diagnostic interviewing or history-taking.
- I did not access the full Clark 2012 paper for its sample sizes.

## 3. How did classic expert systems (MYCIN, INTERNIST) acquire knowledge, and what are the lessons?

### Takeaway
MYCIN and INTERNIST were built by knowledge engineers hand-coding rules or disease profiles from a few physicians over years. The work was slow enough that it gave rise to the "knowledge-acquisition bottleneck". The hardest part was not typing in rules but helping the expert conceptualise and structure the domain. MYCIN's TEIRESIAS tackled this by letting experts debug the knowledge base on concrete failing cases.

### Cited Findings
- Buchanan & Shortliffe trace the bottleneck of putting domain knowledge into programs back to DENDRAL. They say knowledge bases are assembled by hand over "several person-years". — [Buchanan & Shortliffe 1984, ch. 7](https://people.dbmi.columbia.edu/shortliffe/Buchanan-Shortliffe-1984/Chapter-07.pdf)
- "The most difficult aspect of knowledge acquisition is the initial one of helping the expert conceptualize and structure the domain knowledge." — [Buchanan & Shortliffe 1984, ch. 7/9](https://people.dbmi.columbia.edu/shortliffe/Buchanan-Shortliffe-1984/Chapter-09.pdf)
- TEIRESIAS (Davis) was a set of tools for building and maintaining the knowledge base. It sat between the domain expert and MYCIN as an aid to "the transfer of expertise". It worked by letting the expert trace why MYCIN reached a wrong conclusion on a case and fix the rule. — [Buchanan & Shortliffe 1984, ch. 9](https://people.dbmi.columbia.edu/shortliffe/Buchanan-Shortliffe-1984/Chapter-09.pdf)
- INTERNIST-1 (Miller, Pople & Myers, NEJM 1982;307:468–76) was designed to capture the expertise of Jack D. Myers. Its knowledge base was organised as disease profiles that list the findings in each disease, used to build and resolve differentials. — [Clancey & Shortliffe reprint ch. 8](https://impact.dbmi.columbia.edu/~ehs7001/Clancey-Shortliffe-1984/Ch8.pdf); [Wikipedia: Internist-I](https://en.wikipedia.org/wiki/Internist-I)
- By 1982 INTERNIST-1 reportedly represented about 15 person-years of work. This is a secondary source only. — [Wikipedia: Internist-I](https://en.wikipedia.org/wiki/Internist-I)

### Inferences
- **Lesson 1: case-driven correction beats abstract rule-writing.** TEIRESIAS-style "here's what the twin did on this case, where is it wrong?" sessions are a modern, cheap version, because an LLM drafts and the doctor corrects.
- **Lesson 2: give the expert a structure.** INTERNIST's disease profiles are a good template. For each condition list the findings, the questions that elicit them, how strongly each one evokes the diagnosis, and the red flags.
- **Lesson 3: one expert, many years** is no longer needed when an LLM supplies textbook knowledge. Elicitation should target only the *delta*: his personal ordering, thresholds, red flags and style.

### Gaps
- I did not verify the 15 person-years figure in a primary source.

## 4. How do modern AI/LLM teams elicit expert knowledge?

### Takeaway
Modern teams mostly do not interview experts for rules. Instead they have experts:
- write scenarios and rubrics (HealthBench: 262 physicians wrote conversation-specific rubrics),
- rate or critique model outputs (AMIE's evaluation, RLHF-style),
- provide behaviour data (dialogue transcripts) that models learn from.

Newer research shows two further routes. LLMs can **interview** experts at scale, and LLMs can **infer** tacit knowledge from examples of expert behaviour better than experts can explain it themselves.

### Cited Findings
**HealthBench**
- Built with 262 physicians who have practised in 60 countries and cover 26 specialties.
- Has 5,000 multi-turn conversations, each graded against physician-written, conversation-specific rubrics. — [OpenAI HealthBench](https://openai.com/index/healthbench/); [arXiv 2505.08775](https://arxiv.org/html/2505.08775v1)
- HealthBench Professional rubrics were written and iteratively adjudicated by at least 3 physicians across three phases. — [HealthBench Professional PDF](https://cdn.openai.com/dd128428-0184-4e25-b155-3a7686c7d744/HealthBench-Professional.pdf)
- Mercor recruits clinicians for medical AI evaluation and hosts a HealthBench Professional leaderboard of 525 tasks. I found no source naming the vendor behind HealthBench. — [Mercor healthcare experts](https://www.mercor.com/experts/healthcare/); [Mercor HealthBench Professional](https://www.mercor.com/apex/oss-benchmarks/oss-healthbench/)

**AMIE (Google), "Towards Conversational Diagnostic AI" (Tu et al., 2024)**
- Uses a self-play simulated environment. In an inner loop, AMIE refines its behaviour with in-context critic feedback on dialogues with an AI patient. In an outer loop, the refined dialogues go into the next fine-tuning rounds.
- Each round produced 11,686 dialogues from 5,230 conditions. — [arXiv 2401.05654](https://arxiv.org/html/2401.05654v1); [Google Research blog](https://research.google/blog/amie-a-research-ai-system-for-diagnostic-medical-reasoning-and-conversations/)
- The real-world seed data reportedly included nearly 100k physician–patient dialogue transcripts and clinician-written scenarios. This comes from a secondary source with a truncated snippet, so it is unverified. — [News-Medical](https://www.news-medical.net/news/20240116/AMIE-AI-system-outshines-doctors-in-simulated-medical-consultations.aspx)
- AMIE's evaluation drew its criteria from:
  - patient-centred communication best practice (PCCBP),
  - the Royal College of Physicians' PACES history-taking criteria,
  - the GMC Patient Questionnaire.

  It compared AMIE against 20 board-certified PCPs (10 India, 10 Canada) with validated simulated patient actors. — [Nature 2025 AMIE supplement](https://media.springernature.com/original/springer-static/esm/art%3A10.1038%2Fs41586-025-08866-7/MediaObjects/41586_2025_8866_MOESM1_ESM.pdf)

**LLMs inferring tacit knowledge from behaviour**
- Cho, Funk, Gupta & Yang (arXiv 2608.07488, v2 Oct 2026) report that knowledge LLMs externalise from **expert behaviour**:
  - improves decision quality,
  - narrows the expert–novice gap,
  - beats knowledge that human experts articulate themselves,
  - holds across different LLMs and retrieval methods.

  The authors frame it as solving the "articulation bottleneck" (Polanyi: "we can know more than we can tell"). — [arXiv 2608.07488](https://arxiv.org/abs/2608.07488)

**LLM-led interviewing**
- SparkMe is a multi-agent LLM interviewer for semi-structured interviews. It plans questions by simulating conversation rollouts and picking those with the highest expected utility. — [arXiv 2602.21136](https://arxiv.org/pdf/2602.21136)
- An expertise-aware AI interviewer profiles the participant's expertise in real time and adapts its questions. — [arXiv 2601.11534](https://arxiv.org/abs/2601.11534)
- LLMREI, an LLM requirements-elicitation interviewer, makes about as many common interviewer mistakes as humans do and elicits up to 73.7% of requirements. — [arXiv 2507.02564](https://arxiv.org/html/2507.02564v1)
- A TU Delft thesis gives a PRISMA review of LLMs used to elicit tacit knowledge. — [TU Delft repository](https://repository.tudelft.nl/file/File_7ad0148f-a760-49f9-b641-2c5351d2cc9e)

### Inferences
- The best design for a doctor twin is hybrid:
  1. A short human or LLM CTA interview for structure and red flags.
  2. Real or role-played consult transcripts (behaviour) from which an LLM infers his questioning order and style, per Cho et al.
  3. Doctor-written rubrics per case type (HealthBench-style) that become the twin's eval set.
  4. Ongoing correction of the twin's outputs (AMIE critic and TEIRESIAS-style).
- An LLM interviewer could run the ACTA knowledge-audit and CDM probes asynchronously in short sessions, which fits a busy doctor's schedule. Its yield (roughly 74% in the requirements domain) is not yet proven for clinical tacit knowledge.
- AMIE's evaluation axes (PCCBP, PACES, GMCPQ) give a ready-made rubric for the "communication style" part of a twin.

### Gaps
- I found no source on Scale AI or Surge AI clinician-data protocols (session length, pay, number of cases).
- I did not survey the "expert persona" prompting papers or "constitutions written with experts". Nothing verifiable came up within the tool budget.
- AMIE's exact use of clinician feedback in training was not confirmed.

## 5. Concrete interview protocol: sessions, length, recording, number of cases, probe questions

### Takeaway
The sources support this pattern:
- audio-recorded and transcribed sessions,
- about 4–5 decision points per incident (CDM),
- a task broken into 3–6 steps (ACTA),
- probes defined in advance and pruned after a few interviews,
- several rounds or experts, since one interview captures about 63% at best.

No source gave a validated session length or minimum case count for physicians. The plan below is an inference assembled from the cited elements.

### Cited Findings
- **Recording:** record audio, transcribe, then tabulate probes against answers. — [AHRQ CDM](https://digital.ahrq.gov/health-it-tools-and-resources/evaluation-resources/workflow-assessment-health-it-toolkit/all-workflow-tools/critical-decision-method)
- **Phases:** split each incident into about 4–5 phases or decision points with the SME. — [AHRQ CDM](https://digital.ahrq.gov/health-it-tools-and-resources/evaluation-resources/workflow-assessment-health-it-toolkit/all-workflow-tools/critical-decision-method)
- **Task diagram:** 3–6 steps, then circle the cognitively hard ones. — [Commoncog/ACTA](https://commoncog.com/an-easier-method-for-extracting-tacit-knowledge/)
- **Probes:** drop the low-yield ones after a few interviews. — [Commoncog/ACTA](https://commoncog.com/an-easier-method-for-extracting-tacit-knowledge/)
- **Marginal value of extra sources:** about 63%, then +16%, then +8% — [Bartholio](https://www.slideshare.net/CraigBartholio/bartholio-craig-dissertation-for-upload-2nd-v)
- **Vignette sets:** 12 vignettes (6 simple, 6 complex) were enough to build a scoring rubric. — [PMC4597940](https://pmc.ncbi.nlm.nih.gov/articles/PMC4597940)
- **Data:** collect both concurrent and retrospective data where possible. — [PMC6099082](https://pmc.ncbi.nlm.nih.gov/articles/PMC6099082)
- **Example probe wording**
  - ACTA knowledge audit (paraphrased): "Tell me about a time you walked into a situation and knew exactly how things got there and where they were headed." "What are the major elements you have to know and keep track of?" "Tell me about a time something stood out that others missed." "Is there a way of working smarter here?" "Tell me about a time you noticed something should have happened but didn't." For each answer, ask "what cues?" and "what would a less-experienced person do wrong here?" — [Commoncog/ACTA](https://commoncog.com/an-easier-method-for-extracting-tacit-knowledge/)
  - ACTA simulation: "As you experience this simulation, imagine you are the [role]..." Then probe situation assessment, actions, critical cues and potential errors at each event. — [Commoncog/ACTA](https://commoncog.com/an-easier-method-for-extracting-tacit-knowledge/)

### Inferences: a proposed protocol for one doctor (not validated, assembled from the above)

**Session 0 (30 min): scope**
- Run an ACTA task diagram for his top 3–5 presenting complaints or question types.
- Get him to circle the hard judgment steps.

**Sessions 1–2 (45–60 min each, recorded): CDM on real cases**
- Ask him for 2–3 memorable cases per complaint: a miss, a catch and a tricky one.
- Sweep 1: the full story.
- Sweep 2: the timeline and 4–5 decision points.
- Sweep 3: deepen each decision point with these probes:
  - "What were you noticing at that point?"
  - "What were you trying to rule in or out?"
  - "What else did you consider, and why not that?"
  - "What did you ask next, and why that question before others?"
  - "Did this remind you of a previous patient?"
  - "How sure were you, and what would have raised or lowered that?"
- Sweep 4: what-if questions.
  - "If she had been 70 rather than 30?"
  - "If the pain had been exertional?"
  - "What would make you send her to A&E right now?"
  - "What would a final-year resident miss here?"

**Sessions 3–4 (45 min each): vignette think-aloud**
- Use 10–12 vignettes (half simple, half complex), revealed one finding at a time.
- Ask him to think aloud concurrently, then do a short retrospective "why" pass.
- Capture question order, stopping rules ("when do you stop asking and decide?") and red flags.

**Session 5 (45 min): laddering and illness scripts**
- For each key condition, fill an illness-script / INTERNIST-style card:
  - enabling conditions,
  - key findings and the questions that elicit them,
  - discriminating features against look-alikes,
  - red flags,
  - what he tells the patient.
- Ladder with "Why does that matter?" and "What kinds of ... are there?"

**Communication style: role-play plus transcripts**
- Have 2–3 role-played consults with a simulated patient (or consented real transcripts) analysed by an LLM. This draws on Cho et al.'s finding that behaviour-derived knowledge beats self-explanation.
- Score with AMIE-style axes (PCCBP / PACES).

**Ongoing: correction loop**
- Run the twin on new vignettes.
- He marks the errors (TEIRESIAS-style).
- Do CDM probes on each disagreement.
- Fold his corrections into case-specific rubrics (HealthBench-style) used as the twin's eval set.

**Counter-omission tactics**
- Ask "what would a novice miss" every time.
- Bring in a second clinician or guidelines draft for him to correct, if possible.
- Revisit the same complaint across sessions.

### Gaps
- I found no validated figures for the ideal number of sessions, session length or number of cases when building an expert model of one physician.
- The *Working Minds* recommendations on session logistics were not retrieved.
- Evidence on LLM interviewers specific to clinical knowledge is absent.
