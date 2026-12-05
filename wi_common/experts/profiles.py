"""The longer profile behind each mock expert (demo only): why to trust
them, certificates, a LinkedIn summary and past clients' testimonials.

Everything here is invented, like the experts themselves. The LinkedIn
details are shown as a summary, never as a link: a made-up profile URL
could belong to a real person with the same name.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Certificate:
    name: str
    issuer: str
    year: int


@dataclass(frozen=True)
class Testimonial:
    author: str          # first name and initial only
    context: str         # who they were, e.g. "Founder, B2B SaaS"
    text: str
    rating: int = 5


@dataclass(frozen=True)
class LinkedIn:
    headline: str
    connections: str     # as LinkedIn shows it, e.g. "500+"
    recommendations: int


@dataclass(frozen=True)
class Profile:
    why_trust: tuple[str, ...]
    certificates: tuple[Certificate, ...]
    linkedin: LinkedIn
    testimonials: tuple[Testimonial, ...]
    languages: tuple[str, ...]
    response_time: str
    repeat_clients: int  # percent


PROFILES: dict[str, Profile] = {
    "priya-raman": Profile(
        why_trust=(
            "Sat on the other side of the table: 6 years as a partner at a seed-stage fund",
            "Founders she advised raised $210M+ in total",
            "Reviews every deck line by line - no generic advice",
        ),
        certificates=(
            Certificate("MBA, Venture Capital track", "Stanford Graduate School of Business", 2013),
            Certificate("Venture Deals Certificate", "Kauffman Fellows Academy", 2016),
            Certificate("Startup Finance & Cap Tables", "YC Startup School", 2019),
        ),
        linkedin=LinkedIn("Seed-stage fundraising advisor | Ex-VC partner | 80+ founders funded", "500+", 47),
        testimonials=(
            Testimonial("Arjun M.", "Founder, B2B SaaS", "Priya rebuilt our raise plan in one call. We closed our seed 5 weeks later, oversubscribed."),
            Testimonial("Leah S.", "Co-founder, health tech", "She told us exactly which investors to skip. Saved us months of meetings."),
            Testimonial("Tom R.", "First-time founder", "Clear, honest and fast. Her SAFE advice alone was worth 10x the fee."),
        ),
        languages=("English", "Hindi", "Tamil"),
        response_time="within 2 hours",
        repeat_clients=68,
    ),
    "daniel-okafor": Profile(
        why_trust=(
            "1,500+ visa cases with a 97% approval rate",
            "Specialises in tech workers - H-1B, O-1 and green cards",
            "Explains your options in plain English before you pay for anything else",
        ),
        certificates=(
            Certificate("Juris Doctor", "UC Berkeley School of Law", 2011),
            Certificate("Licensed Attorney", "State Bar of California", 2011),
            Certificate("Member", "American Immigration Lawyers Association", 2012),
        ),
        linkedin=LinkedIn("Immigration attorney for tech talent | H-1B, O-1, EB-1/2", "500+", 63),
        testimonials=(
            Testimonial("Ananya K.", "Software engineer", "Daniel walked me through an H-1B transfer during a layoff. Calm, precise, and right about everything."),
            Testimonial("Marco D.", "Researcher", "Got my O-1 approved on the first try. His checklist was gold."),
            Testimonial("Wei Z.", "Product manager", "Finally understood my green card timeline. Worth every minute."),
        ),
        languages=("English", "French"),
        response_time="within 4 hours",
        repeat_clients=54,
    ),
    "mei-lin": Profile(
        why_trust=(
            "CPA and enrolled agent - can represent you before the IRS",
            "8 years at a Big Four firm before going independent",
            "Has filed for 900+ freelancers and startup employees",
        ),
        certificates=(
            Certificate("Certified Public Accountant", "California Board of Accountancy", 2012),
            Certificate("Enrolled Agent", "Internal Revenue Service", 2014),
            Certificate("Equity Compensation Specialist", "Certified Equity Professional Institute", 2018),
        ),
        linkedin=LinkedIn("CPA | Freelancer & startup equity taxes | Ex-Big Four", "500+", 39),
        testimonials=(
            Testimonial("Dev P.", "Freelance designer", "Mei found $3,800 in deductions my old preparer missed."),
            Testimonial("Hannah L.", "Startup employee", "She explained my RSUs and ISOs better than our HR team ever did."),
            Testimonial("Omar B.", "Small business owner", "Quarterly estimates are no longer a panic. Highly recommend."),
        ),
        languages=("English", "Mandarin"),
        response_time="within 3 hours",
        repeat_clients=81,
    ),
    "carlos-mendes": Profile(
        why_trust=(
            "400+ homes bought and sold across the Bay Area",
            "Specialises in first-time buyers and relocations",
            "Will tell you when NOT to buy",
        ),
        certificates=(
            Certificate("Real Estate Broker License", "California Department of Real Estate", 2010),
            Certificate("Certified Residential Specialist", "Residential Real Estate Council", 2015),
            Certificate("Relocation Certified Professional", "Worldwide ERC", 2017),
        ),
        linkedin=LinkedIn("Bay Area real estate broker | First-time buyers & relocation", "500+", 52),
        testimonials=(
            Testimonial("Sneha R.", "First-time buyer", "Carlos talked us out of an overpriced condo and found a better one two weeks later."),
            Testimonial("James W.", "Relocated from Chicago", "Knew every neighbourhood. Made a stressful move easy."),
            Testimonial("Priyanka V.", "Renter", "Helped me negotiate my lease renewal down by $250 a month."),
        ),
        languages=("English", "Spanish", "Portuguese"),
        response_time="within 1 hour",
        repeat_clients=59,
    ),
    "aisha-khan": Profile(
        why_trust=(
            "Hired 2,000+ people as a recruiter at large tech companies",
            "Clients negotiated $4M+ in raises and better offers",
            "Knows exactly what hiring managers look for",
        ),
        certificates=(
            Certificate("Professional Certified Coach (PCC)", "International Coaching Federation", 2019),
            Certificate("Negotiation Mastery", "Harvard Business School Online", 2020),
            Certificate("Talent Acquisition Strategy", "SHRM", 2016),
        ),
        linkedin=LinkedIn("Career coach for tech | Ex-recruiter | Salary negotiation", "500+", 88),
        testimonials=(
            Testimonial("Rahul S.", "Senior engineer", "Aisha's negotiation script got me a 22% higher offer."),
            Testimonial("Emily C.", "Product designer", "Landed 3 offers in 6 weeks after two sessions with her."),
            Testimonial("Karthik N.", "Engineering manager", "She helped me make the case for my promotion. It worked."),
        ),
        languages=("English", "Urdu", "Hindi"),
        response_time="within 2 hours",
        repeat_clients=72,
    ),
    "ben-hartley": Profile(
        why_trust=(
            "11 years coaching busy professionals",
            "Plans built around your schedule, not a gym fantasy",
            "Certified in both training and nutrition",
        ),
        certificates=(
            Certificate("Certified Personal Trainer", "National Academy of Sports Medicine", 2013),
            Certificate("Precision Nutrition Level 2", "Precision Nutrition", 2017),
            Certificate("Corrective Exercise Specialist", "NASM", 2018),
        ),
        linkedin=LinkedIn("Personal trainer & nutrition coach for busy people", "500+", 34),
        testimonials=(
            Testimonial("Neha G.", "Working parent", "Lost 9 kg in 5 months with 3 short workouts a week."),
            Testimonial("Chris P.", "Software engineer", "First plan I've ever actually stuck to."),
            Testimonial("Ritu A.", "Consultant", "Fixed my back pain and my diet in one go."),
        ),
        languages=("English",),
        response_time="within 1 hour",
        repeat_clients=64,
    ),
    "sara-cohen": Profile(
        why_trust=(
            "Independent - compares 20+ carriers, no single company to sell",
            "Explains the fine print before you sign",
            "Helped 1,100+ families pick the right cover",
        ),
        certificates=(
            Certificate("Chartered Life Underwriter (CLU)", "The American College of Financial Services", 2014),
            Certificate("Life, Health & Property License", "California Department of Insurance", 2011),
            Certificate("Certified Insurance Counselor", "The National Alliance", 2016),
        ),
        linkedin=LinkedIn("Independent insurance advisor | Health, life, home & auto", "500+", 41),
        testimonials=(
            Testimonial("Vikram J.", "New parent", "Sara found us a term life policy for half what we were quoted."),
            Testimonial("Laura M.", "Freelancer", "Finally understood my health plan options. No sales pressure."),
            Testimonial("Ahmed F.", "Homeowner", "She caught a gap in our home cover before it cost us."),
        ),
        languages=("English", "Hebrew"),
        response_time="within 3 hours",
        repeat_clients=57,
    ),
    "ravi-iyer": Profile(
        why_trust=(
            "Fee-only fiduciary - legally bound to act in your interest",
            "Former portfolio manager, $1.2B under management",
            "Plain-language plans for people in their 20s to 40s",
        ),
        certificates=(
            Certificate("CERTIFIED FINANCIAL PLANNER", "CFP Board", 2013),
            Certificate("Chartered Financial Analyst (CFA)", "CFA Institute", 2010),
            Certificate("Member", "National Association of Personal Financial Advisors", 2015),
        ),
        linkedin=LinkedIn("Fee-only financial planner | CFP, CFA | Ex-portfolio manager", "500+", 58),
        testimonials=(
            Testimonial("Meera T.", "Product manager", "Ravi gave us a home-buying plan with real numbers. We bought 18 months later."),
            Testimonial("Jason K.", "Engineer", "Clear, no jargon, no products pushed. Exactly what I wanted."),
            Testimonial("Ishaan D.", "Doctor", "Sorted my investments and retirement plan in two calls."),
        ),
        languages=("English", "Hindi", "Kannada"),
        response_time="within 2 hours",
        repeat_clients=76,
    ),
}


def get_profile(expert_id: str) -> Profile | None:
    return PROFILES.get(expert_id)
