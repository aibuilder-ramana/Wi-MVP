# Open-source projects and academic publications for building an AI doctor twin (Dr Shashi, India, WhatsApp)

Research date: 2026-12-10. Star counts are third-party snapshots; check the live repo before relying on them. Items marked "not verified this session" come from background knowledge and have no fetched source. They are listed only under Gaps.

## Q1. Open-source repos and frameworks to reuse or learn from

### Takeaway
No open-source project builds a doctor twin end to end. The workable stack combines three parts. The first is a persona/memory layer: Second Me (Apache-2.0) or Letta (Apache-2.0), with WeClone as a reference only, because it is AGPL. The second is grounding in the doctor's own content (RAG), the Delphi pattern. The third is a medical safety and eval layer: HealthBench rubrics, MedHELM and NeMo Guardrails. Open medical LLMs such as MedGemma, Meditron and OpenBioLLM are optional. Each carries licence conditions and is not needed if the product already uses a frontier API model.

### Cited Findings

**Personal / expert clone frameworks**
- **Second Me (Mindverse)**: github.com/mindverse/Second-Me. It is an "open-source prototype where you craft your own AI self". It is licensed Apache-2.0, which allows commercial use and use in closed-source products. Its own team reported more than 6k stars in the first week and more than 10k in three weeks. One undated listing shows 13.7k stars. — [GitHub](https://github.com/mindverse/Second-Me); [DEV post 6k stars](https://dev.to/secondme/how-second-me-hit-6k-stars-on-github-in-just-1-week-and-why-you-should-join-46d7); [SourcePulse](https://www.sourcepulse.org/projects/1934652)
- The accompanying paper is "AI-native Memory 2.0: Second Me" (arXiv 2503.08102, Mar 2025, Mindverse.ai). The project later added MCP support, so the AI identity can be called from other apps. — [arXiv](https://arxiv.org/html/2503.08102v2); [DEV MCP post](https://dev.to/secondme/second-me-now-supports-mcp-protocol-your-ai-identity-can-now-be-called-anywhere-5348)
- **WeClone** (xming521/WeClone) fine-tunes open LLMs such as Qwen on a person's chat logs so the model copies their style. It takes Telegram and WeChat exports and deploys to Telegram, Discord, Slack and WeChat. A separate module, WeClone-audio, clones the voice. — [HelloGitHub](https://hellogithub.com/en/repository/xming521/WeClone); [Menon Lab write-up](https://themenonlab.blog/blog/weclone-ai-digital-twin-from-chat-history); [DEV](https://dev.to/githubopensource/weclone-your-chat-history-just-became-your-digital-twin-hcn)
- WeClone's licence is listed as AGPL-3.0 by HelloGitHub, Menon Lab and SourceForge. SourcePulse says no licence is stated. Under AGPL, a closed commercial product built on it would have to release its source. — [DEV.co](https://dev.co/ai/frameworks/weclone); [SourcePulse](https://www.sourcepulse.org/projects/2178054)
- **Letta (formerly MemGPT)**: github.com/letta-ai/letta. It is a platform for "stateful agents with memory that can learn and improve over time". The licence is Apache-2.0. Stars were about 25.5k in a late-Nov-2026 snapshot, up from 23k in mid-2026. The company came out of UC Berkeley. — [GitHub](https://github.com/letta-ai/letta); [OSSInsight](https://ossinsight.io/analyze/letta-ai/letta); [TechCrunch](https://techcrunch.com/2024/09/23/letta-one-of-uc-berkeleys-most-anticipated-ai-startups-has-just-come-out-of-stealth)
- **Delphi.ai** is commercial, and no open-source clone of it was found. Its "digital mind" pattern is to index the creator's writing, video and podcasts, then answer with citations back to that content. — [Fast Company](https://www.fastcompany.com/91356476/delphi-ai-digital-mind); [Sequoia podcast](https://sequoiacap.com/podcast/training-data-dara-ladjevardian)
- A Delphi-alternatives review separates two designs: a clone that "impersonates your persona" and one that "represents your knowledge" by grounding answers in published work. It recommends the second. — [Dewey Labs](https://dewey-labs.beehiiv.com/p/delphi-alternatives)

**Medical LLMs (open weights)**
- **MedGemma** (Google, 2025) comes as a 4B multimodal model and a 27B text model, with a 27B multimodal model added later. Its uses include EHR interpretation. The licence is the Health AI Developer Foundations terms of use, not Apache. Google calls it a developer model that "requires validation on the developer's intended use case". The technical report is arXiv 2507.05201, revised Apr 2026 (v4). — [Model card](https://developers.google.com/health-ai-developer-foundations/medgemma/model-card-v1); [Tech report](https://arxiv.org/abs/2507.05201); [Google blog](https://research.google/blog/medgemma-our-most-capable-open-models-for-health-ai-development/)
- **Meditron-70B** (EPFL, Nov 2023) is continue-pretrained from Llama-2-70B. Its code is Apache-2.0, but the weights are probably also bound by the Llama-2 terms. — [GitHub epfl-nlp/meditron](https://github.com/epfl-nlp/meditron); [arXiv 2311.16079](https://arxiv.org/pdf/2311.16079)
- **OpenBioLLM-70B** (Saama, 2024) is fine-tuned from Llama-3-70B-Instruct under the Meta Llama licence. — [HF blog](https://huggingface.co/blog/aaditya/openbiollm)
- **MedAlpaca** is built on LLaMA-2 7B/13B and instruction-tuned on about 150k QA pairs. No licence was found. **ChatDoctor** is a 7B LLaMA model that a comparison table lists as non-commercial. **HuatuoGPT-o1** comes in 7B, 8B, 70B and 72B sizes; its licence was not confirmed. — [arXiv 2502.04356 comparison](https://arxiv.org/pdf/2502.04356)

**Clinical agent simulators / benchmarks**
- **AgentClinic** (arXiv 2405.07960) is a multimodal benchmark that tests LLMs in simulated clinical settings with patient agents. When MedQA questions are posed as sequential decisions, diagnostic accuracy can fall below one tenth of the static-QA score. — [arXiv](https://arxiv.org/abs/2405.07960v4)
- **MedAgents** (ACL Findings 2024, Gerstein lab) is a multi-disciplinary role-play collaboration framework. Its stages include expert gathering, analysis, report summarisation and decision. It was evaluated on 9 datasets, including MedQA, MedMCQA and PubMedQA. — [ACL Anthology](https://aclanthology.org/2024.findings-acl.33.pdf)
- **MDAgents** (NeurIPS 2024, MIT) first checks how complex a case is, then recruits a solo agent or a team to match. It was best on 7 of 10 benchmarks, with up to a 4.2% gain (p<0.05). Code: github.com/mitmedialab/MDAgents. — [arXiv 2404.15155](https://arxiv.org/html/2404.15155v3); [NeurIPS](https://proceedings.neurips.cc/paper_files/paper/2024/file/90d1fc07f46e31387978b88e7e057a31-Paper-Conference.pdf)

**Safety / evaluation tooling**
- **HealthBench** (OpenAI, May 2025) has 5,000 multi-turn conversations and 48,562 rubric criteria written by 262 physicians from 60 countries and 26 specialties. Each criterion scores from -10 to +10. A GPT-4.1 grader checks each criterion separately. Variants are HealthBench Consensus (34 dimensions) and HealthBench Hard (top score 32% at release). Data and code are in openai/simple-evals. — [arXiv 2505.08775](https://arxiv.org/abs/2505.08775); [OpenAI](https://www.openai.com/index/healthbench/)
- OpenAI has since released **HealthBench Professional**, built from clinician-facing tasks. Details were not checked. — [OpenAI PDF](https://cdn.openai.com/dd128428-0184-4e25-b155-3a7686c7d744/HealthBench-Professional.pdf)
- **MedHELM** (Stanford, arXiv 2505.23802, 2025) has a taxonomy of 22 subcategories and 121 tasks. v2 has 35 benchmarks: 17 existing, 5 reformulated and 13 new. 14 datasets are withheld. Open-ended tasks are scored by an LLM jury whose agreement with clinicians (ICC 0.47) is higher than clinician-to-clinician agreement (ICC 0.43). Top models were DeepSeek R1 (66% win-rate) and o3-mini (64%). The code and leaderboard are open (CRFM HELM). — [arXiv](https://arxiv.org/abs/2505.23802); [Stanford HAI](https://hai.stanford.edu/news/holistic-evaluation-of-large-language-models-for-medical-applications)
- **NeMo Guardrails** (NVIDIA) is Apache-2.0 and model-agnostic. It is at github.com/NVIDIA-NeMo/Guardrails, latest release about 0.24.1, and has a built-in Llama Guard integration. — [GitHub](https://github.com/NVIDIA-NeMo/Guardrails); [NVIDIA docs](https://docs.nvidia.com/nemo/guardrails/latest/introduction.html); [Llama Guard integration](https://docs.nvidia.com/nemo/guardrails/guardrails-python-sdk/nemoguardrails/library/llama_guard)

### Inferences
- Second Me and Letta are the only clone or memory frameworks found with permissive licences. WeClone's AGPL makes it a design reference, not a dependency.
- The Delphi pattern (cited RAG over the doctor's own talks, notes and FAQs) suits a doctor more than style fine-tuning. Clinical claims must trace back to something the doctor actually said or approved.
- HealthBench-style rubric scoring can be adapted cheaply. Dr Shashi could write criteria (+/- points) for each of her common questions, and a grader would check the twin against them. This is an offline eval asset; per team policy it is written but not run live.
- An open medical LLM is optional. The guardrail and eval layers matter more than the base model.

### Gaps
- Live star counts and last-commit dates were not fetched for most repos. Numbers above are third-party snapshots.
- These were not verified this session, and no sources were fetched: PersonaHub (Tencent, "1 billion personas") and its licence, the Llama Guard 3/4 licence, Me-LLaMA, the HuatuoGPT licence/repo, Ollama persona kits, and LlamaIndex/LangChain "chat with expert" templates. The official GitHub repos for AgentClinic and Agent Hospital were not confirmed either.
- No open-source "Delphi alternative" repo with real traction was found.

## Q2. Academic publications 2023–2026

### Takeaway
LLM twins of individuals are measurable. Park et al. report that their twins answer survey questions 85% as accurately as the people themselves on a two-week retest, and Twin-2K-500 reports 87.7% of test-retest. Both rely on rich interview or survey data. In medicine, the most relevant result for Wi is Google's guardrailed AMIE (g-AMIE). The AI does intake and drafts plans, withholds individual advice, and a physician reviews asynchronously. It beat NPs/PAs and early-career PCPs working under the same guardrails. No paper was found that clones one specific physician's style and knowledge. The closest are GRACE's "provider digital twin" and PsyDT (counsellors).

### Cited Findings

**Digital twins of people**
- **Generative Agent Simulations of 1,000 People** (Park et al., Stanford, arXiv 2411.10109, Nov 2024) built agents from 2-hour qualitative interviews with 1,052 people. The agents matched participants' General Social Survey answers 85% as accurately as participants matched their own answers two weeks later. This is a normalised score. — [arXiv](https://arxiv.org/abs/2411.10109); [Stanford HAI](https://hai.stanford.edu/news/ai-agents-simulate-1052-individuals-personalities-with-impressive-accuracy)
- **Twin-2K-500** (arXiv 2505.17479, 2025) covers 2,058 representative US people, each answering more than 500 questions. Twin accuracy across 17 tasks was 71.72% raw, or 87.67% of test-retest accuracy. — [arXiv](https://arxiv.org/pdf/2505.17479)
- **PersonaTwin** (arXiv 2508.10906, GEM² 2025) conditions prompts on demographic, behavioural and psychological data in tiers. — [arXiv](https://arxiv.org/html/2508.10906)
- **RHealthTwin** (arXiv 2506.08486, 2025) is a "responsible multimodal digital twin" framework for well-being. It cites **PsyDT**, which models an individual counsellor's language style and therapy approach, fine-tunes on synthetic chats, and imitates that counsellor in new sessions. — [arXiv](https://arxiv.org/pdf/2506.08486)
- **GRACE / Provider Digital Twin (ProDT)** (Comput. Struct. Biotechnol. J., Dec 2025) is a model-agnostic RAG framework that "emulates key aspects of clinicians' communicative and cognitive behavior". It was tested on HPV-vaccination counselling using HealthBench and a clinician user study. It is the closest published analogue to a doctor twin. — [PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC12809031/); [UTMB](https://researchexperts.utmb.edu/en/publications/developing-provider-digital-twins-for-personalized-provider-patie/)

**Persona / role-play surveys**
- **From Persona to Personalization: A Survey on Role-Playing Language Agents** (Chen et al., TMLR 2024, arXiv 2404.18231) sorts personas into demographic, character and individualised types. It covers risks such as toxicity, bias and misuse, and reviews commercial products. — [arXiv](https://arxiv.org/abs/2404.18231)
- **Two Tales of Persona in LLMs** (arXiv 2406.01171, 2024) splits the field into role-playing (a persona given to the LLM) and personalisation (adapting to the user). — [arXiv](https://arxiv.org/pdf/2406.01171)

**Doctor-agent papers**
- **AMIE: Towards Conversational Diagnostic AI** (Nature, vol. 642, 2025; preprint arXiv 2401.05654, Jan 2024) was tested in a randomised text-OSCE against 20 PCPs. The cases came from Canada, the UK and India: 159 in the Nature version, 149 in the preprint. AMIE was better on 28 of 32 axes rated by specialists and 24 of 26 axes rated by patient actors. — [Google Research](https://research.google/pubs/towards-conversational-diagnostic-ai/); [PMC](https://pmc.ncbi.nlm.nih.gov/articles/12158756/)
- **Towards physician-centered oversight of conversational diagnostic AI (g-AMIE)** (arXiv 2507.15743, Jul 2025): g-AMIE takes the history but withholds individual advice, which goes to an overseeing PCP who stays accountable. In a randomised blinded virtual OSCE with 60 scenarios, it beat NPs/PAs and early-career PCPs under the same guardrails. It was better at intake, case summaries and proposed diagnoses and plans. Oversight was asynchronous and took the PCP less time than standalone consultations. It is a multi-agent system on Gemini 2.0 Flash. These are simulation results, not real care. — [arXiv](https://arxiv.org/abs/2507.15743); [Google blog](https://research.google/blog/enabling-physician-centered-oversight-for-amie/)
- **Agent Hospital / MedAgent-Zero** (arXiv 2405.02957, 2024) is a simulated hospital in which doctor agents improve without labels. After about 10k simulated patients they reached 93.06% on a MedQA subset of respiratory diseases. An earlier version reported 88%, 95.6% and 77.6% on examination, diagnosis and treatment. — [arXiv](https://arxiv.org/html/2405.02957)
- MedAgents, MDAgents and AgentClinic are covered under Q1.

### Inferences
- g-AMIE's split matches a WhatsApp doctor twin. The twin handles intake, education and Dr Shashi's general advice. Individual diagnosis or treatment is drafted and queued for her asynchronous approval, so accountability stays with her. This is the best-evidenced safety design found.
- Park et al. suggest that a structured long interview with Dr Shashi is the most data-efficient way to capture her. Their agents were built from 2-hour interviews, which fits an onboarding flow.
- AgentClinic's finding that accuracy collapses in multi-turn settings is a warning: static QA scores (MedQA) say little about how a WhatsApp conversation will go.

### Gaps
- No peer-reviewed paper was found that clones one named physician's style and knowledge and evaluates it against that physician. This looks like an open research gap.
- These were not verified this session: RoleLLM/RoleBench, Character-LLM, "LLM-based digital twins" surveys, "doctor-in-the-loop" papers, and any AMIE 2025–26 follow-ups beyond g-AMIE, such as longitudinal or multimodal AMIE.
- The Agent Hospital 93% figure is on a narrow MedQA subset, and versions of the paper report different numbers.

## Q3. Open doctor–patient conversation datasets (style / eval)

### Takeaway
MedDialog-EN (about 257k consultations from iCliniq and HealthCareMagic) is the large English source, but it has no open licence. India-specific data is mostly synthetic: IndicMedDialog covers 9 Indic languages and MedAidDialog covers Hindi, Telugu, Tamil, Bengali and Marathi. A 2026 paper says real Indian clinical conversation data is missing. The best style data for the twin will be Dr Shashi's own consented conversations.

### Cited Findings
- **MedDialog** (UCSD, arXiv 2004.03329, 2020). The English part has 257,454 consultations crawled from icliniq.com and healthcaremagic.com; the Chinese part comes from haodf.com. HF copies list the licence as "unknown" and say copyright belongs to the source sites. Repo: github.com/UCSD-AI4H/Medical-Dialogue-System. — [arXiv](https://arxiv.org/pdf/2004.03329v2); [HF bigbio card](https://huggingface.co/datasets/bigbio/meddialog/blob/main/README.md)
- **IndicMedDialog** (BioNLP 2026) is a parallel multi-turn set in English plus 9 Indic languages, including Hindi. It extends MDDial with synthetic consultations generated by an LLM, translated with TranslateGemma and checked by native speakers. The data, checkpoints and code are on GitHub. The paper is licensed CC BY-NC-ND 4.0, which rules out commercial use. — [ACL Anthology](https://aclanthology.org/2026.bionlp-1.84/); [arXiv 2605.13292](https://arxiv.org/html/2605.13292v1)
- **MedAidDialog** (arXiv 2603.24132, 2026) is multilingual multi-turn data simulating physician–patient consultations in English, Hindi, Telugu, Tamil, Bengali, Marathi and Arabic. — [arXiv](https://arxiv.org/pdf/2603.24132)
- **DASHA** (arXiv 2603.06373, 2026) does speech ASR for code-switched Indic doctor–patient conversations. Whether its data is available was not confirmed. — [arXiv](https://arxiv.org/pdf/2603.06373)
- A 2026 paper on ambient scribes in India argues that existing datasets do not represent Indian clinical settings. Hindi data may still be culturally unrepresentative. — [arXiv 2609.17355](https://arxiv.org/pdf/2609.17355)
- An NLPAI4Health 2025 paper also covers Indic health dialogue. Its contents were not reviewed. — [ACL Anthology](https://aclanthology.org/2025.nlpai4health-main.8.pdf)

### Inferences
- For a commercial product, MedDialog and IndicMedDialog are usable only for internal eval or reference, given the unknown and NC-ND licences. They are not for training a shipped model.
- Synthetic Indic sets can seed Hinglish eval cases. Dr Shashi's own approved answers should be the gold standard.

### Gaps
- Licences for MedAidDialog and DASHA, and for any AI4Bharat health-dialogue sets, were not confirmed.
- No openly licensed set of real Indian doctor–patient WhatsApp conversations was found.
