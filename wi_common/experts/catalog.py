"""The Wi Expert pool. Mock data for now: these are fictional people, not
real experts, and every answer below is pre-written.

twin_answer() is the one seam for the future digital twin. Today it returns
the expert's pre-written answer; later it will generate the answer from the
expert's own knowledge and writing. Callers only rely on its signature.
"""
from dataclasses import dataclass, field
from typing import Optional

_TITLES = {"dr", "mr", "mrs", "ms", "prof", "adv", "ca"}


@dataclass(frozen=True)
class Expert:
    id: str
    name: str
    title: str
    location: str
    years: int
    rating: float
    reviews: int
    sessions: int
    price_amount: int
    price_unit: str
    bio: str
    credentials: tuple[str, ...]
    specialties: tuple[str, ...]
    gender: str
    answer: str = field(repr=False)
    currency: str = "$"
    # Which illustration in static/experts/ to show; the expert's own id
    # for the pool, one picked by gender for a generated expert.
    avatar: str = ""

    @property
    def first_name(self) -> str:
        """The first name, skipping a title ("Dr. Ayesha Reddy" -> "Ayesha")."""
        words = self.name.split()
        while len(words) > 1 and words[0].lower().rstrip(".") in _TITLES:
            words = words[1:]
        return words[0]

    @property
    def price(self) -> str:
        """e.g. "$59" or "₹2,500"."""
        return f"{self.currency}{self.price_amount:,}"


EXPERTS: tuple[Expert, ...] = (
    Expert(
        id="priya-raman",
        name="Priya Raman",
        title="Startup fundraising advisor",
        location="San Francisco, CA",
        years=12,
        rating=4.9,
        reviews=214,
        sessions=640,
        price_amount=59,
        price_unit="30-min call",
        bio="Former partner at a seed-stage fund. Has helped more than 80 founders raise pre-seed through Series A.",
        credentials=("Ex-partner, seed-stage VC fund", "Advised 80+ founders on their raise", "Stanford GSB"),
        specialties=("Pitch decks", "SAFEs and term sheets", "Seed and Series A"),
        gender="Woman",
        answer=(
            "Here's how I'd think about it.\n\n"
            "Start from the milestone, not the amount. Work out what you need to prove to raise the next round, "
            "then raise enough to get there with 18 to 24 months of runway.\n\n"
            "- For a first round, a post-money SAFE is usually the fastest and cheapest route. Save priced rounds for when a lead investor wants one.\n"
            "- Keep total dilution for the round around 15 to 25 percent.\n"
            "- Build a list of 60 to 100 investors who actually write cheques at your stage, and run the process in a tight 4 to 6 week window so interest compounds.\n"
            "- Lead with traction and why now. Most decks bury the one number investors care about.\n\n"
            "If you tell me your stage, current traction and how much you're thinking of raising, I can pressure-test the plan with you."
        ),
    ),
    Expert(
        id="daniel-okafor",
        name="Daniel Okafor",
        title="Immigration attorney",
        location="Oakland, CA",
        years=15,
        rating=4.8,
        reviews=187,
        sessions=910,
        price_amount=79,
        price_unit="30-min consult",
        bio="US immigration lawyer focused on work visas and green cards for people in tech and their families.",
        credentials=("Licensed attorney, State Bar of California", "AILA member", "1,500+ visa cases"),
        specialties=("H-1B and O-1 visas", "Green cards", "Visa transfers and job changes"),
        gender="Man",
        answer=(
            "The right path depends on your current status, your timeline and your employer, so here's the general picture.\n\n"
            "- If you're on an H-1B and changing jobs, the new employer can file a transfer and you can usually start once it's filed. Keep your pay stubs and don't leave a gap of more than 60 days.\n"
            "- If you have strong evidence of recognition (awards, press, papers, judging), an O-1 can be faster and isn't subject to the lottery.\n"
            "- For a green card, the employer-sponsored route (PERM, then I-140) is the most common. Your country of birth decides how long the wait is.\n\n"
            "Before you act, check the dates on your I-94 and your current approval notice. Most problems I see come from a missed date, not a wrong form.\n\n"
            "This is general information, not legal advice for your case. Book a consult and I'll look at your documents."
        ),
    ),
    Expert(
        id="mei-lin",
        name="Mei Lin",
        title="CPA, personal and small business tax",
        location="San Jose, CA",
        years=10,
        rating=4.9,
        reviews=302,
        sessions=1200,
        price_amount=49,
        price_unit="30-min call",
        bio="Certified public accountant who helps freelancers, founders and families keep more of what they earn.",
        credentials=("Certified Public Accountant (CA)", "Enrolled to practice before the IRS", "Ex-Big Four tax"),
        specialties=("Freelancer and 1099 taxes", "Startup equity and RSUs", "Quarterly estimates"),
        gender="Woman",
        answer=(
            "Good question, and it's usually cheaper to sort out now than in April.\n\n"
            "- If you have income without withholding (freelance, RSUs, stock sales), pay quarterly estimates. Paying at least last year's tax (110% if you earned over $150k) avoids the underpayment penalty.\n"
            "- Keep receipts for business expenses, and a separate account for business money. It makes deductions easy to defend.\n"
            "- With RSUs, the shares are taxed when they vest. Employers often withhold only 22%, which can leave you short.\n"
            "- Max out tax-advantaged accounts first: 401(k), HSA, and a SEP-IRA or Solo 401(k) if you're self-employed.\n\n"
            "Send me a rough picture of your income sources and I can tell you what you're likely to owe and how to reduce it."
        ),
    ),
    Expert(
        id="carlos-mendes",
        name="Carlos Mendes",
        title="Real estate broker",
        location="San Francisco, CA",
        years=14,
        rating=4.8,
        reviews=156,
        sessions=430,
        price_amount=39,
        price_unit="30-min call",
        bio="Bay Area broker who has helped hundreds of first-time buyers and renters find the right place.",
        credentials=("Licensed California real estate broker", "400+ homes bought and sold", "Relocation specialist"),
        specialties=("First-time buyers", "Renting and lease renewals", "Neighborhood guidance"),
        gender="Man",
        answer=(
            "Here's what I tell most people in your position.\n\n"
            "- Decide your must-haves first: budget, commute, and the two or three things you won't compromise on. It narrows the search fast.\n"
            "- If your lease is ending, start looking 6 to 8 weeks out. Ask your landlord about renewal terms early, because that's your fallback.\n"
            "- If you're thinking of buying, get pre-approved before you tour. In this market, sellers take pre-approved buyers more seriously.\n"
            "- Visit a neighborhood at night and on a weekend before you commit.\n\n"
            "Tell me your budget, where you work and what matters most, and I'll suggest the three neighborhoods I'd start with."
        ),
    ),
    Expert(
        id="aisha-khan",
        name="Aisha Khan",
        title="Career coach for tech",
        location="Seattle, WA",
        years=9,
        rating=4.9,
        reviews=241,
        sessions=780,
        price_amount=45,
        price_unit="30-min session",
        bio="Former engineering recruiter at large tech companies, now coaching people through job searches and negotiation.",
        credentials=("Ex-tech recruiter, 2,000+ hires", "ICF certified coach", "Negotiated $4M+ in raises"),
        specialties=("Job search strategy", "Salary negotiation", "Promotions and career changes"),
        gender="Woman",
        answer=(
            "Here's the approach I'd take.\n\n"
            "- Be specific about the role you want. A focused search with 20 well-chosen companies beats 200 cold applications.\n"
            "- Referrals get most interviews. Message people who do the job you want and ask for 15 minutes, not a job.\n"
            "- Rewrite your resume around results: what changed because of your work, with numbers.\n"
            "- When the offer comes, always negotiate. Ask for the full package in writing, then counter on base, equity and signing bonus together.\n\n"
            "Share the role you're aiming for and where you are now, and I'll help you build the plan for the next 30 days."
        ),
    ),
    Expert(
        id="ben-hartley",
        name="Ben Hartley",
        title="Personal trainer and nutrition coach",
        location="Austin, TX",
        years=11,
        rating=4.8,
        reviews=198,
        sessions=2100,
        price_amount=29,
        price_unit="30-min session",
        bio="Certified trainer who helps busy people get back into shape with plans they can actually keep.",
        credentials=("NASM certified personal trainer", "Precision Nutrition Level 2", "Former collegiate athlete"),
        specialties=("Getting back into shape", "Strength training", "Sustainable nutrition"),
        gender="Man",
        answer=(
            "The best plan is the one you'll still be doing in three months, so start smaller than you think.\n\n"
            "- Three 30-minute sessions a week is plenty to start: two strength days and one cardio day.\n"
            "- Focus on a few big movements (squat, push, pull, hinge) and add a little weight or a few reps each week.\n"
            "- Aim for about 7,000 to 10,000 steps a day. It matters more than most people think.\n"
            "- For food, get protein in every meal and don't cut everything at once. One change a week sticks better.\n\n"
            "Tell me your schedule, any injuries and what you want to be able to do, and I'll put together your first four weeks."
        ),
    ),
    Expert(
        id="sara-cohen",
        name="Sara Cohen",
        title="Independent insurance advisor",
        location="Berkeley, CA",
        years=13,
        rating=4.7,
        reviews=134,
        sessions=520,
        price_amount=35,
        price_unit="30-min call",
        bio="Licensed insurance advisor who explains health, life, home and auto cover in plain language.",
        credentials=("Licensed in CA for life, health and property", "Independent: compares 20+ carriers", "CLU designation"),
        specialties=("Health plans", "Life insurance", "Home and auto"),
        gender="Woman",
        answer=(
            "Insurance gets much simpler once you know what you're protecting against.\n\n"
            "- Health: compare the out-of-pocket maximum, not just the premium. That's your worst-case year.\n"
            "- Life: if anyone depends on your income, term life is usually enough. A common rule of thumb is 10 to 12 times your income.\n"
            "- Home or renters: check you're covered for replacement cost, and that your liability limit matches what you own.\n"
            "- Auto: raising your deductible is often the easiest way to lower the premium.\n\n"
            "Tell me what you have now and what changed in your life, and I'll show you where the gaps are."
        ),
    ),
    Expert(
        id="ravi-iyer",
        name="Ravi Iyer",
        title="Certified financial planner",
        location="New York, NY",
        years=16,
        rating=4.9,
        reviews=267,
        sessions=990,
        price_amount=55,
        price_unit="30-min call",
        bio="Fee-only financial planner helping people in their 20s to 40s with saving, investing and big money decisions.",
        credentials=("CERTIFIED FINANCIAL PLANNER", "Fee-only fiduciary", "Ex-portfolio manager"),
        specialties=("Budgeting and saving", "Investing basics", "Buying a home, kids, retirement"),
        gender="Man",
        answer=(
            "Here's the order I'd tackle things in.\n\n"
            "- Build an emergency fund of 3 to 6 months of expenses in a high-yield savings account.\n"
            "- Get any employer 401(k) match. It's an instant return.\n"
            "- Pay off high-interest debt (anything above about 7%) before investing more.\n"
            "- Then invest regularly in low-cost index funds, and automate it so it happens without thinking.\n"
            "- For a big goal in under 5 years, like a down payment, keep that money out of the stock market.\n\n"
            "Share your income, savings and the goal you have in mind, and I'll help you put numbers to it."
        ),
    ),
)

_BY_ID = {expert.id: expert for expert in EXPERTS}


def get_expert(expert_id: str) -> Expert | None:
    return _BY_ID.get(expert_id)


def twin_answer(expert: Expert, question: str) -> str:
    """The expert's digital twin answering the user's question.

    Mock: returns the expert's pre-written answer. The real version will
    generate it from the expert's own knowledge, writing and style.
    """
    return expert.answer


AVATAR_PATH = "/static/experts/{id}.png"


def avatar_url(expert: Expert, base_url: str = "") -> str:
    """The expert's picture, served by wi-web-service from
    wi_web_service/static/experts/{id}.png. The website and the WhatsApp
    cards both use this one file, so they always show the same image: the
    website passes no base_url (a same-site path), the WhatsApp side passes
    WEB_SERVICE_URL. Illustrations, never photos: these are fictional people.
    """
    return base_url.rstrip("/") + AVATAR_PATH.format(id=expert.avatar or expert.id)
