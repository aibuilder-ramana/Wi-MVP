"""Tests for sync/runner.py's SyncRunner - focused on the item-concurrency
bounding and error-accounting logic in sync_connector (the per-item ingest
pipeline itself is exercised through its own steps, not here).

process_and_ingest is mocked directly rather than exercising the real
7-step pipeline - these tests are about the concurrency/bookkeeping loop
around it, not the pipeline's own behavior.
"""
import asyncio
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from wi_ingestion.sync import runner as runner_module
from wi_ingestion.sync.runner import SyncRunner


class _AsyncItemIterator:
    """Minimal async-iterable yielding a fixed list of raw items, matching
    the shape a connector's fetch_incremental()/fetch_full() returns.
    """

    def __init__(self, items):
        self._items = list(items)

    def __aiter__(self):
        return self._iter()

    async def _iter(self):
        for item in self._items:
            yield item


class _FakeSession:
    def add(self, *_args, **_kwargs) -> None:
        pass


class _FakeSessionCM:
    async def __aenter__(self):
        return _FakeSession()

    async def __aexit__(self, *_exc_info) -> bool:
        return False


def _fake_connector() -> SimpleNamespace:
    return SimpleNamespace(
        config=SimpleNamespace(connection_id=uuid.uuid4()),
        get_sync_state=AsyncMock(return_value={}),
    )


@pytest.fixture(autouse=True)
def _patch_infra(monkeypatch):
    """Everything sync_connector does besides calling process_and_ingest -
    SyncJob bookkeeping, per-item event logging, checkpoint persistence -
    replaced with no-ops so these tests exercise only the concurrency and
    error-accounting logic actually under test.
    """
    from wi_ingestion import persistence
    from wi_ingestion.sync import state as sync_state

    monkeypatch.setattr(
        persistence, "create_sync_job", AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4()))
    )
    monkeypatch.setattr(persistence, "finish_sync_job", AsyncMock())
    monkeypatch.setattr(sync_state, "save_sync_state", AsyncMock())
    monkeypatch.setattr(sync_state, "mark_sync_attempt_failed", AsyncMock())
    monkeypatch.setattr(runner_module.db_manager, "session", lambda: _FakeSessionCM())
    yield sync_state


async def test_sync_connector_bounds_concurrent_item_processing(monkeypatch):
    """item_concurrency=2 over 6 items: real overlap happens (peak > 1),
    but never exceeds the configured bound.
    """
    monkeypatch.setattr(
        runner_module, "get_settings",
        lambda: SimpleNamespace(sync=SimpleNamespace(item_concurrency=2)),
    )

    current = 0
    peak = 0
    lock = asyncio.Lock()

    async def fake_process_and_ingest(_user_id, _connection_id, _connector_type, raw_item):
        nonlocal current, peak
        async with lock:
            current += 1
            peak = max(peak, current)
        await asyncio.sleep(0.02)
        async with lock:
            current -= 1
        return {"is_new": True, "status": "ingested", "title": str(raw_item)}

    runner = SyncRunner(graph_service=SimpleNamespace())
    monkeypatch.setattr(runner, "process_and_ingest", fake_process_and_ingest)

    result = await runner.sync_connector(
        uuid.uuid4(), _fake_connector(), "gmail", "INCREMENTAL", _AsyncItemIterator(range(6))
    )

    assert peak == 2
    assert result == {
        "processed": 6, "created": 6, "updated": 0, "errors": 0,
        "last_sync": result["last_sync"],
    }


async def test_sync_connector_counts_errors_and_skips_checkpoint_on_failure(monkeypatch):
    monkeypatch.setattr(
        runner_module, "get_settings",
        lambda: SimpleNamespace(sync=SimpleNamespace(item_concurrency=3)),
    )

    async def fake_process_and_ingest(_user_id, _connection_id, _connector_type, raw_item):
        if raw_item == "bad":
            raise RuntimeError("boom")
        return {"is_new": False, "status": "ingested", "title": raw_item}

    runner = SyncRunner(graph_service=SimpleNamespace())
    monkeypatch.setattr(runner, "process_and_ingest", fake_process_and_ingest)

    sync_state = None
    from wi_ingestion.sync import state as sync_state_module
    sync_state = sync_state_module

    result = await runner.sync_connector(
        uuid.uuid4(), _fake_connector(), "gmail", "INCREMENTAL",
        _AsyncItemIterator(["ok1", "bad", "ok2"]),
    )

    assert result["processed"] == 3
    assert result["errors"] == 1
    assert result["updated"] == 2
    sync_state.save_sync_state.assert_not_called()
    sync_state.mark_sync_attempt_failed.assert_called_once()


async def test_sync_connector_saves_checkpoint_when_no_errors(monkeypatch):
    monkeypatch.setattr(
        runner_module, "get_settings",
        lambda: SimpleNamespace(sync=SimpleNamespace(item_concurrency=2)),
    )

    async def fake_process_and_ingest(_user_id, _connection_id, _connector_type, raw_item):
        return {"is_new": True, "status": "ingested", "title": raw_item}

    runner = SyncRunner(graph_service=SimpleNamespace())
    monkeypatch.setattr(runner, "process_and_ingest", fake_process_and_ingest)

    from wi_ingestion.sync import state as sync_state_module

    result = await runner.sync_connector(
        uuid.uuid4(), _fake_connector(), "gmail", "INCREMENTAL", _AsyncItemIterator(["a", "b"]),
    )

    assert result["errors"] == 0
    sync_state_module.save_sync_state.assert_called_once()
    sync_state_module.mark_sync_attempt_failed.assert_not_called()
