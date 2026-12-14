"""Fixtures for the end-to-end pipeline tests: a disposable Postgres (real),
and fakes only at the outside edges - Google's API, the LLM, the Kafka
producer.

    NUDGES_TEST_DATABASE_URL=postgresql+asyncpg://postgres@127.0.0.1:54329/nudges_test \
        pytest tests_e2e

Skipped when NUDGES_TEST_DATABASE_URL is unset. The URL must point at a
DISPOSABLE database: every table used here is truncated before each test.
"""
import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")
if TEST_URL:
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)   # these tests TRUNCATE - never a real database

# "Now" for the consumer side; the email arrives two hours before it.
NOW = datetime(2026, 11, 18, 6, 30, tzinfo=UTC)          # 12:00 PM in Kolkata
RECEIVED = NOW - timedelta(hours=2)
CONNECTED = NOW - timedelta(days=10)

GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


def pytest_collection_modifyitems(config, items):
    if TEST_URL:
        return
    skip = pytest.mark.skip(reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres to run the e2e tests")
    for item in items:
        if "db" in getattr(item, "fixturenames", ()):
            item.add_marker(skip)


def _tables():
    from wi_common.db.models import (
        ConnectorSyncState,
        DeadlineIntakeStat,
        DeadlineSuggestion,
        GoogleConnection,
        IngestionDocument,
        IngestionEvent,
        NudgePreference,
        PendingAgentAction,
        SuggestionPreference,
        User,
    )

    return [
        User, GoogleConnection, ConnectorSyncState, IngestionDocument, IngestionEvent,
        NudgePreference, PendingAgentAction, DeadlineSuggestion,
        SuggestionPreference, DeadlineIntakeStat,
    ]


@pytest_asyncio.fixture
async def db():
    """Points the shared db_manager at the disposable database, with every
    table these tests touch created and emptied."""
    from wi_common.db.models import Base
    from wi_common.db.session import db_manager

    assert_disposable_database(TEST_URL)
    tables = _tables()
    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[t.__table__ for t in tables]))
        names = ", ".join(t.__tablename__ for t in tables)
        await conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    previous = (db_manager._engine, db_manager._session_factory)
    db_manager._engine = engine
    db_manager._session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False,
    )
    yield db_manager
    db_manager._engine, db_manager._session_factory = previous
    await engine.dispose()


@pytest_asyncio.fixture
async def gmail_user(db):
    """A WhatsApp user in Kolkata, opted in to reminders, with an active
    Gmail connection whose stored checkpoint is historyId 100."""
    from types import SimpleNamespace

    from wi_common.db.models import (
        ConnectorSyncState,
        GoogleConnection,
        GoogleConnectionStatus,
        NudgePreference,
        User,
    )

    user_id = uuid.uuid4()
    phone = f"+91{uuid.uuid4().int % 10_000_000_000:010d}"
    async with db.session() as session:
        session.add(User(
            id=user_id, phone_number=phone, preferences={}, invite_code=uuid.uuid4().hex[:12],
            timezone="Asia/Kolkata", timezone_source="user",
        ))
        await session.flush()
        session.add(NudgePreference(
            user_id=user_id, opted_in_at=CONNECTED, privacy_mode="detailed", last_inbound_at=NOW,
        ))
        connection = GoogleConnection(
            user_id=user_id, google_subject_id=f"subject-{user_id}", google_email="me@example.com",
            encrypted_refresh_token="encrypted-test-token", granted_scopes=[GMAIL_SCOPE],
            status=GoogleConnectionStatus.ACTIVE, connected_at=CONNECTED,
        )
        session.add(connection)
        await session.flush()
        session.add(ConnectorSyncState(
            connection_id=connection.id, connector_type="gmail", resource_key="", sync_token="100",
            sync_status="ACTIVE", extra={"nudges_discovery_started_at": CONNECTED.isoformat()},
        ))
    return SimpleNamespace(id=user_id, phone=phone, connection_id=connection.id)


@pytest.fixture(scope="session", autouse=True)
def _vector_extension():
    """The twin e2e test creates the twin tables (vector columns): ensure the
    extension on the disposable database. CI and docker-compose use the
    pgvector image; a fresh database still needs CREATE EXTENSION."""
    if not TEST_URL:
        return

    async def ensure() -> None:
        engine = create_async_engine(TEST_URL, poolclass=NullPool)
        async with engine.begin() as conn:
            present = await conn.scalar(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
            if not present:
                await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await engine.dispose()

    asyncio.run(ensure())


@pytest.fixture(autouse=True)
def _no_jev_calls(monkeypatch):
    """The criticality check runs inside wi-super-root once JEV_API_KEY is set;
    a key in a local .env must never send a test's words to Jev. The contract
    test switches it on with a faked Jev."""
    from wi_super_root.criticality import local  # noqa: PLC0415 - only the agent's tests need it

    monkeypatch.setattr(local, "configured", lambda: False)
