"""Sync metrics: every item is counted by source and status, even when the
dashboard row can't be written."""
import time
import uuid

from llm_gateway.telemetry import testing
from wi_connectors.core import sync


class _BrokenDb:
    def session(self):
        raise ConnectionError("db down")


async def test_each_item_is_counted_by_source_and_status(monkeypatch):
    testing.start_metrics()
    monkeypatch.setattr(sync, "db_manager", _BrokenDb())
    before = testing.metric_value("wi.sync.items", source="gmail", status="FAILED")
    await sync._log_item(uuid.uuid4(), uuid.uuid4(), "gmail", "t", "FAILED", time.monotonic(), "boom")
    assert testing.metric_value("wi.sync.items", source="gmail", status="FAILED") == before + 1
    assert testing.metric_value("wi.sync.item.duration", source="gmail", status="FAILED") >= 1
