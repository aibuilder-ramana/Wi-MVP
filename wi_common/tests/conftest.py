"""Shared by every wi_common test module."""
import pytest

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
