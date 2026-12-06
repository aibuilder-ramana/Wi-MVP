"""Integration fixtures for the DB-backed tests. They need a real Postgres
(SKIP LOCKED, JSONB, unique-constraint races are the point) and skip
themselves unless NUDGES_TEST_DATABASE_URL is set, e.g.

    NUDGES_TEST_DATABASE_URL=postgresql+asyncpg://postgres@127.0.0.1:54329/nudges_test \
        pytest wi_consumers/wi_nudges/tests

The URL must point at a DISPOSABLE database: tables are truncated per test.
"""
import os
import uuid
from datetime import UTC, datetime, timezone

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

TEST_URL = os.environ.get("NUDGES_TEST_DATABASE_URL")
if TEST_URL:
    from wi_common.utils.testing import assert_disposable_database

    assert_disposable_database(TEST_URL)   # these tests TRUNCATE - never a real database
NOW = datetime(2026, 10, 29, 22, 0, tzinfo=UTC)   # Thu 3:00 PM Pacific (PDT)


def pytest_collection_modifyitems(config, items):
    if TEST_URL:
        return
    skip = pytest.mark.skip(reason="set NUDGES_TEST_DATABASE_URL to a disposable Postgres to run DB tests")
    for item in items:
        if "db" in getattr(item, "fixturenames", ()):
            item.add_marker(skip)


@pytest_asyncio.fixture
async def db():
    from wi_common.db.models import (
        Base,
        ConnectorSyncState,
        DeadlineIntakeStat,
        DeadlineSuggestion,
        GoogleConnection,
        InboundMessage,
        IngestionDocument,
        Nudge,
        NudgeAuditEvent,
        NudgeDeliveryAttempt,
        NudgeListSnapshot,
        NudgeOccurrence,
        NudgeOperation,
        NudgePreference,
        NudgeRuntimeFlag,
        NudgeStatusEvent,
        PendingAgentAction,
        SuggestionPreference,
        User,
    )
    from wi_common.db.session import db_manager

    engine = create_async_engine(TEST_URL, poolclass=NullPool)
    tables = [
        User, GoogleConnection, ConnectorSyncState, IngestionDocument, PendingAgentAction, InboundMessage, Nudge, NudgeOccurrence,
        NudgeOperation, NudgeDeliveryAttempt, NudgeAuditEvent, NudgeListSnapshot, NudgePreference, NudgeRuntimeFlag,
        NudgeStatusEvent, DeadlineSuggestion, SuggestionPreference, DeadlineIntakeStat,
    ]
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[t.__table__ for t in tables]))
        await conn.execute(text(
            "TRUNCATE users, nudge_runtime_flags, nudge_status_events, inbound_messages, deadline_intake_stats "
            "RESTART IDENTITY CASCADE"
        ))
    previous = (db_manager._engine, db_manager._session_factory)
    db_manager._engine = engine
    db_manager._session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    yield db_manager
    db_manager._engine, db_manager._session_factory = previous
    await engine.dispose()


@pytest.fixture(autouse=True)
def _reset_config(monkeypatch):
    """Each test starts from default tunables and flags."""
    from wi_common.config import get_settings
    from wi_nudges.config import NudgesConfig, get_config

    cfg = get_config()
    for name, field in NudgesConfig.model_fields.items():
        monkeypatch.setattr(cfg, name, field.get_default(call_default_factory=True))
    monkeypatch.setattr(cfg, "deadline_conversation_idle_seconds", 0)    # tests opt in to the cooldown
    flags = get_settings().feature_flags
    monkeypatch.setattr(flags, "nudges_plumbing_enabled", True)
    monkeypatch.setattr(flags, "nudges_enabled", True)
    monkeypatch.setattr(flags, "nudges_allowlist", "")
    monkeypatch.setattr(flags, "nudges_delivery_enabled", True)
    monkeypatch.setattr(flags, "nudges_deadlines_enabled", False)
    monkeypatch.setattr(flags, "nudges_allowlist", "")
    monkeypatch.setattr(flags, "nudges_deadlines_send_enabled", False)
    monkeypatch.setattr(flags, "nudges_commitments_enabled", False)
    monkeypatch.setattr(flags, "nudges_allowlist", "")
    monkeypatch.setattr(flags, "nudges_commitments_send_enabled", False)


@pytest.fixture
def explicit_opt_in():
    """NUDGES_DEFAULT_OPT_IN=false: nothing proactive until the user opts in."""
    from wi_nudges.config import get_config

    get_config().default_opt_in = False      # _reset_config restores the default after the test


@pytest_asyncio.fixture
async def make_user(db):
    from wi_common.db.models import NudgePreference, User

    async def _make(phone=None, tz="America/Los_Angeles", opted_in=True, window_open=True, privacy="detailed"):
        user_id = uuid.uuid4()
        phone = phone or f"+1415{uuid.uuid4().int % 10_000_000:07d}"
        async with db.session() as session:
            session.add(User(id=user_id, phone_number=phone, preferences={}, invite_code=uuid.uuid4().hex[:12],
                             timezone=tz, timezone_source="user" if tz else None))
            await session.flush()
            if tz is not None or opted_in or window_open:
                session.add(NudgePreference(
                    user_id=user_id,
                    opted_in_at=NOW if opted_in else None, privacy_mode=privacy,
                    last_inbound_at=NOW if window_open else None,
                ))
        return user_id, phone

    return _make


class FakeSender:
    """Records sends; returns queued results, then Sent(wamid.N) with a
    unique N even when sends run concurrently in threads. Tracks how many
    sends were in flight at once."""

    def __init__(self, results=None, delay=0.0):
        import threading

        from wi_meta import Sent

        self.calls = []
        self.results = list(results or [])
        self.delay = delay
        self._sent = Sent
        self._lock = threading.Lock()
        self._in_flight = 0
        self.max_in_flight = 0

    def _record(self, call):
        with self._lock:
            self.calls.append(call)
            number = len(self.calls)
            self._in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self._in_flight)
            queued = self.results.pop(0) if self.results else None
        return number, queued

    def _finish(self, number, queued):
        import time

        if self.delay:
            time.sleep(self.delay)
        with self._lock:
            self._in_flight -= 1
        return queued if queued is not None else self._sent(f"wamid.{number}")

    def send_reply_buttons(self, to_number, body, buttons):
        return self._finish(*self._record(("session", to_number, body, buttons)))

    def send_text_checked(self, to_number, body):
        number, queued = self._record(("text", to_number, body))
        if isinstance(queued, BaseException):
            with self._lock:
                self._in_flight -= 1
            raise queued
        return self._finish(number, queued)

    def send_template(self, to_number, name, language, body_params, button_payloads=None):
        return self._finish(*self._record(("template", to_number, name, body_params, button_payloads)))


@pytest.fixture(autouse=True)
def _time_phrases_read_without_a_model(monkeypatch):
    """Reminder times are read by a model (wi_nudges/reading.py); here a
    stand-in reads the phrases the tests use (fake_reading.py), so no test
    reaches a real model. test_reading.py tests the real reading."""
    from wi_nudges import reading

    from .fake_reading import read as fake_read

    async def read(when_text, now_utc, tz_name, llm_complete, *, user_id):
        return fake_read(when_text, now_utc, tz_name)

    monkeypatch.setattr(reading, "read", read)
