"""Shared by every wi_common test module."""
import asyncio
import os

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from wi_web_service.auth import store


@pytest.fixture(autouse=True)
def _fresh_auth_store():
    """wi_web_service's rate limits, login codes and used links in memory,
    fresh per test. The Postgres store has its own live-database tests
    (test_web_auth_store.py)."""
    previous = store.use(store.MemoryStore())
    yield
    store.use(previous)


@pytest.fixture(autouse=True)
def fake_redis():
    """The chat events (wi_web_service/expert_chats/events.py) on an
    in-memory Redis, fresh per test: CI has no Redis."""
    from wi_common.tests.fake_redis import FakeRedis
    from wi_web_service.expert_chats import events

    fake = FakeRedis()
    previous = events.use_redis(fake)
    yield fake
    events.use_redis(previous)


@pytest.fixture(autouse=True)
def twin_jobs(monkeypatch):
    """The twin's background jobs (wi_web_service/expert_chats/twin.py, E07)
    are recorded instead of started: a TestClient request runs on a loop that
    ends with the request, and most tests don't want the twin at all. A test
    runs them by hand: `run(job())` for each `(chat_id, job)`."""
    from wi_web_service.expert_chats import twin

    jobs: list = []
    monkeypatch.setattr(twin, "spawn", lambda job, chat_id: jobs.append((chat_id, job)))
    return jobs


@pytest.fixture(autouse=True)
def twin_test_runs(monkeypatch):
    """The fixed test set's background runs (X09) are recorded instead of
    started: the request's loop ends with it. A test runs one with
    `run(testset.run(expert_id))`."""
    from wi_web_service.twin_training import testset

    spawned: list = []
    monkeypatch.setattr(testset, "spawn", lambda expert_id: spawned.append(expert_id))
    return spawned


@pytest.fixture(scope="session", autouse=True)
def _vector_extension():
    """The twin tables use pgvector: create it once on the disposable database.

    The CI image is pgvector/pgvector:pg16 (and docker-compose matches); a
    fresh database has the extension files but not the extension itself. The
    local database already has it, so this is a no-op there.
    """
    url = os.environ.get("NUDGES_TEST_DATABASE_URL")
    if not url:
        return

    async def ensure() -> None:
        engine = create_async_engine(url, poolclass=NullPool)
        async with engine.begin() as conn:
            present = await conn.scalar(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
            if not present:
                await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await engine.dispose()

    asyncio.run(ensure())
