"""Nudges metrics: send outcomes, including one that could not be recorded."""
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock

from llm_gateway.telemetry import testing
from wi_meta import Sent
from wi_nudges import delivery


async def test_send_outcomes_are_counted(monkeypatch):
    testing.start_metrics()
    sent_before = testing.metric_value("wi.nudges.sends", outcome="sent")
    lost_before = testing.metric_value("wi.nudges.sends", outcome="unrecorded")
    monkeypatch.setattr(delivery.asyncio, "sleep", AsyncMock())

    monkeypatch.setattr(delivery, "_record", AsyncMock(return_value="sent"))
    stats = delivery.RunStats()
    await delivery._record_with_retry(uuid.uuid4(), uuid.uuid4(), Sent("wamid.1"), lambda: datetime.now(UTC), stats)
    assert stats.sent == 1
    assert testing.metric_value("wi.nudges.sends", outcome="sent") == sent_before + 1

    monkeypatch.setattr(delivery, "_record", AsyncMock(side_effect=ConnectionError("db down")))
    await delivery._record_with_retry(uuid.uuid4(), uuid.uuid4(), Sent("wamid.2"), lambda: datetime.now(UTC), stats)
    assert testing.metric_value("wi.nudges.sends", outcome="unrecorded") == lost_before + 1
