"""The outbox relay against a real Postgres (wi_common/events/log.py):
rows are published in id order and deleted only once Kafka has
acknowledged them, so the table holds exactly what is not yet confirmed
sent. A crash mid-batch loses nothing: the rows come back and are sent
again. Kafka is a fake that records what it was sent."""
import asyncio
import json
import os
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from wi_common.db.models import Base, IngestionEvent, User
from wi_common.events import log as event_log

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")


class FakeKafka:
    """send_and_wait records each event; fail_on makes the n-th send (1-based) raise once."""

    def __init__(self, fail_on: int | None = None):
        self.sent: list[dict] = []
        self.calls = 0
        self.fail_on = fail_on

    async def send_and_wait(self, topic, value, key):
        self.calls += 1
        if self.calls == self.fail_on:
            raise ConnectionError("broker went away mid-batch")
        self.sent.append(json.loads(value))


@pytest_asyncio.fixture
async def db(monkeypatch):
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)
    from wi_common.db.session import db_manager

    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[User.__table__, IngestionEvent.__table__]))
        await conn.execute(text("TRUNCATE ingestion_events CASCADE"))
    previous = (db_manager._engine, db_manager._session_factory)
    db_manager._engine = engine
    db_manager._session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    user_id = uuid.uuid4()
    async with db_manager.session() as session:
        session.add(User(id=user_id, phone_number=f"+1555{uuid.uuid4().int % 10**7:07d}", invite_code=uuid.uuid4().hex[:10]))
    yield db_manager, user_id
    db_manager._engine, db_manager._session_factory = previous
    await engine.dispose()


async def _emit(db_manager, user_id, n, **overrides):
    async with db_manager.session() as session:
        for i in range(n):
            await event_log.emit_event(
                session, user_id=user_id, source_type="GMAIL_MESSAGE", source_id=uuid.uuid4(),
                content_hash=f"h{i}-{uuid.uuid4().hex[:6]}", content=f"email {i}",
                metadata=overrides.get("metadata", {"title": f"Email {i}"}),
            )


async def _left(db_manager) -> int:
    async with db_manager.session() as session:
        return (await session.execute(select(func.count()).select_from(IngestionEvent))).scalar_one()


async def test_rows_are_sent_in_order_then_deleted(db):
    db_manager, user_id = db
    await _emit(db_manager, user_id, 3)
    kafka = FakeKafka()
    assert await event_log._relay_once(kafka) == 3
    assert [m["content"] for m in kafka.sent] == ["email 0", "email 1", "email 2"]
    assert await _left(db_manager) == 0                      # nothing kept once Kafka has it


async def test_a_crash_mid_batch_loses_nothing(db):
    """Kafka acks event 1, then fails on event 2: the pass rolls back, so all
    three rows are still there and the next pass sends them. Event 1 goes out
    twice (at-least-once); none is lost."""
    db_manager, user_id = db
    await _emit(db_manager, user_id, 3)
    kafka = FakeKafka(fail_on=2)
    with pytest.raises(ConnectionError):
        await event_log._relay_once(kafka)
    assert await _left(db_manager) == 3                      # the failed pass deleted nothing
    assert await event_log._relay_once(kafka) == 3
    contents = [m["content"] for m in kafka.sent]
    assert contents == ["email 0", "email 0", "email 1", "email 2"]
    assert await _left(db_manager) == 0


async def test_the_relay_loop_recovers_from_a_failed_pass_by_itself(db, monkeypatch):
    db_manager, user_id = db
    await _emit(db_manager, user_id, 2)
    kafka = FakeKafka(fail_on=1)
    stop = asyncio.Event()
    original = event_log._relay_once

    async def relay_then_stop(producer):
        handled = await original(producer)
        if handled:
            stop.set()
        return handled

    async def producer():
        return kafka

    monkeypatch.setattr(event_log, "_relay_once", relay_then_stop)
    monkeypatch.setattr(event_log, "_get_producer", producer)
    await asyncio.wait_for(event_log.run_outbox_relay_loop(stop=stop, poll_interval_seconds=0.01), 10)
    assert [m["content"] for m in kafka.sent] == ["email 0", "email 1"] and await _left(db_manager) == 0


async def test_rows_already_sent_by_the_old_relay_are_removed_without_sending(db):
    """Before this change sent rows stayed with NULL content and metadata; the
    new relay must not send those empty shells again."""
    db_manager, user_id = db
    async with db_manager.session() as session:
        session.add(IngestionEvent(user_id=user_id, source_type="GMAIL_MESSAGE", source_id=uuid.uuid4(),
                                   content=None, event_metadata=None, content_hash="old"))
    await _emit(db_manager, user_id, 1)
    kafka = FakeKafka()
    assert await event_log._relay_once(kafka) == 2
    assert [m["content"] for m in kafka.sent] == ["email 0"]   # only the real event went out
    assert await _left(db_manager) == 0


async def test_a_new_event_without_metadata_is_still_sent(db):
    """emit_event stores {} rather than NULL, so a new row is never mistaken
    for an old already-sent one."""
    db_manager, user_id = db
    await _emit(db_manager, user_id, 1, metadata=None)
    kafka = FakeKafka()
    await event_log._relay_once(kafka)
    assert [m["content"] for m in kafka.sent] == ["email 0"]
