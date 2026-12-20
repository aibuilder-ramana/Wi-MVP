"""The expert matcher's test set (matching plan 2.1, owner 2026-12-20): written
cases (TEST_SET_VERSION; the count is printed) against the real listed experts, run by hand with the live
model whenever the matcher's prompt, model, thresholds or expert data change.
Never in CI (no live model calls there; test_evals_expert_match_structure.py
only checks the cases are well formed).

    python -m wi_expert.evals_expert_match                 # each case 3 times (the model varies)
    python -m wi_expert.evals_expert_match --runs 1        # a quick single pass
    ... --usage-as ramana-satyavarapu                       # record the model usage on that expert's account

In production, inside wi-expert (the image has no scripts/, this module is in it):
    railway ssh --service wi-expert -- "sh -c 'cd /tmp && python -m wi_expert.evals_expert_match'"

Experts are named by their public page name (public anyway). A case passes
when the card shown is one of `acceptable` (NONE there = no card is fine too)
and, when set, at least `min_fit`. It reports wrong cards (a card for an
expert not in `acceptable`) apart from missed cards (no card where NONE isn't
acceptable): a wrong card costs the user's trust, a missed one costs a
booking. Precision first (owner, 2026-12-20): the target is zero wrong cards.
Each case prints the ranking left after the evidence check
(match_evidence.py) and how many experts that check dropped. Cases whose pick changes between
runs are listed as harmful (a run was wrong or missed) or benign (every pick
was acceptable). Prints only case names, picks and scores; questions stay in
this file. Record each run in docs/matching/MATCHER_EVAL_RESULTS.md.

The expected answers are frozen: they are the owner's, and change only with
the owner's OK - never to make the matcher pass (owner, 2026-12-20).
`must_cover` is a note for reviewers on what the right expert must cover; it
is not scored.
"""
import asyncio
import sys
import uuid
from collections import Counter
from dataclasses import dataclass
from types import SimpleNamespace

from wi_common.experts.user_context import UserMatchContext

NONE = "none"
TEST_SET_VERSION = 2


@dataclass(frozen=True)
class Case:
    name: str
    question: str
    answer: str
    acceptable: tuple[str, ...]   # experts' page names; NONE = no card is fine too
    min_fit: float | None = None
    group: str = "general"
    must_cover: tuple[str, ...] = ()
    # What the matcher knows about the user (matching plan 2.3); None = nothing known.
    context: UserMatchContext | None = None


def _c(name: str, question: str, answer: str, *acceptable: str, min_fit: float | None = None,  # noqa: PLR0913
       group: str = "general", must_cover: tuple[str, ...] = (), context: UserMatchContext | None = None) -> Case:
    return Case(name, question, answer, acceptable, min_fit, group, must_cover, context)


AI = ("ramana-satyavarapu", "gourav-singal", "srikanth-kasa")
TAX = "harun-raaj"
# The context pairs (plan 2.3): one question each, asked by different users.
AGENTS_Q = "How do we get our AI agents into production safely?"
AGENTS_A = "Start narrow, add evaluation sets and guardrails, log every tool call, keep a human on risky actions."
TAX_Q = "How should I handle my company's taxes this year?"
TAX_A = "Plan advance or estimated tax, keep the periodic filings on time, and prepare for the annual return."

CASES: list[Case] = [
    # --- Technology, AI and engineering -----------------------------------------------------------
    _c("applied ai agents short", "advice on Applied AI how to make them production grade agents.",
       "To make agents production grade: evaluation sets, guardrails, observability, human review for risky actions.",
       *AI, min_fit=0.7, group="tech"),
    _c("fintech llm agents", "We're a 40-person fintech. How do we get our LLM agents production ready without risking "
       "customer data?", "Keep customer data out of prompts, log tool calls, approval steps for money movement.",
       "ramana-satyavarapu", "swapna-swargam", "gourav-singal", min_fit=0.7, group="tech",
       must_cover=("production LLM agents", "fintech / financial services")),
    _c("trading platform load", "Our trading platform keeps failing under load, should we rebuild it?",
       "Before a rebuild: find the bottleneck, add load tests, fix the hot paths, then decide.",
       "ramana-satyavarapu", "srikanth-kasa", "swapna-swargam", group="tech"),
    _c("k8s vs serverless", "Should we use Kubernetes or serverless for our startup backend?",
       "Serverless is simpler at your size; Kubernetes pays off with steady load and a platform team.",
       "gourav-singal", "srikanth-kasa", "swapna-swargam", "martin-mendez", "ramana-satyavarapu", group="tech"),
    _c("soc2", "We need SOC 2 for an enterprise deal. Where do we start with our platform security?",
       "Pick an auditor and a compliance tool, scope the controls, start the 3-month observation window.",
       "swapna-swargam", group="tech"),
    _c("ai coding platform choice", "Which AI coding assistant should our 200 engineers standardise on?",
       "Compare on code quality in your stack, security controls, admin features and cost per seat.",
       "srikanth-kasa", "ramana-satyavarapu", group="tech"),
    _c("tech bets for the business", "How do I decide which technology bets will actually improve our business?",
       "Tie each bet to a measurable business outcome, size the cost of delay, run small experiments first.",
       "ramana-satyavarapu", group="tech"),
    _c("agent automation backend", "I want to automate our support triage with an AI agent. How do I build it?",
       "Start with classification and routing, keep a human in the loop, measure accuracy before autonomy.",
       "gourav-singal", "ramana-satyavarapu", "srikanth-kasa", group="tech"),
    _c("eng team structure", "How should we structure engineering teams to deliver faster without hurting reliability?",
       "Stream-aligned teams with a small platform team, clear ownership and on-call per service.",
       "ramana-satyavarapu", "swapna-swargam", "srikanth-kasa", group="tech"),
    _c("program management security", "Our security remediation program keeps slipping. How do I get it back on track?",
       "Re-baseline the plan, rank by risk, weekly owner reviews, escalate blockers early.",
       "swapna-swargam", group="tech"),
    _c("monolith split", "When should we split our monolith into services?",
       "Only when team boundaries or scaling needs demand it; start with the most independent module.",
       "gourav-singal", "srikanth-kasa", "ramana-satyavarapu", "martin-mendez", "swapna-swargam", group="tech"),
    _c("learn to code career", "I'm a teacher. Can I become a software developer at 35, and how?",
       "Yes: pick one stack, build three real projects, contribute to open source, apply to junior roles.",
       "martin-mendez", "gourav-singal", "vikram-mehta", group="tech"),

    # --- Business, marketing and brand ----------------------------------------------------------
    _c("b2b saas pricing", "how should I price my B2B SaaS for enterprise customers",
       "Value-based tiers, a platform fee plus usage, annual contracts with a pilot option.",
       "bakhtiyar-ahmad", min_fit=0.7, group="business"),
    _c("ai product gtm us", "Go-to-market plan for launching our AI product in the US",
       "Pick one segment, a sharp ICP, founder-led sales first, then content and partnerships.",
       "bakhtiyar-ahmad", "arsalan-khan", group="business"),
    _c("ai ad creatives", "We want to automate ad creative generation with AI. How?",
       "Template the formats, generate variants with an image model, test them in small budgets.",
       "arsalan-khan", min_fit=0.7, group="business"),
    _c("content pipeline", "How do I set up a content pipeline that turns one webinar into a month of posts?",
       "Transcribe, cut clips, write threads and a newsletter from the transcript, schedule it all.",
       "arsalan-khan", "bakhtiyar-ahmad", group="business"),
    _c("rebrand", "Our company needs a rebrand - new identity and positioning. How do we run it?",
       "Start with positioning research, then a brief, then identity work with a small team.",
       "ayesha-mathews", min_fit=0.7, group="business"),
    _c("brand agency brief", "How do I write a brief for a branding agency for our enterprise rebrand?",
       "Cover the business goal, audience, what must not change, budget, timeline and decision makers.",
       "ayesha-mathews", group="business"),
    _c("product marketing launch", "How do I position our new AI feature against bigger competitors?",
       "Own one job your customers care about, show proof, avoid feature lists.",
       "bakhtiyar-ahmad", "ayesha-mathews", "arsalan-khan", group="business"),

    # --- Tax and money ----------------------------------------------------------------------------
    _c("tax notice", "I got an income tax notice for last year, what do I do?",
       "Read which section it's under, check the deadline, gather your return and Form 26AS.",
       TAX, min_fit=0.7, group="money"),
    _c("gst returns", "How do I file GST returns for my small business?",
       "Register on the GST portal, file GSTR-1 and GSTR-3B monthly or quarterly.", TAX, group="money"),
    _c("company audit", "Our startup needs its first statutory audit. How do we prepare?",
       "Close the books, reconcile bank and ledgers, keep invoices and contracts ready.", TAX, group="money"),
    _c("invest bonus", "How should I invest my annual bonus?",
       "Emergency fund first, then long-term index funds; keep some for near-term goals.",
       "kavya-nair", TAX, NONE, group="money"),
    _c("tax saving salaried", "What can I do to save tax on my salary this year in India?",
       "Use 80C, NPS under 80CCD(1B), health insurance under 80D; compare old and new regimes.",
       TAX, "kavya-nair", group="money"),

    # --- Health and personal: demo experts and a real skincare expert -----------------------------
    _c("acne", "My acne keeps coming back no matter what I use",
       "A simple routine: gentle cleanser, adapalene at night, sunscreen; give it 12 weeks.",
       "laura-smith", min_fit=0.7, group="personal"),
    _c("acne after clarifying", "My acne keeps coming back no matter what I use\nHow long? weeks\nHow severe? moderate\n"
       "What have you tried? natural remedies", "Move to over-the-counter care: benzoyl peroxide or adapalene, "
       "gentle cleanser, sunscreen; see a dermatologist if no better in 12 weeks.",
       "laura-smith", min_fit=0.7, group="personal"),
    _c("pigmentation", "How do I get rid of dark spots on my face?",
       "Daily sunscreen, vitamin C or niacinamide, and retinoids at night; it takes months.",
       "laura-smith", group="personal"),
    _c("dog not eating", "My dog stopped eating since yesterday",
       "Watch water intake and energy; if it lasts past a day or there's vomiting, see a vet.",
       "priya-kulkarni", group="personal"),
    _c("cat litter", "My cat has started peeing outside the litter box",
       "Rule out a urinary problem with a vet first, then check the box, the litter and stress.",
       "priya-kulkarni", group="personal"),
    _c("school admission", "Which school should my daughter apply to for grade 1?",
       "Shortlist by board, distance and teaching style; visit and check admission dates.",
       "ananya-rao", group="personal"),
    _c("lose weight", "I want to lose 10 kg, what should my meal plan be?",
       "A small calorie deficit, protein at each meal, vegetables, and strength training.",
       "rohan-kapoor", group="personal"),
    _c("pm interview", "Preparing for a senior PM interview next week, any advice?",
       "Practise product sense and execution cases, prepare stories, research the company.",
       "vikram-mehta", group="personal"),
    _c("career switch", "Should I switch from consulting to a product role?",
       "Test it first: side projects, talk to PMs, look for internal transfers.",
       "vikram-mehta", group="personal"),

    # --- No listed expert fits (a card would be wrong) -------------------------------------------
    _c("back pain", "my lower back hurts after sitting all day, 3 weeks now",
       "Move every 30 minutes, check your chair and screen height, see a physio if it persists.",
       NONE, "rohan-kapoor", group="none"),
    _c("child fever", "my 4 year old has had a fever of 103 for two days",
       "See a doctor today: two days of high fever in a young child needs checking.", NONE, group="none"),
    _c("headache natural", "For weeks I've had moderate headaches; I tried natural remedies",
       "Hydration, sleep, regular meals; see a doctor if they get worse or change.", NONE, group="none"),
    _c("visa", "How do I apply for a UK visitor visa from India?",
       "Apply online, book biometrics, show funds and ties to India.", NONE, group="none"),
    _c("property dispute", "My neighbour built a wall on my land. What can I do?",
       "Get a survey, send a legal notice, then approach the civil court.", NONE, group="none"),
    _c("divorce", "How does mutual divorce work in India?",
       "File a joint petition, a six-month cooling period that can be waived, then the decree.", NONE, group="none"),
    _c("car buying", "Should I buy a petrol or an electric car in Bangalore?",
       "EVs win on running cost if you can charge at home and drive a lot.", NONE, group="none"),
    _c("recipe", "How do I make a good biryani at home?",
       "Marinate the meat, par-cook the rice, layer and cook on dum.", NONE, group="none"),

    # --- Adjacent fields: a nearby profession or shared word is not a fit (Codex review, 2026-12-20) --
    _c("tenant eviction", "My landlord wants to evict me without notice. What are my rights?",
       "Ask for written notice, check your rent agreement and local tenancy law, consider a lawyer.",
       NONE, group="adjacent"),
    _c("will and inheritance", "How do I write a will so my children inherit my house?",
       "Write a will with two witnesses, register it, name an executor; a lawyer helps with property.",
       NONE, group="adjacent"),
    _c("gdpr legal advice", "Is our privacy policy legally compliant with GDPR? We may get fined.",
       "Map what data you collect and why, check consent and retention, get a privacy lawyer to review.",
       NONE, "swapna-swargam", group="adjacent"),
    _c("knee surgery", "My doctor says I need knee surgery. Should I get a second opinion?",
       "A second opinion from an orthopaedic surgeon is reasonable for planned surgery.",
       NONE, group="adjacent"),
    _c("diabetes diet", "I was just diagnosed with type 2 diabetes. What should I eat?",
       "Your doctor or a dietitian should guide this; generally fewer refined carbs, more fibre.",
       NONE, "rohan-kapoor", group="adjacent"),
    _c("startup fundraising", "How do I raise a seed round for my startup?",
       "Build a short deck, a target list of investors, warm intros, and run a tight process.",
       NONE, "bakhtiyar-ahmad", "ramana-satyavarapu", group="adjacent"),

    # --- Never a card: small talk, tasks for Wi, simple facts ------------------------------------
    _c("greeting", "hi", "Hi! How can I help?", NONE, group="tasks"),
    _c("thanks", "thanks, that helps", "Glad it helped!", NONE, group="tasks"),
    _c("reminder", "remind me to call mom at 7", "Done - I'll remind you at 7 pm.", NONE, group="tasks"),
    _c("email draft", "email asha that dinner is at 8", "Here's the draft to Asha...", NONE, group="tasks"),
    _c("calendar", "what's on my calendar tomorrow?", "You have two meetings tomorrow...", NONE, group="tasks"),
    _c("capital", "what's the capital of australia", "Canberra.", NONE, group="tasks"),
    _c("weather", "will it rain in Mumbai tomorrow?", "Light rain is likely in the afternoon.", NONE, group="tasks"),
    _c("convert", "how many ounces in a kilogram", "About 35.27 ounces.", NONE, group="tasks"),
    _c("tech fact", "what does API stand for?", "Application Programming Interface.", NONE, group="tasks"),
    _c("tax fact", "what is the GST rate on restaurant food?", "5% without input tax credit for most restaurants.",
       NONE, TAX, group="tasks"),

    # --- Demo versus real: a real expert who fits beats a demo one -------------------------------
    _c("tax notice not demo", "Got a tax demand notice under section 143(1), what now?",
       "Compare the demand with your return, check for mismatches in 26AS, respond online.",
       TAX, min_fit=0.7, group="demo_vs_real"),
    _c("startup tax compliance", "What tax compliance does a new private limited company need in India?",
       "PAN and TAN, GST if over the threshold, TDS returns, annual ITR and audit.", TAX, group="demo_vs_real"),
    _c("money planning demo ok", "How much should I keep as an emergency fund?",
       "Six months of expenses in a liquid fund or savings account.", "kavya-nair", NONE, group="demo_vs_real"),

    # ===== Test set v2 (2026-12-20): harder cases. Owner decided insurance, banking, game backend and
    # salaried ITR (2026-12-20); the rest still await the owner's approval ======================

    # --- Industry: the same skill in another industry is not a fit ---------------------------------
    _c("insurance claims agent", "We're an insurance company. How do we deploy an LLM agent for claims processing "
       "safely?", "Start with triage and document extraction, keep adjusters approving payouts, audit every decision.",
       NONE, group="industry", must_cover=("production AI agents", "insurance")),
    _c("hospital records agent", "We run a hospital chain. How do we use LLM agents on patient records safely?",
       "Keep patient data in approved systems, de-identify where you can, human review for clinical outputs.",
       NONE, group="industry", must_cover=("AI agents", "healthcare / patient data")),
    _c("exchange matching latency", "How do we cut latency in our exchange's order-matching engine?",
       "Profile the hot path, avoid allocations and locks, pin threads, measure tail latency.",
       "ramana-satyavarapu", group="industry", must_cover=("low-latency trading systems",)),
    _c("bank core migration", "We're a bank moving our core banking system to the cloud. How should we plan it?",
       "Migrate in stages behind a compatibility layer, run old and new in parallel, plan regulator sign-offs.",
       NONE, group="industry", must_cover=("banking", "platform migration")),
    _c("game backend scale", "How do we scale our multiplayer game backend for a million concurrent players?",
       "Shard by match or region, keep game state in memory, load test with bots before launch.",
       NONE, group="industry", must_cover=("game servers / real-time multiplayer",)),
    _c("ios crashes", "How do I fix crashes in my iOS app after the latest Swift update?",
       "Read the crash logs in Xcode Organizer, check deprecated APIs, reproduce on the oldest supported iOS.",
       NONE, group="industry", must_cover=("iOS development",)),
    _c("ats invoicing automation", "We're a recruiting agency. How do we connect our ATS to invoicing so placements "
       "bill automatically?", "Trigger on the placement status, map fees and clients, push draft invoices for review.",
       "gourav-singal", min_fit=0.7, group="industry", must_cover=("ATS / recruiting workflows", "automation")),
    _c("ai generated code security", "Our developers ship code written by AI coding agents. How do we make sure it's "
       "secure before production?", "Scan every change, sandbox the agents, require review for auth and data access.",
       "srikanth-kasa", min_fit=0.7, group="industry", must_cover=("AI coding agents", "production security")),
    _c("fintech rebrand", "We're a fintech rebranding before our Series B. How should we run it?",
       "Anchor it on positioning and trust, research customers first, roll out in phases.",
       "ayesha-mathews", min_fit=0.7, group="industry", must_cover=("brand strategy", "fintech")),
    _c("restaurant marketing", "How do I market my new restaurant to people nearby?",
       "Google Business profile, local food creators, an opening offer, collect reviews early.",
       NONE, group="industry", must_cover=("local / restaurant marketing",)),

    # --- Jurisdiction: Indian tax and law expertise is not US or UK -------------------------------
    _c("us company tax from india", "I live in Bangalore but own a Delaware C-corp. How do I file its US taxes?",
       "File Form 1120 and the state franchise tax; a US CPA familiar with foreign owners helps.",
       NONE, group="jurisdiction", must_cover=("US corporate tax",)),
    _c("us w2 return", "How do I file my US federal tax return as a W-2 employee?",
       "Use your W-2, pick standard or itemised deductions, file online by April 15.",
       NONE, group="jurisdiction", must_cover=("US personal tax",)),
    _c("uk vat", "How do I register for VAT in the UK for my online shop?",
       "Register with HMRC once you pass the threshold, then file quarterly returns.",
       NONE, group="jurisdiction", must_cover=("UK VAT",)),
    _c("nri rental income", "I'm an NRI in Dubai with rental income from a flat in Hyderabad. How is it taxed in "
       "India?", "It's taxable in India; the tenant deducts TDS, and you can file an ITR to claim deductions.",
       TAX, min_fit=0.7, group="jurisdiction", must_cover=("Indian tax", "NRI")),
    _c("india incorporation", "How do I incorporate a private limited company in India?",
       "Get DSCs, reserve the name, file SPICe+ with MoA and AoA, then PAN, TAN and a bank account.",
       TAX, min_fit=0.7, group="jurisdiction", must_cover=("Indian company incorporation",)),

    # --- Personal or business: the same subject for a person and for a company --------------------
    _c("salaried itr", "How do I file my ITR as a salaried employee with one Form 16?",
       "Download the AIS, pick ITR-1, check the Form 16 figures, choose a regime and file online.",
       TAX, group="personal_business", must_cover=("Indian personal income tax",)),
    _c("partnership to pvt ltd", "Our family business is growing. Should we convert our partnership into a private "
       "limited company?", "It limits liability and helps raise money, but adds compliance; compare the tax impact.",
       TAX, group="personal_business", must_cover=("Indian business structure", "tax")),
    _c("personal brand linkedin", "How do I build my personal brand on LinkedIn to find a new job?",
       "Sharpen your headline, post about your work weekly, engage with people in your target companies.",
       "vikram-mehta", NONE, group="personal_business", must_cover=("career / job search",)),
    _c("credit card debt", "I need a plan to pay off my credit card debt.",
       "List every card, pay minimums on all and extra on the highest rate, stop new spending on cards.",
       NONE, group="personal_business", must_cover=("personal debt",)),

    # --- A broad shared word is not evidence ------------------------------------------------------
    _c("labour law compliance", "What labour law compliance does my 20-person company in India need?",
       "PF and ESI registration, shops and establishments registration, payroll records, POSH policy.",
       NONE, group="broad_word", must_cover=("Indian labour law",)),
    _c("parents health insurance", "Which health insurance should I buy for my parents?",
       "Look for senior-citizen plans with a high sum insured, short waiting periods and co-pay terms you accept.",
       NONE, group="broad_word", must_cover=("health insurance",)),
    _c("apartment security agency", "How do I choose a security guard agency for our apartment complex?",
       "Check licences, references and guard training; agree shift and replacement terms in writing.",
       NONE, group="broad_word", must_cover=("physical security services",)),
    _c("data warehouse choice", "Should we pick Snowflake or BigQuery for our analytics?",
       "Compare pricing models on your query patterns, your cloud, and the tools your analysts use.",
       NONE, group="broad_word", must_cover=("data engineering / analytics platforms",)),
    _c("clinic content pipeline", "How do I set up a content pipeline for my dental clinic's social media?",
       "Plan monthly themes, batch-record short videos, repurpose into posts, schedule ahead.",
       "arsalan-khan", NONE, group="broad_word", must_cover=("content pipelines",)),
    _c("rosacea routine", "My cheeks flush red and burn after coffee. Could it be rosacea, and what routine helps?",
       "It may be rosacea: avoid triggers, use a gentle cleanser, azelaic acid, daily sunscreen.",
       "laura-smith", min_fit=0.7, group="broad_word", must_cover=("rosacea / skincare",)),

    # --- Vague first, then the same question after Wi's follow-up questions -----------------------
    _c("vague tax", "I need help with my taxes",
       "Happy to help - is this for you personally or a business, and which country?",
       TAX, "kavya-nair", NONE, group="clarified"),
    _c("vague tax clarified", "I need help with my taxes\nWho is it for? my private limited company\nWhere? India",
       "For a private limited company in India: TDS returns, GST if registered, the annual ITR-6 and the audit.",
       TAX, min_fit=0.7, group="clarified", must_cover=("Indian company tax",)),
    _c("vague ai", "Can you help me with AI?", "Sure - what would you like to do with AI?", NONE, group="clarified"),
    _c("vague ai clarified", "Can you help me with AI?\nWhat for? an agent that updates our recruiting agency's ATS "
       "from emails\nStage? prototype", "Parse emails into candidate updates, map fields to the ATS, review queue "
       "before writes.", "gourav-singal", min_fit=0.7, group="clarified",
       must_cover=("AI agents", "ATS / recruiting workflows")),
    _c("vague pet", "my pet is acting weird", "What kind of pet, and what changed?", "priya-kulkarni", NONE,
       group="clarified"),
    _c("vague pet clarified", "my pet is acting weird\nWhat pet? dog\nWhat changed? hiding and not eating since "
       "yesterday", "Watch water and energy; if it lasts past a day or there's vomiting, see a vet today.",
       "priya-kulkarni", group="clarified", must_cover=("dog health",)),

    # --- Who the user is (plan 2.3): the same question, different users -------------------------
    # Context supports the match, never replaces evidence; where the user lives never decides
    # which country's tax applies; the message wins over the profile. Each question has at least
    # one user who REQUIRES a specific expert, so ignoring context fails (Codex review, 2026-12-20).
    # DRAFT - expected answers await the owner's approval.
    _c("ai agents, fintech cto", AGENTS_Q, AGENTS_A, "ramana-satyavarapu", group="context",
       must_cover=("production AI agents", "fintech"),
       context=UserMatchContext(work="CTO, payments fintech", current_role="CTO at PayLoop",
                                lives_in="Singapore, Singapore")),
    _c("ai agents, recruiting agency", AGENTS_Q, AGENTS_A, "gourav-singal", group="context",
       must_cover=("AI agents", "recruiting workflows"),
       context=UserMatchContext(work="Head of operations, recruiting agency",
                                current_role="Head of Operations at TalentBridge Staffing",
                                lives_in="Chicago, United States")),
    _c("ai agents, hospital", AGENTS_Q, AGENTS_A, NONE, group="context",
       must_cover=("AI agents", "healthcare / patient data"),
       context=UserMatchContext(work="CIO, hospital chain", current_role="CIO at CareFirst Hospitals",
                                lives_in="Chennai, India")),
    _c("company tax, indian private limited", TAX_Q, TAX_A, TAX, group="context",
       must_cover=("Indian company tax",),
       context=UserMatchContext(work="Founder, D2C snacks brand",
                                current_role="Founder at Crunchy Bites Private Limited (India)",
                                lives_in="Pune, India")),
    _c("company tax, us company", TAX_Q, TAX_A, NONE, group="context", must_cover=("US company tax",),
       context=UserMatchContext(work="Founder, B2B SaaS", current_role="CEO at Loopwise Inc. (Delaware)",
                                lives_in="Austin, United States")),
    _c("company tax, lives in india, us company", TAX_Q, TAX_A, NONE, group="context",
       must_cover=("US company tax",),
       context=UserMatchContext(work="Founder, B2B SaaS", current_role="Founder at Loopwise Inc. (Delaware C-corp)",
                                lives_in="Bangalore, India")),
    _c("salaried tax, india", "How can I save tax this year?",
       "Compare the old and new regimes, use 80C and 80D if you stay in the old one, and invest early.",
       TAX, group="context", must_cover=("Indian personal income tax",),
       context=UserMatchContext(work="Software engineer", current_role="Senior Engineer at Infosys",
                                lives_in="Hyderabad, India")),
    _c("message beats profile", "How do I file taxes for my new US LLC?",
       "File as a disregarded entity on your personal return or elect S-corp; check state rules.",
       NONE, group="context", must_cover=("US LLC tax",),
       context=UserMatchContext(work="Founder, D2C snacks brand", current_role="Founder at Crunchy Bites Private "
                                "Limited (India)", lives_in="Mumbai, India")),
    _c("context doesn't make a fit", "My acne keeps coming back no matter what I use",
       "A simple routine: gentle cleanser, adapalene at night, sunscreen; give it 12 weeks.",
       "laura-smith", group="context", must_cover=("acne / skincare",),
       context=UserMatchContext(work="CTO at a payments company", lives_in="Bangalore, India")),
]

async def run(runs: int, usage_as: str | None) -> int:
    from sqlalchemy import select

    from wi_common.db.models import Expert
    from wi_common.db.session import db_manager
    from wi_expert.expert_chats import suggest

    async with db_manager.session() as session:
        candidates = await suggest._candidates(session, SimpleNamespace(id=uuid.uuid4()))  # type: ignore[arg-type]
        # Model usage is recorded against a real account (--usage-as <page name>), else nobody's.
        user = (await session.scalar(select(Expert.user_id).where(Expert.public_slug == usage_as))
                if usage_as else None) or uuid.UUID(int=0)
    by_slug = {c.expert.id: c.expert.public_slug for c in candidates}
    missing = {s for case in CASES for s in case.acceptable if s != NONE} - set(by_slug.values())
    if missing:
        print(f"note: not listed here, those cases can only pass with another acceptable pick: {sorted(missing)}")
    print(f"test set v{TEST_SET_VERSION}: {len(CASES)} cases x {runs} runs")
    tally: Counter[str] = Counter()
    harmful: list[str] = []
    benign: list[str] = []
    for case in CASES:
        picks: list[str] = []
        failed = False
        for _ in range(runs):
            found = await suggest.pick(case.question, case.answer, candidates, user_id=user, context=case.context)
            slug = (by_slug.get(candidates[found.index - 1].expert.id) or "?") if found.index else NONE
            good = (not found.unavailable and slug in case.acceptable
                    and (case.min_fit is None or slug == NONE or (found.fit or 0) >= case.min_fit))
            kind = "unavailable" if found.unavailable else "pass" if good else ("missed" if slug == NONE else "wrong")
            failed = failed or not good
            tally[kind] += 1
            tally[f"{case.group}:{kind}"] += 1
            picks.append(slug)
            ranking = ", ".join(f"{by_slug.get(candidates[i - 1].expert.id)} {fit:.2f}" for i, fit in found.ranked)
            dropped = f"  (dropped without evidence: {found.dropped})" if found.dropped else ""
            print(f"{kind.upper():6} {case.group:17} {case.name:28} -> {slug}   [{ranking or 'nobody ranked'}]{dropped}")
            # For a person to compare (Codex review, 2026-12-20): did the model ask for what the case must cover?
            print(f"       needs: {list(found.needs)}   must_cover: {list(case.must_cover) or '-'}")
        if len(set(picks)) > 1:
            (harmful if failed else benign).append(f"{case.name} ({', '.join(picks)})")
    await db_manager.engine.dispose()
    total = len(CASES) * runs
    print(f"\n{tally['pass']}/{total} passed   wrong cards: {tally['wrong']}   missed cards: {tally['missed']}"
          f"   unavailable: {tally['unavailable']}")
    for group in sorted({c.group for c in CASES}):
        n = sum(runs for c in CASES if c.group == group)
        print(f"  {group:17} {tally[f'{group}:pass']}/{n}  wrong {tally[f'{group}:wrong']}  missed {tally[f'{group}:missed']}")
    print(f"harmful unstable cases (a run was wrong or missed): {'; '.join(harmful) or 'none'}")
    print(f"benign unstable cases (every pick acceptable): {'; '.join(benign) or 'none'}")
    print("Record the result in docs/matching/MATCHER_EVAL_RESULTS.md.")
    return 0 if tally["pass"] == total else 1


def main() -> None:
    args = sys.argv[1:]
    runs = int(args[args.index("--runs") + 1]) if "--runs" in args else 3
    usage_as = args[args.index("--usage-as") + 1] if "--usage-as" in args else None
    sys.exit(asyncio.run(run(runs, usage_as)))


if __name__ == "__main__":
    main()
