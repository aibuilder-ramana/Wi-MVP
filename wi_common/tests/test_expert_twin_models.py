"""The expert's twin knowledge tables (wi_common/db/models/expert_twin.py, X02).

Needs a real Postgres (checks, cascades, the vector type): skips unless
NUDGES_TEST_DATABASE_URL points at a disposable database. TRUNCATEs users.
"""
import os
import uuid
from typing import Any, Callable

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from wi_common.db.models import (
    Expert,
    TwinChunk,
    TwinExample,
    TwinLearned,
    TwinProfileCard,
    TwinQuestionSet,
    TwinRule,
    TwinSource,
    TwinTestRun,
    User,
)

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")

TWIN_TABLES = (
    TwinSource, TwinLearned, TwinChunk, TwinExample, TwinRule, TwinProfileCard, TwinTestRun, TwinQuestionSet,
)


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
    user = User(phone_number="+919822061234", invite_code=uuid.uuid4().hex[:8])
    session.add(user)
    await session.flush()
    expert = Expert(user_id=user.id, market="IN", first_name="Rohan")
    session.add(expert)
    await session.flush()
    return user, expert


async def _source(session: AsyncSession, expert: Expert) -> TwinSource:
    source = TwinSource(expert_id=expert.id, kind="link", role="own", url="https://example.com", status="active")
    session.add(source)
    await session.flush()
    return source


async def _example(session: AsyncSession, expert: Expert, **fields: Any) -> TwinExample:
    values = {
        "expert_id": expert.id, "kind": "corrected", "question": "Is it urgent?", "answer": "Call today.",
        "origin": "chat_correct", "request_key": uuid.uuid4().hex,
    } | fields
    example = TwinExample(**values)
    session.add(example)
    await session.flush()
    return example


async def _expect_integrity_error(session: AsyncSession, row: Any) -> None:
    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            session.add(row)
            await session.flush()


async def test_deleting_the_expert_deletes_all_eight_tables(db):
    async with db() as session, session.begin():
        user, expert = await _seed(session)
        source = await _source(session, expert)
        session.add_all([
            TwinLearned(source_id=source.id, text="A learned point", status="kept", position=0),
            TwinChunk(source_id=source.id, expert_id=expert.id, text="A chunk", embedding=[0.0] * 1536, position=0),
        ])
        example = await _example(session, expert)
        session.add_all([
            TwinRule(expert_id=expert.id, text="Always ask first", origin="from_correction", example_id=example.id),
            TwinProfileCard(expert_id=expert.id, text="A short card", inputs_hash="h" * 64),
            TwinTestRun(expert_id=expert.id, example_id=example.id, answer="Call today.", verdict="same", status="done"),
            TwinQuestionSet(expert_id=expert.id, questions=[{"id": "q1", "text": "Is it urgent?"}]),
        ])
        await session.flush()
        await session.execute(delete(User).where(User.id == user.id))

    async with db() as session:
        for model in TWIN_TABLES:
            count = await session.scalar(select(func.count()).select_from(model))
            assert count == 0, model.__tablename__


@pytest.mark.parametrize("make", [
    lambda expert, source, example: TwinSource(expert_id=expert.id, kind="nope", status="active"),
    lambda expert, source, example: TwinSource(expert_id=expert.id, kind="link", role="nope", status="active"),
    lambda expert, source, example: TwinSource(expert_id=expert.id, kind="link", status="nope"),
    lambda expert, source, example: TwinLearned(source_id=source.id, text="x", status="nope"),
    lambda expert, source, example: TwinExample(expert_id=expert.id, kind="nope", question="q", answer="a",
                                                origin="chat_correct"),
    lambda expert, source, example: TwinExample(expert_id=expert.id, kind="corrected", question="q", answer="a",
                                                origin="nope"),
    lambda expert, source, example: TwinExample(expert_id=expert.id, kind="corrected", question="q", answer="a",
                                                origin="chat_correct", stars=0),
    lambda expert, source, example: TwinRule(expert_id=expert.id, text="x", origin="nope"),
    lambda expert, source, example: TwinTestRun(expert_id=expert.id, example_id=example.id, status="done",
                                                verdict="nope"),
    lambda expert, source, example: TwinTestRun(expert_id=expert.id, example_id=example.id, status="nope"),
])
async def test_each_check_rejects_its_bad_value(db, make: Callable[[Expert, TwinSource, TwinExample], Any]):
    async with db() as session, session.begin():
        _, expert = await _seed(session)
        source = await _source(session, expert)
        example = await _example(session, expert)
        await _expect_integrity_error(session, make(expert, source, example))


async def test_request_key_is_unique_per_expert_and_null_is_allowed_twice(db):
    async with db() as session, session.begin():
        _, expert = await _seed(session)
        await _example(session, expert, request_key="same-key")
        await _expect_integrity_error(session, TwinExample(
            expert_id=expert.id, kind="picked", question="q2", answer="a2", origin="train_pick",
            request_key="same-key",
        ))
        session.add_all([
            TwinExample(expert_id=expert.id, kind="picked", question="q3", answer="a3", origin="train_pick"),
            TwinExample(expert_id=expert.id, kind="picked", question="q4", answer="a4", origin="train_pick"),
        ])
        await session.flush()


async def test_an_example_survives_an_embedding_failure_but_a_chunk_does_not(db):
    async with db() as session, session.begin():
        _, expert = await _seed(session)
        source = await _source(session, expert)
        await _example(session, expert, embedding=None)  # allowed: the correction is kept
        await _expect_integrity_error(session, TwinChunk(
            source_id=source.id, expert_id=expert.id, text="A chunk", embedding=None,
        ))


async def test_a_rule_survives_the_example_it_came_from(db):
    async with db() as session, session.begin():
        _, expert = await _seed(session)
        example = await _example(session, expert)
        rule = TwinRule(expert_id=expert.id, text="Always ask first", origin="from_correction", example_id=example.id)
        session.add(rule)
        await session.flush()
        await session.execute(delete(TwinExample).where(TwinExample.id == example.id))
        await session.flush()
        await session.refresh(rule)
        assert rule.example_id is None
