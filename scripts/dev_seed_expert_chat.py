"""LOCAL ONLY. Seeds what you need to open an expert chat by hand: a
fictional expert, "Pedro Expert", with the onboarding finished, plus the test-number user who consults.

    set -a; . ./.env.local; set +a        # DATABASE_URL of the local Docker Postgres
    python scripts/dev_seed_expert_chat.py

Refuses to run unless DATABASE_URL points at this machine (localhost,
127.0.0.1, ::1 or a unix socket) and APP_ENV is not production. Idempotent:
running it again changes nothing and prints the same expert id. It prints
only ids, never a phone number or a secret.

What it creates (the taxonomy comes from the migrations; the script does
not touch it):
- user "Pedro Expert", phone +1 555 0100 001 - a fictional number, never a
  real one - and his expert (US, lifecycle "registered", complete profile);
- two confirmed expertises: dog_walker (no credential needed, so offerable)
  and veterinarian (needs a credential, none submitted, so NOT offerable:
  a chat is only opened for expertises that are offerable);
- two offerings: 30 and 60 minutes, in USD;
- the user of the test number +1 347 441 7737 (the one that logs in locally).
Then open the chat with POST /internal/expert-chats/open (wi_expert/
expert_chats/internal.py).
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
from wi_expert.expert_onboarding import rules

EXPERT_PHONE = "+15550100001"       # fictional (555-01xx is reserved for fiction)
TEST_USER_PHONE = "+13474417737"    # the local test number
LOCAL_HOSTS = frozenset({"", "localhost", "127.0.0.1", "::1"})

PROFILE = {
    "headline": "Small-animal vet and dog-walking pro",
    "about": "Ten years in small-animal practice and daily dog care: behaviour changes, diet, vaccines and routines.",
    "city": "Austin",
    "years_experience": 10,
    "expertise": ["Dog walking", "Small-animal health"],
    "extras": [],
}
EXPERTISES = (("dog_walker", "Dog walker", 1), ("veterinarian", "Small-animal vet", 2))
OFFERING_MINUTES = (30, 60)


def ensure_local_database(url: str, env: str) -> None:
    """Raises unless the database is on this machine and this isn't production."""
    host = (make_url(url).host or "").lower()
    if env.lower() == "production" or host not in LOCAL_HOSTS:
        raise RuntimeError(
            "Refusing to seed: DATABASE_URL must point at this machine (localhost) and APP_ENV must not be "
            "production. This script is for the local Docker Postgres only."
        )


async def seed(session: AsyncSession) -> uuid.UUID:
    """Creates what is missing and returns the expert's id. Caller commits."""
    await find_or_create_user_by_phone(session, TEST_USER_PHONE)
    user = await find_or_create_user_by_phone(session, EXPERT_PHONE)
    if not user.name:
        user.name = "Pedro Expert"

    expert = (await session.execute(select(Expert).where(Expert.user_id == user.id))).scalar_one_or_none()
    if expert is None:
        now = datetime.now(UTC)
        expert = Expert(
            user_id=user.id, market="US", lifecycle="registered", first_name="Pedro", last_name="Expert",
            email="pedro.expert@example.com", is_dummy=True, profile=PROFILE,
            profile_generated_at=now, registered_at=now,
            about_you={"ideas": [], "answer": "I walk and treat dogs.", "input_mode": "text", "skipped": False},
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
    for minutes in OFFERING_MINUTES:
        if minutes not in offered:
            session.add(ExpertOffering(expert_id=expert.id, duration_minutes=minutes, currency="USD",
                                       price_minor=rules.suggested_price_minor(minutes, "USD")))
    await session.flush()
    return expert.id


async def main() -> None:
    settings = get_settings()
    ensure_local_database(settings.database.url, settings.app.env)
    async with db_manager.session() as session:
        expert_id = await seed(session)
    print(f"expert_id={expert_id}")
    await db_manager.engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except RuntimeError as error:
        sys.exit(str(error))
