"""wi_connectors/core/persistence.py against a disposable Postgres
(NUDGES_TEST_DATABASE_URL, the same throwaway database CI's nudges tests use;
skipped without it): ingestion documents, sync jobs and cancellation,
checkpoints, push channels and connection lookups."""
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from wi_connectors.core import persistence as p

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_URL, reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres")


@pytest_asyncio.fixture
async def db():
    from wi_common.db.models import Base, ConnectorSyncState, GoogleConnection, IngestionDocument, SyncJob, User
    from wi_common.db.session import db_manager
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)   # these tests TRUNCATE - never a real database
    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    tables = [User, GoogleConnection, ConnectorSyncState, IngestionDocument, SyncJob]
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[t.__table__ for t in tables]))
        await conn.execute(text("TRUNCATE users RESTART IDENTITY CASCADE"))
    previous = (db_manager._engine, db_manager._session_factory)
    db_manager._engine = engine
    db_manager._session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    yield db_manager
    db_manager._engine, db_manager._session_factory = previous
    await engine.dispose()


async def _user_and_connection(db, email="me@example.test", status=None, connected_at=None):
    from wi_common.db.models import GoogleConnection, GoogleConnectionStatus, User

    user = User(id=uuid.uuid4(), email=f"{uuid.uuid4().hex[:8]}@example.test", invite_code=uuid.uuid4().hex[:8])
    connection = GoogleConnection(
        id=uuid.uuid4(), user_id=user.id, google_subject_id=uuid.uuid4().hex, google_email=email,
        encrypted_refresh_token="enc", granted_scopes=["gmail.readonly"],
        status=status or GoogleConnectionStatus.ACTIVE, connected_at=connected_at or datetime.now(UTC),
    )
    async with db.session() as session:
        session.add(user)
        await session.flush()
        session.add(connection)
    return user, connection


# --- identity (no database) ---------------------------------------------------------

def test_the_same_message_always_gets_the_same_document_id():
    conn = uuid.uuid4()
    assert p.gmail_source_id(conn, "m1") == p.gmail_source_id(conn, "m1")
    assert p.gmail_source_id(conn, "m1") != p.gmail_source_id(uuid.uuid4(), "m1")    # per connection
    assert p.gmail_source_id(conn, "e1") != p.calendar_source_id(conn, "e1")          # per source
    doc, when = p.gmail_identity(conn, {"id": "m1", "internal_date": "2026-11-18T10:00:00+00:00"})
    assert doc == p.gmail_source_id(conn, "m1") and when == datetime(2026, 11, 18, 10, tzinfo=UTC)


@pytest.mark.parametrize("updated", [None, "garbage"])
def test_a_calendar_event_without_a_usable_update_time_uses_now(updated):
    _, when = p.calendar_identity(uuid.uuid4(), {"id": "e1", "updated": updated})
    assert datetime.now(UTC) - when < timedelta(seconds=5)


# --- ingestion documents ------------------------------------------------------------

async def test_documents_are_created_then_versioned(db):
    user, conn = await _user_and_connection(db)
    source_id = p.gmail_source_id(conn.id, "m1")
    async with db.session() as session:
        first = await p.upsert_ingestion_document(session, user.id, "gmail", source_id, uuid.uuid4(), "h1", {"message_id": "m1"})
        assert first.version == 1 and first.graphiti_episode_uuid is None
        first.graphiti_episode_uuid = "ep-1"   # wi_rag graphed it

    async with db.session() as session:
        again = await p.upsert_ingestion_document(session, user.id, "gmail", source_id, uuid.uuid4(), "h2", None)
        assert again.id == first.id and again.version == 2 and again.content_hash == "h2"
        assert again.graphiti_episode_uuid is None and again.doc_metadata == {}   # new content needs a new episode

    async with db.session() as session:
        found = await p.get_ingestion_document(session, "gmail", source_id)
        assert found.id == first.id
        assert await p.get_ingestion_document(session, "calendar", source_id) is None   # other source type


async def test_recorded_gmail_ids_are_found_per_connection(db):
    user, conn = await _user_and_connection(db)
    async with db.session() as session:
        await p.upsert_ingestion_document(session, user.id, "gmail", p.gmail_source_id(conn.id, "m1"), uuid.uuid4(), "h")
    async with db.session() as session:
        assert await p.get_recorded_gmail_message_ids(session, conn.id, ["m1", "m2"]) == {"m1"}
        assert await p.get_recorded_gmail_message_ids(session, uuid.uuid4(), ["m1"]) == set()
        assert await p.get_recorded_gmail_message_ids(session, conn.id, []) == set()


# --- sync jobs ----------------------------------------------------------------------

async def test_a_sync_job_runs_finishes_and_can_be_cancelled(db):
    user, conn = await _user_and_connection(db)
    async with db.session() as session:
        gmail_job = await p.create_sync_job(session, user.id, conn.id, "gmail", "INCREMENTAL")
        calendar_job = await p.create_sync_job(session, user.id, conn.id, "calendar", "INCREMENTAL")
        assert gmail_job.status == "RUNNING" and gmail_job.resource_type == "GMAIL"

    matched = await p.request_sync_cancellation(user.id, ["gmail"])
    assert matched == [(gmail_job.id, "GMAIL")]
    async with db.session() as session:
        assert await p.is_cancel_requested(session, gmail_job.id) is True
        assert await p.is_cancel_requested(session, calendar_job.id) is False
        assert await p.is_cancel_requested(session, uuid.uuid4()) is False
        await p.finish_sync_job(session, gmail_job.id, "CANCELLED", 3, 1, 0, error_message=None)
        await p.finish_sync_job(session, uuid.uuid4(), "COMPLETED", 0, 0, 0)   # unknown job: no-op

    async with db.session() as session:
        from wi_common.db.models import SyncJob
        done = await session.get(SyncJob, gmail_job.id)
        assert (done.status, done.records_processed, done.records_created) == ("CANCELLED", 3, 1) and done.completed_at

    # finished jobs are no longer cancellable; every connector type by default
    assert await p.request_sync_cancellation(user.id) == [(calendar_job.id, "CALENDAR")]
    assert await p.request_sync_cancellation(uuid.uuid4()) == []


# --- checkpoints and push channels ----------------------------------------------------

async def test_a_checkpoint_only_moves_forward_on_success(db):
    _, conn = await _user_and_connection(db)
    assert await p.load_sync_state(conn.id, "gmail") is None

    await p.save_sync_state(conn.id, "gmail", {"last_sync_token": "100"})
    await p.mark_sync_attempt_failed(conn.id, "gmail", "boom" * 1000)
    state = await p.load_sync_state(conn.id, "gmail")
    assert state["last_sync_token"] == "100" and state["sync_status"] == "FAILED"   # failure never moves it

    await p.save_sync_state(conn.id, "gmail", {"last_sync_token": "200", "sync_status": "ACTIVE"})
    await p.save_sync_state(conn.id, "gmail", {})                                 # no token: keep the last one
    state = await p.load_sync_state(conn.id, "gmail")
    assert state["last_sync_token"] == "200" and state["sync_status"] == "ACTIVE" and state["last_sync_at"]


async def test_a_failure_before_any_checkpoint_is_still_recorded(db):
    _, conn = await _user_and_connection(db)
    await p.mark_sync_attempt_failed(conn.id, "calendar", "first sync failed")
    assert (await p.load_sync_state(conn.id, "calendar"))["sync_status"] == "FAILED"


async def test_a_watch_never_clobbers_the_checkpoint(db):
    _, conn = await _user_and_connection(db)
    await p.save_sync_state(conn.id, "calendar", {"last_sync_token": "sync-1"})
    expires = datetime.now(UTC) + timedelta(days=7)
    await p.save_watch_channel(conn.id, "calendar", expiration_at=expires, channel_id="ch-1", channel_resource_id="res-1", channel_token="secret")

    assert (await p.load_sync_state(conn.id, "calendar"))["last_sync_token"] == "sync-1"
    assert await p.get_watch_channel(conn.id, "calendar") == {"channel_id": "ch-1", "resource_id": "res-1", "expiration_at": expires}
    assert await p.get_watch_expiration(conn.id, "calendar") == expires
    assert await p.find_active_channel("ch-1", "calendar") == {"connection_id": conn.id, "user_id": conn.user_id, "token": "secret"}


async def test_unknown_or_missing_channels(db):
    _, conn = await _user_and_connection(db)
    assert await p.get_watch_channel(conn.id, "calendar") is None
    assert await p.get_watch_expiration(conn.id, "gmail") is None
    assert await p.find_active_channel("", "calendar") is None
    assert await p.find_active_channel("nope", "calendar") is None
    await p.save_watch_channel(conn.id, "gmail", expiration_at=datetime.now(UTC))   # Gmail: no channel id
    assert await p.get_watch_channel(conn.id, "gmail") is None


async def test_a_disconnected_connections_channel_is_ignored(db):
    from wi_common.db.models import GoogleConnectionStatus
    _, conn = await _user_and_connection(db, status=GoogleConnectionStatus.DISCONNECTED)
    await p.save_watch_channel(conn.id, "calendar", channel_id="ch-old", channel_token="t")
    assert await p.find_active_channel("ch-old", "calendar") is None


async def test_renewing_a_watch_keeps_the_discovery_boundary_and_can_drop_the_token(db):
    _, conn = await _user_and_connection(db)
    await p.save_watch_channel(conn.id, "calendar", channel_id="ch-1", channel_token="t1")
    await p.save_watch_channel(conn.id, "calendar", channel_id="ch-2")                 # renewal without a token
    found = await p.find_active_channel("ch-2", "calendar")
    assert found["token"] == ""
    assert await p.find_active_channel("ch-1", "calendar") is None


# --- connections --------------------------------------------------------------------

async def test_connection_lookups(db):
    from wi_common.db.models import GoogleConnectionStatus
    user, active = await _user_and_connection(db, email="Me@Example.test")
    _, gone = await _user_and_connection(db, email="old@example.test", status=GoogleConnectionStatus.DISCONNECTED)

    assert [c.id for c in await p.get_active_connections_for_user(user.id)] == [active.id]
    assert (await p.get_connection_by_id(gone.id)).id == gone.id       # status-agnostic on purpose
    assert (await p.get_connection_by_google_email("  me@example.TEST ")).id == active.id   # case and spaces
    assert await p.get_connection_by_google_email("old@example.test") is None              # not active
    assert await p.get_connection_by_google_email("") is None


async def test_two_active_connections_with_one_address_pick_the_oldest(db):
    _, newer = await _user_and_connection(db, email="shared@example.test")
    _, older = await _user_and_connection(db, email="shared@example.test", connected_at=datetime.now(UTC) - timedelta(days=30))
    assert (await p.get_connection_by_google_email("shared@example.test")).id == older.id


async def test_reauth_is_flagged_only_on_the_transition(db):
    _, conn = await _user_and_connection(db)
    assert await p.mark_connection_reauth_required(conn.id) is True
    assert await p.mark_connection_reauth_required(conn.id) is False   # already flagged: don't notify again
    assert await p.mark_connection_reauth_required(uuid.uuid4()) is False


async def test_the_earliest_gmail_time_only_moves_back(db):
    from wi_common.db.models import GoogleConnection
    _, conn = await _user_and_connection(db)
    t1, t0 = datetime(2026, 5, 1, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC)
    async with db.session() as session:
        for when in (t1, t0, datetime(2026, 9, 1, tzinfo=UTC), None):
            await p.update_earliest_reference_time(session, conn.id, "gmail", when)
        await p.update_earliest_reference_time(session, conn.id, "calendar", datetime(2020, 1, 1, tzinfo=UTC))   # gmail only
        await p.update_earliest_reference_time(session, uuid.uuid4(), "gmail", t0)                                # unknown: no-op
    async with db.session() as session:
        assert (await session.get(GoogleConnection, conn.id)).earliest_gmail_at == t0
