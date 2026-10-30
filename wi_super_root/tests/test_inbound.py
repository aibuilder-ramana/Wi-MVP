"""inbound.py: status parsing, normalising both tap shapes, and the durable
duplicate guard (the DB part needs NUDGES_TEST_DATABASE_URL, a disposable
Postgres - see wi_nudges/tests/conftest.py)."""
import os
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from wi_super_root.agent import inbound

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")
if TEST_URL:
    from wi_data_access.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)   # these tests TRUNCATE - never a real database


# ----------------------------------------------------------------- statuses

def test_parse_statuses_reads_each_event():
    value = {"statuses": [
        {"id": "wamid.A", "status": "sent", "timestamp": "1790000000", "recipient_id": "1555"},
        {"id": "wamid.B", "status": "failed", "timestamp": "1790000001",
         "errors": [{"code": 131026, "title": "Message undeliverable", "message": "undeliverable"}]},
    ]}
    sent, failed = inbound.parse_statuses(value)
    assert (sent.wamid, sent.status, sent.error_code) == ("wamid.A", "sent", None)
    assert sent.timestamp == datetime.fromtimestamp(1790000000, tz=timezone.utc)
    assert (failed.status, failed.error_code, failed.error_message) == ("failed", "131026", "undeliverable")


def test_parse_statuses_tolerates_missing_and_bad_fields():
    value = {"statuses": [{"id": "wamid.A", "status": "delivered", "timestamp": "not-a-number"}, {"status": "sent"}, {"id": "x"}]}
    events = inbound.parse_statuses(value)
    assert [(e.wamid, e.status, e.timestamp) for e in events] == [("wamid.A", "delivered", None)]


def test_a_value_with_no_statuses_yields_nothing():
    assert inbound.parse_statuses({"messages": []}) == []
    assert inbound.parse_statuses({"statuses": None}) == []


# --------------------------------------------------------------------- taps

def test_a_template_quick_reply_tap_is_normalised():
    message = {"type": "button", "button": {"payload": "nudge:done:abc", "text": "Done"}}
    assert inbound.normalize_tap(message) == inbound.InboundTap("nudge:done:abc", "Done")


def test_a_session_reply_button_tap_is_normalised():
    message = {"type": "interactive", "interactive": {"type": "button_reply", "button_reply": {"id": "nudge:snz:abc", "title": "Snooze"}}}
    assert inbound.normalize_tap(message) == inbound.InboundTap("nudge:snz:abc", "Snooze")


def test_a_list_reply_is_normalised_too():
    message = {"type": "interactive", "interactive": {"type": "list_reply", "list_reply": {"id": "x", "title": "X"}}}
    assert inbound.normalize_tap(message) == inbound.InboundTap("x", "X")


@pytest.mark.parametrize("message", [
    {"type": "text", "text": {"body": "hi"}},
    {"type": "button", "button": {"text": "Done"}},            # no payload: not actionable
    {"type": "interactive", "interactive": {"type": "button_reply", "button_reply": {}}},
    {"type": "button"},
])
def test_anything_else_is_not_a_tap(message):
    assert inbound.normalize_tap(message) is None


# ------------------------------------------------------------- durable dedupe

@pytest_asyncio.fixture
async def inbound_db():
    if not TEST_URL:
        pytest.skip("set NUDGES_TEST_DATABASE_URL to a disposable Postgres to run DB tests")
    from wi_data_access.models import Base, InboundMessage
    from wi_data_access.utils.database import db_manager

    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[InboundMessage.__table__]))
        await conn.execute(text("TRUNCATE inbound_messages"))
    previous = (db_manager._engine, db_manager._session_factory)
    db_manager._engine = engine
    db_manager._session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    yield
    db_manager._engine, db_manager._session_factory = previous
    await engine.dispose()


NOW = datetime(2026, 10, 29, 22, 0, tzinfo=timezone.utc)


async def test_the_second_delivery_of_a_message_is_a_duplicate(inbound_db):
    assert await inbound.claim_inbound("wamid.1", "1555", NOW) is True
    assert await inbound.claim_inbound("wamid.1", "1555", NOW + timedelta(seconds=5)) is False   # in flight
    await inbound.finish_inbound("wamid.1", NOW + timedelta(seconds=6))
    assert await inbound.claim_inbound("wamid.1", "1555", NOW + timedelta(hours=1)) is False     # finished


async def test_a_message_whose_processing_died_is_reclaimed_after_the_window(inbound_db):
    assert await inbound.claim_inbound("wamid.2", "1555", NOW) is True                            # ...then the process dies
    assert await inbound.claim_inbound("wamid.2", "1555", NOW + timedelta(seconds=30)) is False
    assert await inbound.claim_inbound("wamid.2", "1555", NOW + inbound.RECLAIM_AFTER + timedelta(seconds=1)) is True


async def test_concurrent_deliveries_of_one_message_elect_one_winner(inbound_db):
    import asyncio

    results = await asyncio.gather(*[inbound.claim_inbound("wamid.3", "1555", NOW) for _ in range(8)])
    assert results.count(True) == 1


async def test_different_messages_are_independent(inbound_db):
    assert await inbound.claim_inbound("wamid.a", "1555", NOW) is True
    assert await inbound.claim_inbound("wamid.b", "1555", NOW) is True


async def test_a_failed_message_is_reprocessed_at_once_on_a_redelivery(inbound_db):
    assert await inbound.claim_inbound("wamid.f", "1555", NOW) is True
    await inbound.fail_inbound("wamid.f", NOW + timedelta(seconds=1))
    # No waiting out RECLAIM_AFTER: the handler raised, so a redelivery must be handled.
    assert await inbound.claim_inbound("wamid.f", "1555", NOW + timedelta(seconds=2)) is True
    assert await inbound.claim_inbound("wamid.f", "1555", NOW + timedelta(seconds=3)) is False   # now in flight again


async def test_a_message_that_succeeded_is_never_reprocessed(inbound_db):
    assert await inbound.claim_inbound("wamid.s", "1555", NOW) is True
    await inbound.finish_inbound("wamid.s", NOW + timedelta(seconds=1))
    assert await inbound.claim_inbound("wamid.s", "1555", NOW + timedelta(days=1)) is False


async def test_concurrent_redeliveries_of_a_failed_message_elect_one_winner(inbound_db):
    import asyncio

    await inbound.claim_inbound("wamid.race", "1555", NOW)
    await inbound.fail_inbound("wamid.race", NOW)
    results = await asyncio.gather(*[inbound.claim_inbound("wamid.race", "1555", NOW) for _ in range(8)])
    assert results.count(True) == 1
