"""wi_personfinder's ingestion consumer: off unless its feature flag is on,
and (until incremental signals are built) only logs what it receives."""
import uuid
from types import SimpleNamespace

import pytest

from wi_personfinder import ingestion_consumer as consumer


def _settings(enabled):
    return SimpleNamespace(feature_flags=SimpleNamespace(personfinder_ingestion_consumer_enabled=enabled))


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_the_consumer_runs_only_when_enabled(monkeypatch, enabled):
    calls = []

    async def loop(topic, name, handler, source_types, stop):
        calls.append((topic, name, source_types, stop))

    monkeypatch.setattr(consumer, "get_settings", lambda: _settings(enabled))
    monkeypatch.setattr(consumer, "run_kafka_consumer_loop", loop)
    await consumer.run(stop="stop")
    expected = [(consumer.INGESTION_EVENTS_TOPIC, "wi_personfinder", ["GMAIL_MESSAGE", "CALENDAR_EVENT"], "stop")]
    assert calls == (expected if enabled else [])


@pytest.mark.asyncio
async def test_events_are_logged_without_their_content(caplog):
    caplog.set_level("INFO", logger="wi_personfinder.ingestion_consumer")
    event = SimpleNamespace(id=7, source_type="GMAIL_MESSAGE", user_id=uuid.uuid4())
    await consumer._handle(event, "Secret salary details")
    assert "event_id=7" in caplog.text and "len(content)=21" in caplog.text
    assert "Secret" not in caplog.text
