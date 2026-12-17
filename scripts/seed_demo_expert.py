"""Seeds the demo expert the user app lists (EXPERT_DIRECTORY_IDS), so a real
chat with an expert can be tried end to end: a fictional expert, "Meera Iyer",
labelled as a demo everywhere a user sees her, with a full profile for the
chat's replies to draw on, two topics and two call prices in INR.

    python scripts/seed_demo_expert.py                 # local Postgres (DATABASE_URL)
    python scripts/seed_demo_expert.py --production    # anywhere, only with this flag

In production it runs inside the wi-expert container (railway ssh), and the
run is recorded in docs/security/ACCESS_LOG.md. Idempotent: a second run
changes nothing and prints the same id. Prints only the expert id - never a
phone number, an email or a secret. The account's phone number is a
fictional one (555-01xx, reserved for fiction), so no real person can sign in
as her.

Then set EXPERT_DIRECTORY_IDS=<the printed id> on wi-expert.
"""
import asyncio
import sys
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.config import get_settings
from wi_common.db.models import Expert, ExpertExpertise, ExpertOffering, TaxonomyExpertise
from wi_common.db.session import db_manager
from wi_common.utils.phone import find_or_create_user_by_phone

EXPERT_PHONE = "+15550100002"     # fictional (555-01xx is reserved for fiction)
EMAIL = "demo.expert@example.com"   # example.com: never delivered

PROFILE = {
    "headline": "Demo expert · back, neck and posture",
    "city": "Bengaluru",
    "years_experience": 12,
    "about": (
        "A demo expert on Wi, so you can try chatting with an expert and booking a call. Not a real person: "
        "for pain that is sudden, severe or comes with numbness, see a doctor. Meera's focus is desk work: "
        "stiff lower backs, sore necks and posture, with simple stretches and daily habits."
    ),
    "languages": ["English", "Hindi", "Tamil"],
}
ABOUT_YOU = (
    "I help people who sit all day: lower back stiffness, neck and shoulder pain, posture. I ask where it hurts, "
    "since when, what makes it better or worse, and whether it ever goes down a leg or arm. I suggest gentle "
    "stretches (cat-cow, hip flexor, chin tucks), a walk break every 30 minutes, screen at eye level and feet flat. "
    "Red flags I always send to a doctor: numbness, weakness, pain after a fall, fever, or pain at night that "
    "doesn't ease. I'm a demo expert on Wi, not a real clinician."
)
# (taxonomy id, the title users see, rank): only expertises that need no credential, so they are offerable.
EXPERTISES = [
    ("personal_trainer", "Back, neck and posture", 1),
    ("nutrition", "Eating well at a desk job", 2),
]
OFFERINGS = [(30, 80000), (60, 150000)]   # minutes, price in paise (₹800, ₹1,500)


def ensure_allowed(url: str, env: str, production: bool) -> None:
    host = make_url(url).host or ""
    local = host in ("", "localhost", "127.0.0.1", "::1")
    if not local and not production:
        raise RuntimeError("Refusing: DATABASE_URL is not this machine. Pass --production to seed a real database.")
    if env == "production" and not production:
        raise RuntimeError("Refusing: APP_ENV is production. Pass --production on purpose.")


async def seed(session: AsyncSession) -> uuid.UUID:
    """Creates what is missing and returns the expert's id. Caller commits."""
    user = await find_or_create_user_by_phone(session, EXPERT_PHONE)
    if not user.name:
        user.name = "Meera Iyer"
    expert = (await session.execute(select(Expert).where(Expert.user_id == user.id))).scalar_one_or_none()
    if expert is None:
        now = datetime.now(UTC)
        expert = Expert(
            user_id=user.id, market="IN", lifecycle="registered", first_name="Meera", last_name="Iyer",
            email=EMAIL, is_dummy=True, profile=PROFILE, profile_generated_at=now, registered_at=now,
            about_you={"ideas": [], "answer": ABOUT_YOU, "input_mode": "text", "skipped": False},
        )
        session.add(expert)
        await session.flush()
    else:
        expert.is_dummy = True

    taxonomy = {t.id for t in (await session.execute(
        select(TaxonomyExpertise).where(TaxonomyExpertise.id.in_([e[0] for e in EXPERTISES]))
    )).scalars()}
    have = set((await session.execute(
        select(ExpertExpertise.expertise_id).where(ExpertExpertise.expert_id == expert.id)
    )).scalars())
    for slug, title, rank in EXPERTISES:
        if slug not in taxonomy:
            raise RuntimeError(f"taxonomy expertise {slug!r} is missing: run the migrations (alembic upgrade head)")
        if slug not in have:
            session.add(ExpertExpertise(expert_id=expert.id, expertise_id=slug, title=title, status="confirmed",
                                        rank=rank, covers=[]))
    offered = set((await session.execute(
        select(ExpertOffering.duration_minutes).where(ExpertOffering.expert_id == expert.id)
    )).scalars())
    for minutes, price in OFFERINGS:
        if minutes not in offered:
            session.add(ExpertOffering(expert_id=expert.id, duration_minutes=minutes, currency="INR", price_minor=price))
    await session.flush()
    return expert.id


async def main(production: bool) -> None:
    settings = get_settings()
    ensure_allowed(settings.database.url, settings.app.env, production)
    async with db_manager.session() as session:
        expert_id = await seed(session)
    print(f"expert_id={expert_id}")
    await db_manager.engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main("--production" in sys.argv[1:]))
    except RuntimeError as error:
        sys.exit(str(error))
