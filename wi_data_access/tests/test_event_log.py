"""Covers the Kafka-specific logic in wi_data_access/event_log.py added
2026-11-01 (replacing the old Postgres-polling design) - no live broker
needed, AIOKafkaProducer/AIOKafkaConsumer are replaced with fakes.

Three things matter here, per the module's own docstring:
  - the outbox relay loop advances its cursor only after a confirmed send
  - the consumer loop commits only after process_fn succeeds
  - dead-lettering after max_attempts only commits once the DLQ publish
    itself succeeds - a DLQ-publish failure must block the commit and retry
"""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from wi_data_access import event_log


class _FakeCursorRow:
    def __init__(self, last_processed_event_id: int = 0):
        self.consumer_name = event_log._RELAY_CURSOR_NAME
        self.last_processed_event_id = last_processed_event_id


class _FakeSession:
    """Just enough of AsyncSession for run_outbox_relay_loop: get() for
    the cursor row, execute() for the IngestionEvent window query, add()/
    flush() as no-ops (the cursor object itself is mutated in place).
    """
    def __init__(self, cursor_row, events):
        self._cursor_row = cursor_row
        self._events = events

    async def get(self, _model, _pk):
        return self._cursor_row

    async def execute(self, _stmt):
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: self._events))

    def add(self, _obj):
        pass

    async def flush(self):
        pass


def _fake_session_cm(cursor_row, events):
    class _CM:
        async def __aenter__(self):
            return _FakeSession(cursor_row, events)

        async def __aexit__(self, *_exc):
            return False
    return _CM()


def _fake_event(event_id: int, user_id="11111111-1111-1111-1111-111111111111"):
    return SimpleNamespace(
        id=event_id, user_id=user_id, source_type="GMAIL_MESSAGE",
        source_id="22222222-2222-2222-2222-222222222222",
        content_location=f"s3://bucket/{event_id}", content_hash="hash",
        created_at=SimpleNamespace(isoformat=lambda: "2026-11-01T00:00:00+00:00"),
    )


async def test_relay_loop_advances_cursor_only_after_a_successful_send(monkeypatch):
    cursor_row = _FakeCursorRow(last_processed_event_id=0)
    events = [_fake_event(1), _fake_event(2)]
    stop = __import__("asyncio").Event()
    send_count = {"n": 0}

    async def _send_and_wait(*_args, **_kwargs):
        # Stop is checked at the TOP of the next while-iteration, so
        # setting it on the LAST send of this pass still lets the whole
        # pass finish (including that event's cursor advance) - the
        # next pass simply never starts.
        send_count["n"] += 1
        if send_count["n"] == len(events):
            stop.set()

    producer = AsyncMock()
    producer.send_and_wait.side_effect = _send_and_wait

    monkeypatch.setattr(event_log, "_get_producer", AsyncMock(return_value=producer))
    monkeypatch.setattr(event_log.db_manager, "session", lambda: _fake_session_cm(cursor_row, events))

    await event_log.run_outbox_relay_loop(stop=stop, poll_interval_seconds=0)

    assert producer.send_and_wait.await_count == 2
    assert cursor_row.last_processed_event_id == 2


async def test_relay_loop_does_not_advance_past_a_failed_send(monkeypatch):
    cursor_row = _FakeCursorRow(last_processed_event_id=0)
    events = [_fake_event(1), _fake_event(2)]
    producer = AsyncMock()
    producer.send_and_wait.side_effect = [None, RuntimeError("broker down")]
    stop = __import__("asyncio").Event()

    monkeypatch.setattr(event_log, "_get_producer", AsyncMock(return_value=producer))
    monkeypatch.setattr(event_log.db_manager, "session", lambda: _fake_session_cm(cursor_row, events))

    with pytest.raises(RuntimeError):
        await event_log.run_outbox_relay_loop(stop=stop, poll_interval_seconds=0)

    # event 1 (the successful send) advanced the cursor; event 2 (the
    # failed send) must not have - it will be re-sent next pass.
    assert cursor_row.last_processed_event_id == 1


class _FakeMessage:
    def __init__(self, value: dict, key: bytes = b"k", offset: int = 0):
        self.value = json.dumps(value).encode("utf-8")
        self.key = key
        self.offset = offset


class _FakeTopicPartition:
    def __init__(self, partition: int = 0):
        self.partition = partition


def _one_shot_consumer(messages, stop_event):
    """A fake AIOKafkaConsumer: getmany() returns the given messages once,
    then sets stop_event so run_kafka_consumer_loop's outer loop exits.
    """
    tp = _FakeTopicPartition()
    calls = {"done": False}

    async def getmany(timeout_ms=1000):
        if calls["done"]:
            stop_event.set()
            return {}
        calls["done"] = True
        return {tp: messages}

    consumer = AsyncMock()
    consumer.getmany = getmany
    consumer.commit = AsyncMock()
    return consumer, tp


async def test_consumer_loop_commits_only_after_process_fn_succeeds(monkeypatch):
    stop = __import__("asyncio").Event()
    message = _FakeMessage({"id": 1, "source_type": "GMAIL_MESSAGE"})
    consumer, tp = _one_shot_consumer([message], stop)
    producer = AsyncMock()

    monkeypatch.setattr(event_log, "_get_producer", AsyncMock(return_value=producer))
    monkeypatch.setattr(event_log, "AIOKafkaConsumer", lambda *a, **k: consumer)

    process_fn = AsyncMock()
    await event_log.run_kafka_consumer_loop("topic", "consumer-a", process_fn, stop=stop)

    process_fn.assert_awaited_once()
    consumer.commit.assert_awaited_once_with({tp: 1})


async def test_consumer_loop_dead_letters_after_max_attempts_only_once_dlq_publish_succeeds(monkeypatch):
    stop = __import__("asyncio").Event()
    message = _FakeMessage({"id": 1, "source_type": "GMAIL_MESSAGE"})
    consumer, tp = _one_shot_consumer([message], stop)
    producer = AsyncMock()

    monkeypatch.setattr(event_log, "_get_producer", AsyncMock(return_value=producer))
    monkeypatch.setattr(event_log, "AIOKafkaConsumer", lambda *a, **k: consumer)
    monkeypatch.setattr(event_log.asyncio, "sleep", AsyncMock())

    process_fn = AsyncMock(side_effect=RuntimeError("poison message"))
    await event_log.run_kafka_consumer_loop("topic", "consumer-a", process_fn, max_attempts=1, stop=stop)

    producer.send_and_wait.assert_awaited_once()
    assert producer.send_and_wait.await_args.args[0] == event_log.DLQ_TOPIC
    consumer.commit.assert_awaited_once_with({tp: 1})


async def test_consumer_loop_does_not_commit_if_the_dlq_publish_itself_fails(monkeypatch):
    stop = __import__("asyncio").Event()
    message = _FakeMessage({"id": 1, "source_type": "GMAIL_MESSAGE"})
    consumer, tp = _one_shot_consumer([message], stop)
    producer = AsyncMock()
    producer.send_and_wait.side_effect = RuntimeError("broker unreachable")

    monkeypatch.setattr(event_log, "_get_producer", AsyncMock(return_value=producer))
    monkeypatch.setattr(event_log, "AIOKafkaConsumer", lambda *a, **k: consumer)
    monkeypatch.setattr(event_log.asyncio, "sleep", AsyncMock())

    process_fn = AsyncMock(side_effect=RuntimeError("poison message"))
    await event_log.run_kafka_consumer_loop("topic", "consumer-a", process_fn, max_attempts=1, stop=stop)

    consumer.commit.assert_not_awaited()
