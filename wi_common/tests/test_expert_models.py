"""Wi Experts tables (wi_common/db/models/expert.py): the expert side of a
user, owned through users.id, and the constraints that keep their data
honest. Needs a real Postgres (check constraints, cascades, JSONB) and skips
unless NUDGES_TEST_DATABASE_URL points at a disposable database - CI sets
it. TRUNCATEs users and the taxonomy.
"""
import os
import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")


@pytest_asyncio.fixture
async def db():
    from wi_common.db import models
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)  # this fixture TRUNCATEs users
    tables = [
        models.User, models.TaxonomyDomain, models.TaxonomyExpertise, models.Expert, models.ExpertSource,
        models.ExpertOffering, models.ExpertConsent, models.ExpertIdentityCheck, models.ExpertExpertise,
        models.ExpertCredential,
    ]
    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: models.Base.metadata.create_all(c, tables=[t.__table__ for t in tables]))
        await conn.execute(text("TRUNCATE users, taxonomy_domains RESTART IDENTITY CASCADE"))
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    yield factory
    await engine.dispose()


async def _seed(session: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    """A user with an expert, the pet_care domain and the vet expertise."""
    from wi_common.db.models import Expert, TaxonomyDomain, TaxonomyExpertise, User

    user = User(phone_number="+919822061234", invite_code=uuid.uuid4().hex[:8])
    session.add_all([
        user,
        TaxonomyDomain(id="pet_care", name="Pet care"),
        TaxonomyExpertise(
            id="veterinarian", domain_id="pet_care", name="Veterinarian", recruiting=True,
            credential_rules={"IN": {"registers": ["State Veterinary Council"], "number_label": "Registration number"}},
        ),
        TaxonomyExpertise(id="dog_walker", domain_id="pet_care", name="Dog walker"),
    ])
    await session.flush()
    expert = Expert(user_id=user.id, market="IN", first_name="Rohan")
    session.add(expert)
    await session.flush()
    return user.id, expert.id


async def test_a_full_expert_is_deleted_with_its_user(db):
    from wi_common.db.models import (
        Expert,
        ExpertConsent,
        ExpertCredential,
        ExpertExpertise,
        ExpertIdentityCheck,
        ExpertOffering,
        ExpertSource,
        TaxonomyExpertise,
        User,
    )

    now = datetime.now(UTC)
    async with db() as session, session.begin():
        user_id, expert_id = await _seed(session)
        expertise = ExpertExpertise(expert_id=expert_id, expertise_id="veterinarian", title="Small-animal vet",
                                    covers=["Pet nutrition"])
        session.add_all([
            ExpertSource(expert_id=expert_id, kind="linkedin", text="Dr. Rohan Desai...", extracted_at=now),
            ExpertOffering(expert_id=expert_id, duration_minutes=30, price_minor=120_000, currency="INR"),
            ExpertConsent(expert_id=expert_id, kind="terms", market="IN", version="2026-12-01", accepted_at=now),
            ExpertIdentityCheck(expert_id=expert_id, method="mock", document_type="aadhaar", status="verified"),
            expertise,
        ])
        await session.flush()
        session.add(ExpertCredential(expert_expertise_id=expertise.id, register="State Veterinary Council",
                                     registration_number="MSVC/2012/4471"))

    async with db() as session, session.begin():
        await session.delete(await session.get(User, user_id))

    async with db() as session:
        for model in (Expert, ExpertSource, ExpertOffering, ExpertConsent, ExpertIdentityCheck, ExpertExpertise,
                      ExpertCredential):
            assert (await session.execute(select(func.count()).select_from(model))).scalar_one() == 0, model
        # The taxonomy is shared: it stays.
        assert (await session.execute(select(func.count()).select_from(TaxonomyExpertise))).scalar_one() == 2


async def test_one_expert_per_user(db):
    from wi_common.db.models import Expert

    async with db() as session:
        user_id, _ = await _seed(session)
        session.add(Expert(user_id=user_id, market="IN"))
        with pytest.raises(IntegrityError):
            await session.flush()


@pytest.mark.parametrize("field,value", [
    ("market", "UK"),          # v1 opens India and the US only
    ("lifecycle", "platinum"),
])
async def test_expert_values_outside_the_contract_are_refused(db, field, value):
    from wi_common.db.models import Expert, User

    async with db() as session:
        user = User(phone_number="+14155550123", invite_code=uuid.uuid4().hex[:8])
        session.add(user)
        await session.flush()
        session.add(Expert(user_id=user.id, **{"market": "US", field: value}))
        with pytest.raises(IntegrityError):
            await session.flush()


@pytest.mark.parametrize("duration,price,currency", [
    (5, 120_000, "INR"),      # shorter than 10 minutes
    (30, 0, "INR"),           # free
    (30, 8_000, "GBP"),       # not a v1 currency
])
async def test_offerings_outside_the_limits_are_refused(db, duration, price, currency):
    from wi_common.db.models import ExpertOffering

    async with db() as session:
        _, expert_id = await _seed(session)
        session.add(ExpertOffering(expert_id=expert_id, duration_minutes=duration, price_minor=price, currency=currency))
        with pytest.raises(IntegrityError):
            await session.flush()


async def test_one_offering_per_duration(db):
    from wi_common.db.models import ExpertOffering

    async with db() as session:
        _, expert_id = await _seed(session)
        session.add_all([
            ExpertOffering(expert_id=expert_id, duration_minutes=30, price_minor=120_000, currency="INR"),
            ExpertOffering(expert_id=expert_id, duration_minutes=30, price_minor=150_000, currency="INR"),
        ])
        with pytest.raises(IntegrityError):
            await session.flush()


async def test_an_expertise_is_listed_once_per_expert(db):
    from wi_common.db.models import ExpertExpertise

    async with db() as session:
        _, expert_id = await _seed(session)
        session.add_all([
            ExpertExpertise(expert_id=expert_id, expertise_id="veterinarian", title="Vet"),
            ExpertExpertise(expert_id=expert_id, expertise_id="veterinarian", title="Small-animal vet"),
        ])
        with pytest.raises(IntegrityError):
            await session.flush()


async def test_a_taxonomy_expertise_in_use_cannot_be_deleted(db):
    from wi_common.db.models import ExpertExpertise, TaxonomyExpertise

    async with db() as session:
        _, expert_id = await _seed(session)
        session.add(ExpertExpertise(expert_id=expert_id, expertise_id="veterinarian", title="Vet"))
        await session.flush()
        await session.delete(await session.get(TaxonomyExpertise, "veterinarian"))
        with pytest.raises(IntegrityError):
            await session.flush()


async def test_no_credential_rule_is_sql_null(db):
    # "Needs no credential" must be queryable with IS NULL, not a JSON null.
    from wi_common.db.models import TaxonomyExpertise

    async with db() as session, session.begin():
        await _seed(session)
    async with db() as session:
        rows = await session.execute(
            select(TaxonomyExpertise.id).where(TaxonomyExpertise.credential_rules.is_(None))
        )
        assert [r[0] for r in rows] == ["dog_walker"]
