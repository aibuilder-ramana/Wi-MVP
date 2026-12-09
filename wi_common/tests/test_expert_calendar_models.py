"""The expert's Calendar tables (wi_common/db/models/expert_calendar.py, N03).

Needs a real Postgres (checks, cascades, the partial unique index): skips
unless NUDGES_TEST_DATABASE_URL points at a disposable database. TRUNCATEs
users and the taxonomy.
"""
import os
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any, Callable

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from wi_common.db.models import (
    Expert,
    ExpertAvailability,
    ExpertChat,
    ExpertConsultation,
    ExpertTimeOff,
    ExpertTwin,
    User,
)

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")

CALENDAR_TABLES = (ExpertAvailability, ExpertTimeOff, ExpertConsultation)


@pytest_asyncio.fixture
async def db():
    from wi_common.db import models
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)  # this fixture TRUNCATEs users
    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: models.Base.metadata.create_all(c))
        await conn.execute(text("TRUNCATE users, taxonomy_domains RESTART IDENTITY CASCADE"))
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    yield factory
    await engine.dispose()


async def _seed(session: AsyncSession) -> tuple[User, Expert]:
    asker = User(phone_number="+919000000002", invite_code=uuid.uuid4().hex[:8])
    expert_user = User(phone_number="+919000000001", invite_code=uuid.uuid4().hex[:8])
    session.add_all([asker, expert_user])
    await session.flush()
    expert = Expert(user_id=expert_user.id, market="IN", first_name="Priya")
    session.add(expert)
    await session.flush()
    return asker, expert


async def _chat(session: AsyncSession, asker: User, expert: Expert) -> ExpertChat:
    twin = ExpertTwin(expert_id=expert.id)
    session.add(twin)
    await session.flush()
    chat = ExpertChat(user_id=asker.id, expert_id=expert.id, twin_id=twin.id, topic="ear scratching")
    session.add(chat)
    await session.flush()
    return chat


def _starts(hour: int = 10) -> datetime:
    return datetime(2026, 12, 10, hour, 0, tzinfo=UTC)


def _consultation(expert: Expert, asker: User, **fields: Any) -> ExpertConsultation:
    start = fields.pop("starts_at", _starts())
    duration = fields.pop("duration_minutes", 30)
    values = {
        "expert_id": expert.id,
        "user_id": asker.id,
        "starts_at": start,
        "ends_at": start + timedelta(minutes=duration),
        "duration_minutes": duration,
        "price_minor": 9_000,
        "currency": "INR",
        "status": "booked",
    } | fields
    return ExpertConsultation(**values)


def _availability(expert: Expert, **fields: Any) -> ExpertAvailability:
    values = {
        "expert_id": expert.id,
        "weekdays": 31,
        "start_minute": 9 * 60,
        "end_minute": 18 * 60,
        "max_per_day": 5,
        "min_notice_minutes": 720,
        "timezone": "Asia/Kolkata",
    } | fields
    return ExpertAvailability(**values)


async def _expect_integrity_error(session: AsyncSession, row: Any) -> None:
    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            session.add(row)
            await session.flush()


async def _count(session: AsyncSession, model: Any) -> int:
    return (await session.execute(select(func.count()).select_from(model))).scalar_one()


async def test_defaults_of_a_consultation(db):
    async with db() as session, session.begin():
        asker, expert = await _seed(session)
        consultation = _consultation(expert, asker)
        session.add(consultation)
        await session.flush()
        await session.refresh(consultation)
        assert consultation.status == "booked"
        assert consultation.simulated is True
        assert consultation.seen_by_expert_at is None
        assert consultation.chat_id is None


async def test_deleting_the_expert_deletes_availability_time_off_and_consultations(db):
    async with db() as session, session.begin():
        asker, expert = await _seed(session)
        session.add_all([
            _availability(expert),
            ExpertTimeOff(expert_id=expert.id, starts_on=date(2026, 12, 24), ends_on=date(2027, 1, 2)),
            _consultation(expert, asker),
        ])
        await session.flush()
        await session.execute(delete(Expert).where(Expert.id == expert.id))

    async with db() as session:
        for model in CALENDAR_TABLES:
            assert await _count(session, model) == 0, model.__tablename__


async def test_deleting_the_user_deletes_their_consultations(db):
    async with db() as session, session.begin():
        asker, expert = await _seed(session)
        session.add(_consultation(expert, asker))
        await session.flush()
        await session.execute(delete(User).where(User.id == asker.id))

    async with db() as session:
        assert await _count(session, ExpertConsultation) == 0


async def test_deleting_the_chat_keeps_the_consultation_without_a_chat(db):
    async with db() as session, session.begin():
        asker, expert = await _seed(session)
        chat = await _chat(session, asker, expert)
        consultation = _consultation(expert, asker, chat_id=chat.id)
        session.add(consultation)
        await session.flush()
        await session.execute(delete(ExpertChat).where(ExpertChat.id == chat.id))
        await session.flush()
        await session.refresh(consultation)
        assert consultation.chat_id is None


async def test_one_booked_consultation_per_start_but_a_canceled_one_does_not_block(db):
    async with db() as session, session.begin():
        asker, expert = await _seed(session)
        session.add_all([
            _consultation(expert, asker),
            _consultation(expert, asker, status="canceled", canceled_at=datetime.now(UTC), canceled_by="expert"),
            # A different start is fine.
            _consultation(expert, asker, starts_at=_starts(11)),
        ])
        await session.flush()
        await _expect_integrity_error(session, _consultation(expert, asker))


@pytest.mark.parametrize("make", [
    lambda expert, asker: _availability(expert, weekdays=0),
    lambda expert, asker: _availability(expert, weekdays=128),
    lambda expert, asker: _availability(expert, start_minute=9 * 60 + 15),
    lambda expert, asker: _availability(expert, start_minute=18 * 60, end_minute=9 * 60),
    lambda expert, asker: _availability(expert, end_minute=24 * 60 + 30),
    lambda expert, asker: _availability(expert, max_per_day=11),
    lambda expert, asker: _availability(expert, min_notice_minutes=60),
    lambda expert, asker: ExpertTimeOff(
        expert_id=expert.id, starts_on=date(2027, 1, 2), ends_on=date(2026, 12, 24),
    ),
    lambda expert, asker: _consultation(expert, asker, status="done"),
    lambda expert, asker: _consultation(expert, asker, canceled_by="twin"),
    lambda expert, asker: _consultation(expert, asker, currency="EUR"),
    lambda expert, asker: _consultation(expert, asker, price_minor=0),
    lambda expert, asker: _consultation(expert, asker, duration_minutes=5),
    lambda expert, asker: _consultation(expert, asker, ends_at=_starts() + timedelta(minutes=45)),
])
async def test_each_check_rejects_its_bad_value(db, make: Callable[[Expert, User], Any]):
    async with db() as session, session.begin():
        asker, expert = await _seed(session)
        await _expect_integrity_error(session, make(expert, asker))
