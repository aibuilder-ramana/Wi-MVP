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
