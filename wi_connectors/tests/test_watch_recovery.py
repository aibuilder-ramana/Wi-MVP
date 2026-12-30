"""Independent recovery of Google push subscriptions."""
import asyncio
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from wi_connectors.wi_google import recovery


@pytest.fixture
def retries(monkeypatch):
    state = {}
    monkeypatch.setattr(recovery, "_retries", state)
    return state


async def test_gmail_outage_does_not_skip_calendar_or_repeat_a_success(monkeypatch, retries):
    user = uuid.uuid4()
    gmail = AsyncMock(side_effect=[TimeoutError(), {"status": "watching"}])
    calendar = AsyncMock(return_value={"status": "watching"})
    monkeypatch.setattr(recovery.watch, "register_watch", gmail)
    monkeypatch.setattr(recovery.calendar_watch, "register_watch", calendar)
    result = await recovery.register_both(user)
    assert result == {"status": "retry_later", "calendar": {"status": "watching"}}
    assert list(retries) == [(user, "gmail")]
    await recovery.register(user, "gmail")
    calendar.assert_awaited_once_with(user)
    assert not retries


async def test_backoff_honors_retry_after_and_stops_on_revocation(monkeypatch, retries):
    user = uuid.uuid4()
    error = OSError()
    error.resp = {"retry-after": "300"}
    handler = AsyncMock(side_effect=[error, {"status": "retry_later"}, {"status": "reauth_required"}])
    monkeypatch.setattr(recovery.watch, "register_watch", handler)
    start = recovery.time.monotonic()
    await recovery.register(user, "gmail")
    assert retries[user, "gmail"][0] >= start + 300
    await recovery.register(user, "gmail")
    assert retries[user, "gmail"][1] == 2
    await recovery.register(user, "gmail")
    assert not retries


async def test_catch_up_failure_does_not_block_other_sources_or_duplicate_retries(monkeypatch, retries):
    broken, retrying, healthy = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    @asynccontextmanager
    async def lock(*args):
        yield True

    app = SimpleNamespace(gmail_pubsub_topic="topic", calendar_webhook_url="configured")
    monkeypatch.setattr(recovery, "sync_lock", lock)
    monkeypatch.setattr(recovery, "get_settings", lambda: SimpleNamespace(app=app))
    monkeypatch.setattr(recovery, "_due", AsyncMock(side_effect=[
        [(broken, False), (retrying, True)], [(healthy, True)],
    ]))
    monkeypatch.setattr(recovery, "publish", AsyncMock(side_effect=TimeoutError()))
    register = AsyncMock()
    monkeypatch.setattr(recovery, "register", register)
    recovery._retry(retrying, "gmail")
    await recovery.reconcile(asyncio.Event())
    register.assert_awaited_once_with(healthy, "calendar")
