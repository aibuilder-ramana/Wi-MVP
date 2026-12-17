"""Seeds a handful of demo experts, so the expert card and expert chats can be
tried end to end (owner, 2026-12-17): ask a question, get one recommended,
tap Chat, and talk to them. Each is fictional, labelled as a demo everywhere
a user sees them, and answers through their chat replies from a full profile.

    python scripts/seed_demo_experts.py                 # local Postgres (DATABASE_URL)
    python scripts/seed_demo_experts.py --production    # anywhere, only with this flag

In production it runs inside the wi-expert container (railway ssh) and is
recorded in docs/security/ACCESS_LOG.md. Idempotent: a second run changes
nothing and prints the same ids. Prints only expert ids. Each account's phone
number is fictional (555-01xx, reserved for fiction): no real person can sign
in as them.

Then add the printed ids to EXPERT_DIRECTORY_IDS on wi-expert.
"""
import asyncio
import sys
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.config import get_settings
from wi_common.db.models import Expert, ExpertExpertise, ExpertOffering, TaxonomyExpertise
from wi_common.db.session import db_manager
from wi_common.utils.phone import find_or_create_user_by_phone

NOT_REAL = "I'm a demo expert on Wi, not a real person - for anything serious, see a qualified professional."


@dataclass(frozen=True)
class Demo:
    phone: str                       # fictional
    first: str
    last: str
    headline: str
    city: str
    years: int
    about: str                       # the profile users see
    voice: str                       # how they answer (the chat replies read it)
    expertises: list[tuple[str, str]] = field(default_factory=list)   # (taxonomy id, title users see)
    offerings: list[tuple[int, int]] = field(default_factory=lambda: [(30, 90000), (60, 160000)])


DEMOS = [
    Demo("+15550100011", "Ananya", "Rao", "Demo expert · school admissions", "Bengaluru", 10,
         "A demo expert on Wi for trying out expert chats. Ananya helps parents choose a school and get through "
         "admissions: CBSE, ICSE, IB or state board, nursery to class 11, timelines, documents and interviews.",
         "I help parents with school admissions in India. I ask the child's age and class, the city and area, the "
         "boards they're considering, budget and commute. I explain the admission calendar (most nursery and "
         "primary admissions open Oct-Jan), documents (birth certificate, address proof, photos, previous report "
         "card, transfer certificate), entrance tests and parent interviews, and how to shortlist 4-6 schools. "
         + NOT_REAL,
         [("education_consultant", "School admissions"), ("early_childhood", "Nursery and primary")]),
    Demo("+15550100012", "Vikram", "Mehta", "Demo expert · careers and interviews", "Pune", 14,
         "A demo expert on Wi. Vikram coaches people switching careers or preparing for interviews: CVs, "
         "LinkedIn, salary talks and 90-day plans.",
         "I coach career switches and interviews. I ask the current role, years of experience, the role they want "
         "and why, and their timeline. I give a concrete plan: skills gap, 2-3 projects to show, CV and LinkedIn "
         "fixes, how to get referrals, interview practice and salary negotiation. " + NOT_REAL,
         [("career_coach", "Career switches and interviews")]),
    Demo("+15550100013", "Kavya", "Nair", "Demo expert · tax and money", "Kochi", 11,
         "A demo expert on Wi. Kavya explains income tax for salaried people and simple money plans: ITR, old vs "
         "new regime, deductions, notices, SIPs and emergency funds.",
         "I explain Indian income tax and simple personal finance. I ask income sources, the regime, deductions "
         "already used and the deadline. I cover ITR forms, old vs new regime, 80C/80D, HRA, how to read a "
         "notice and reply, and basics like an emergency fund and SIPs. I never ask for passwords or PAN logins. "
         + NOT_REAL,
         [("tax_expert", "Income tax for salaried people"), ("financial_planner", "Saving and investing basics")]),
    Demo("+15550100014", "Rohan", "Kapoor", "Demo expert · fitness and food", "Delhi", 9,
         "A demo expert on Wi. Rohan helps busy people get fitter: weight loss, strength at home and eating well "
         "on a schedule.",
         "I help busy people with fitness and food. I ask age, goal, current activity, injuries and diet "
         "(vegetarian or not). I give a simple weekly plan: 3 strength days at home, daily walks, protein at every "
         "meal, sleep. Anyone with chest pain, dizziness or a medical condition should see a doctor first. "
         + NOT_REAL,
         [("personal_trainer", "Fitness at home"), ("nutrition", "Eating well on a schedule")]),
    Demo("+15550100015", "Priya", "Kulkarni", "Demo expert · dog and cat care", "Mumbai", 12,
         "A demo expert on Wi. Priya answers everyday questions about dogs and cats: food, vaccines, behaviour "
         "and when to see a vet.",
         "I answer everyday pet questions about dogs and cats. I ask the animal, age, breed, what's happening and "
         "since when. I cover feeding, vaccine schedules, deworming, house training and behaviour. Emergencies - "
         "not eating for a day, vomiting blood, trouble breathing, poisoning - go to a vet now. " + NOT_REAL,
         [("veterinarian", "Dog and cat health"), ("dog_walker", "Walks and behaviour")]),
]


def ensure_allowed(url: str, env: str, production: bool) -> None:
    """Never a real database by accident (the same rule as seed_demo_expert.py)."""
    host = make_url(url).host or ""
    local = host in ("", "localhost", "127.0.0.1", "::1")
    if not local and not production:
        raise RuntimeError("Refusing: DATABASE_URL is not this machine. Pass --production to seed a real database.")
    if env == "production" and not production:
        raise RuntimeError("Refusing: APP_ENV is production. Pass --production on purpose.")


async def seed_one(session: AsyncSession, demo: Demo, known: set[str]) -> uuid.UUID:
    user = await find_or_create_user_by_phone(session, demo.phone)
    if not user.name:
        user.name = f"{demo.first} {demo.last}"
    expert = (await session.execute(select(Expert).where(Expert.user_id == user.id))).scalar_one_or_none()
    if expert is None:
        now = datetime.now(UTC)
        expert = Expert(
            user_id=user.id, market="IN", lifecycle="silver", first_name=demo.first, last_name=demo.last,
            email=f"demo.{demo.first.lower()}@example.com", is_dummy=True,
            profile={"headline": demo.headline, "city": demo.city, "years_experience": demo.years, "about": demo.about,
                     "expertise": [title for _, title in demo.expertises], "extras": [], "languages": ["English", "Hindi"]},
            profile_generated_at=now, registered_at=now, silver_at=now,
            about_you={"ideas": [], "answer": demo.voice, "input_mode": "text", "skipped": False},
        )
        session.add(expert)
        await session.flush()
    else:
        expert.is_dummy = True
    have = set((await session.execute(
        select(ExpertExpertise.expertise_id).where(ExpertExpertise.expert_id == expert.id))).scalars())
    for rank, (slug, title) in enumerate(demo.expertises, start=1):
        if slug not in known:
            raise RuntimeError(f"taxonomy expertise {slug!r} is missing")
        if slug not in have:
            session.add(ExpertExpertise(expert_id=expert.id, expertise_id=slug, title=title, status="confirmed",
                                        rank=rank, covers=[]))
    offered = set((await session.execute(
        select(ExpertOffering.duration_minutes).where(ExpertOffering.expert_id == expert.id))).scalars())
    for minutes, price in demo.offerings:
        if minutes not in offered:
            session.add(ExpertOffering(expert_id=expert.id, duration_minutes=minutes, currency="INR", price_minor=price))
    await session.flush()
    return expert.id


async def main(production: bool) -> None:
    settings = get_settings()
    ensure_allowed(settings.database.url, settings.app.env, production)
    async with db_manager.session() as session:
        known = set((await session.execute(select(TaxonomyExpertise.id))).scalars())
        ids = [await seed_one(session, demo, known) for demo in DEMOS]
    print("expert_ids=" + ",".join(str(i) for i in ids))
    await db_manager.engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main("--production" in sys.argv[1:]))
    except RuntimeError as error:
        sys.exit(str(error))
