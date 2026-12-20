"""Fixtures of the wi-expert tests. They run against the disposable Postgres
of NUDGES_TEST_DATABASE_URL (skipped without it) and never import the web.
The database and client fixtures are in support.py."""
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from wi_common.security import auth_store
from wi_expert.tests.support import SERVICE_TOKEN, TEST_URL, LiveDb, live_db, requires_db, run, service_token  # noqa: F401 - re-exported fixtures and names


@pytest.fixture(scope="session", autouse=True)
def _vector_extension():
    """The twin tables use pgvector; a fresh CI database has the files but not the extension."""
    if not TEST_URL:
        return

    async def ensure() -> None:
        engine = create_async_engine(TEST_URL, poolclass=NullPool)
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await engine.dispose()

    run(ensure())


@pytest.fixture(autouse=True)
def _fresh_auth_store():
    """The Google state's single-use nonce in memory, fresh per test (the
    Postgres store has its own tests in wi_common)."""
    previous = auth_store.use(auth_store.MemoryStore())
    yield
    auth_store.use(previous)


@pytest.fixture(autouse=True)
def fake_redis():
    """The chat events (wi_expert/expert_chats/events.py) on an in-memory
    Redis, fresh per test: CI has no Redis."""
    from wi_common.tests.fake_redis import FakeRedis
    from wi_expert.expert_chats import events

    fake = FakeRedis()
    previous = events.use_redis(fake)
    yield fake
    events.use_redis(previous)


@pytest.fixture(autouse=True)
def twin_jobs(monkeypatch):
    """The twin's background jobs (wi_expert/expert_chats/twin.py) are
    recorded instead of started: a TestClient request runs on a loop that ends
    with the request, and most tests don't want the twin at all. A test runs
    them by hand: `run(job())` for each `(chat_id, job)`."""
    from wi_expert.expert_chats import twin

    jobs: list = []
    monkeypatch.setattr(twin, "spawn", lambda job, chat_id: jobs.append((chat_id, job)))
    return jobs


@pytest.fixture(autouse=True)
def twin_test_runs(monkeypatch):
    """The fixed test set's background runs are recorded instead of started.
    A test runs one with `run(testset.run(expert_id))`."""
    from wi_expert.twin_training import testset

    spawned: list = []
    monkeypatch.setattr(testset, "spawn", lambda expert_id: spawned.append(expert_id))
    return spawned


@pytest.fixture(autouse=True)
def _no_expert_pick_model_calls(monkeypatch):
    """The web chat's expert card (expert_chats/suggest.py) asks a model which
    expert fits; a real key in a local .env must never be used by tests. A
    test that wants a pick sets `suggest.pick` itself."""
    from wi_expert.expert_chats import suggest

    async def none(*_args, **_kwargs):
        return suggest.NONE

    monkeypatch.setattr(suggest, "pick", none)


@pytest.fixture(autouse=True)
def starter_model(monkeypatch):
    """The model that writes a public page's starter questions (expert_chats/starters.py)
    never runs in tests: finishing onboarding starts it in the background. By default it
    returns nothing and retries don't wait; a test sets `starter_model.reply` (a
    (questions, ask_me) tuple or an exception) and reads `starter_model.calls`."""
    from wi_expert.expert_chats import starters

    class Model:
        reply: object = ([], None)
        calls: list[str] = []

    model = Model()
    model.calls = []

    async def fake(user_id, profile):
        model.calls.append(profile.name)
        if isinstance(model.reply, Exception):
            raise model.reply
        return model.reply

    monkeypatch.setattr(starters, "_model", fake)
    monkeypatch.setattr(starters, "RETRY_SECONDS", (0.0, 0.0))
    return model


@pytest.fixture(autouse=True)
def match_model(monkeypatch):
    """The model that writes an expert's match document (expert_chats/match_doc.py)
    never runs in tests: onboarding and the matcher start it in the background. By
    default it returns "" (nothing saved) and retries don't wait; a test sets
    `match_model.reply` and reads `match_model.calls` (the names written for)."""
    from wi_expert.expert_chats import match_doc

    class Model:
        reply: object = ""
        calls: list[str] = []

    model = Model()
    model.calls = []

    async def fake(user_id, data):
        model.calls.append(data["name"])
        if isinstance(model.reply, Exception):
            raise model.reply
        return model.reply

    monkeypatch.setattr(match_doc, "_model", fake)
    monkeypatch.setattr(match_doc, "RETRY_SECONDS", (0.0, 0.0))
    return model
