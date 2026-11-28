"""Sync metrics: every item is counted by source and status."""
import time

from llm_gateway.telemetry import testing
from wi_connectors.core import sync


async def test_each_item_is_counted_by_source_and_status():
    testing.start_metrics()
    before = testing.metric_value("wi.sync.items", source="gmail", status="FAILED")
    sync._count_item("gmail", "FAILED", time.monotonic())
    assert testing.metric_value("wi.sync.items", source="gmail", status="FAILED") == before + 1
    assert testing.metric_value("wi.sync.item.duration", source="gmail", status="FAILED") >= 1
