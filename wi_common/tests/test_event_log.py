"""Covers the Kafka-specific logic in wi_common/events/log.py added
2026-11-01 (replacing the old Postgres-polling design) - no live broker
needed, AIOKafkaProducer/AIOKafkaConsumer are replaced with fakes.

Three things matter here, per the module's own docstring:
  - the outbox relay loop advances its cursor only after a confirmed send
  - the consumer loop commits only after process_fn succeeds
  - dead-lettering after max_attempts only commits once the DLQ publish
    itself succeeds - a DLQ-publish failure must block the commit and retry
"""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from wi_common.events import log as event_log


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
        self.statements = []

    async def get(self, _model, _pk):
        return self._cursor_row

    async def execute(self, stmt):
        self.statements.append(stmt)
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: self._events))

    def add(self, _obj):
        pass

    async def flush(self):
        pass


def _fake_session_cm(cursor_row, events, sessions=None):
    class _CM:
        async def __aenter__(self):
            session = _FakeSession(cursor_row, events)
            if sessions is not None:
                sessions.append(session)
            return session

        async def __aexit__(self, *_exc):
            return False
    return _CM()


def _fake_event(event_id: int, user_id="11111111-1111-1111-1111-111111111111", content=None, metadata=None):
    return SimpleNamespace(
        id=event_id, user_id=user_id, source_type="GMAIL_MESSAGE",
        source_id="22222222-2222-2222-2222-222222222222",
        content_hash="hash",
        content=content, event_metadata=metadata,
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


async def test_a_failed_send_keeps_the_cursor_and_the_relay_retries(monkeypatch, caplog):
    """A failed pass (the broker down, or Postgres restarting) must not end
    the relay: it logs, waits, and the next pass re-sends what wasn't acked."""
    cursor_row = _FakeCursorRow(last_processed_event_id=0)
    events = [_fake_event(1), _fake_event(2)]
    stop = __import__("asyncio").Event()
    cursor_at_failure = []
    calls = {"n": 0}

    async def _send_and_wait(*_args, **_kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            cursor_at_failure.append(cursor_row.last_processed_event_id)
            raise RuntimeError("broker down")
        if calls["n"] == 4:
            stop.set()

    producer = AsyncMock()
    producer.send_and_wait.side_effect = _send_and_wait
    monkeypatch.setattr(event_log, "_get_producer", AsyncMock(return_value=producer))
    monkeypatch.setattr(event_log.db_manager, "session", lambda: _fake_session_cm(cursor_row, events))

    with caplog.at_level("ERROR"):
        await event_log.run_outbox_relay_loop(stop=stop, poll_interval_seconds=0)

    # Event 1 was acked before the failure, event 2 was not: the cursor
    # stayed at 1. The relay kept going and finished on the next pass.
    assert cursor_at_failure == [1]
    assert cursor_row.last_processed_event_id == 2
    assert "outbox relay pass failed" in caplog.text


async def test_the_relay_survives_the_database_going_away(monkeypatch):
    stop = __import__("asyncio").Event()
    attempts = {"n": 0}
    cursor_row = _FakeCursorRow(last_processed_event_id=0)

    def _session():
        attempts["n"] += 1
        if attempts["n"] <= 2:
            raise ConnectionError("connection is closed")      # Postgres restarting
        stop.set()
        return _fake_session_cm(cursor_row, [])

    monkeypatch.setattr(event_log, "_get_producer", AsyncMock(return_value=AsyncMock()))
    monkeypatch.setattr(event_log.db_manager, "session", _session)
    await event_log.run_outbox_relay_loop(stop=stop, poll_interval_seconds=0)
    assert attempts["n"] == 3


async def test_relay_publishes_the_content_inline_then_clears_it_from_postgres(monkeypatch):
    cursor_row = _FakeCursorRow(last_processed_event_id=0)
    events = [_fake_event(1, content="Pay by Friday", metadata={"sender": "a@b.c", "title": "Email: Bill"})]
    stop = asyncio.Event()
    sent = []

    async def _send_and_wait(_topic, value, key):
        sent.append(json.loads(value))
        stop.set()

    producer = AsyncMock()
    producer.send_and_wait.side_effect = _send_and_wait
    sessions = []
    monkeypatch.setattr(event_log, "_get_producer", AsyncMock(return_value=producer))
    monkeypatch.setattr(event_log.db_manager, "session", lambda: _fake_session_cm(cursor_row, events, sessions))

    await event_log.run_outbox_relay_loop(stop=stop, poll_interval_seconds=0)

    assert sent[0]["content"] == "Pay by Friday"
    assert sent[0]["metadata"] == {"sender": "a@b.c", "title": "Email: Bill"}
    clear = sessions[0].statements[-1]
    from sqlalchemy.dialects import postgresql
    sql = str(clear.compile(dialect=postgresql.dialect()))
    assert clear.is_update and "event_metadata=NULL" in sql   # SQL NULL, not the JSON literal null
    assert clear.compile().params["content"] is None


async def test_with_content_hands_over_the_content_from_the_message(monkeypatch):
    seen = []

    async def handler(event, content):
        seen.append((content, event.metadata))

    await event_log.with_content(handler)({
        "id": 1, "user_id": "11111111-1111-1111-1111-111111111111", "source_type": "GMAIL_MESSAGE",
        "source_id": "22222222-2222-2222-2222-222222222222", "content_hash": "h",
        "created_at": "2026-11-10T00:00:00+00:00", "content": "Pay by Friday", "metadata": {"labels": ["INBOX"]},
    })
    assert seen == [("Pay by Friday", {"labels": ["INBOX"]})]


async def test_an_old_event_without_content_is_skipped():
    seen = []

    async def handler(event, content):
        seen.append(content)

    await event_log.with_content(handler)({
        "id": 1, "user_id": "11111111-1111-1111-1111-111111111111", "source_type": "GMAIL_MESSAGE",
        "source_id": "22222222-2222-2222-2222-222222222222", "content_location": "ingestion-documents/x.txt",
        "content_hash": "h", "created_at": "2026-11-01T00:00:00+00:00",
    })
    assert seen == []


def test_logged_and_dead_lettered_payloads_never_include_the_email():
    payload = {"id": 1, "content_hash": "h", "content": "secret body", "metadata": {"sender": "a@b.c"}}
    assert event_log._without_content(payload) == {"id": 1, "content_hash": "h"}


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
    consumer.seek = MagicMock()          # aiokafka's seek() is synchronous
    consumer.assignment = MagicMock(return_value=set())  # so is assignment()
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


# ---------------------------------------------------------------------------
# Retry semantics against a consumer that models Kafka's POSITION: getmany()
# advances it past everything it hands over, only seek() rewinds it. The
# one-shot fake above could not see a failed message being skipped.

_real_sleep = asyncio.sleep       # captured before tests patch it, so a runaway loop still yields to wait_for


class _PositionConsumer:
    def __init__(self, log, stop):
        self.log = log                                   # {tp: [_FakeMessage, ...]}
        self.position = {tp: 0 for tp in log}
        self.commits = []                                # every commit() call, in order
        self.committed = {tp: 0 for tp in log}
        self.seeks = []
        self.stop_event = stop

    async def start(self):
        pass

    async def getmany(self, timeout_ms=1000):
        await _real_sleep(0)
        batch = {}
        for tp, messages in self.log.items():
            chunk = messages[self.position[tp]:]
            if chunk:
                batch[tp] = chunk
                self.position[tp] = len(messages)
        if not batch and all(self.committed[tp] >= len(self.log[tp]) for tp in self.log):
            self.stop_event.set()
        return batch

    def seek(self, tp, offset):
        self.seeks.append((tp.partition, offset))
        self.position[tp] = offset

    def assignment(self):
        return set()   # no lag reported by this fake

    async def commit(self, offsets):
        for tp, offset in offsets.items():
            self.commits.append((tp.partition, offset))
            self.committed[tp] = offset


def _wire(monkeypatch, consumer, producer=None):
    async def stop():
        pass

    consumer.stop = stop
    monkeypatch.setattr(event_log, "_get_producer", AsyncMock(return_value=producer or AsyncMock()))
    monkeypatch.setattr(event_log, "AIOKafkaConsumer", lambda *a, **k: consumer)
    monkeypatch.setattr(event_log.asyncio, "sleep", AsyncMock())


def _log(*partitions):
    """partitions: lists of ids; returns ({tp: messages}, [tp, ...])."""
    log, tps = {}, []
    for number, ids in enumerate(partitions):
        tp = _FakeTopicPartition(number)
        tps.append(tp)
        log[tp] = [_FakeMessage({"id": i, "source_type": "GMAIL_MESSAGE"}, offset=n) for n, i in enumerate(ids)]
    return log, tps


async def test_a_transient_failure_is_retried_before_any_later_offset_is_processed(monkeypatch):
    stop = asyncio.Event()
    log, [tp] = _log([10, 11, 12])
    consumer = _PositionConsumer(log, stop)
    _wire(monkeypatch, consumer)
    seen = []
    failed_once = {"done": False}

    async def process(payload):
        seen.append(payload["id"])
        if payload["id"] == 10 and not failed_once["done"]:
            failed_once["done"] = True
            raise RuntimeError("transient")

    await asyncio.wait_for(event_log.run_kafka_consumer_loop("t", "c", process, stop=stop), 5)
    assert seen == [10, 10, 11, 12]                   # 10 again BEFORE 11 and 12
    assert consumer.commits == [(0, 1), (0, 2), (0, 3)]
    assert consumer.seeks == [(0, 0)] and consumer.committed[tp] == 3


async def test_a_message_that_always_fails_is_dead_lettered_after_five_attempts_and_the_next_one_still_runs(monkeypatch):
    stop = asyncio.Event()
    log, [tp] = _log([10, 11])
    consumer = _PositionConsumer(log, stop)
    producer = AsyncMock()
    _wire(monkeypatch, consumer, producer)
    seen = []

    async def process(payload):
        seen.append(payload["id"])
        if payload["id"] == 10:
            raise RuntimeError("poison")

    await asyncio.wait_for(event_log.run_kafka_consumer_loop("t", "c", process, stop=stop), 5)
    assert seen == [10] * 5 + [11]
    producer.send_and_wait.assert_awaited_once()
    assert json.loads(producer.send_and_wait.await_args.kwargs["value"])["event"]["id"] == 10
    assert consumer.commits == [(0, 1), (0, 2)]       # 10 only committed once it reached the DLQ


async def test_nothing_after_a_failed_message_is_committed_while_the_dlq_is_unreachable(monkeypatch):
    stop = asyncio.Event()
    log, [tp] = _log([10, 11])
    consumer = _PositionConsumer(log, stop)
    producer = AsyncMock()
    producer.send_and_wait.side_effect = RuntimeError("broker unreachable")
    _wire(monkeypatch, consumer, producer)
    seen = []

    async def process(payload):
        seen.append(payload["id"])
        if len(seen) > 12:
            stop.set()
        if payload["id"] == 10:
            raise RuntimeError("poison")

    await asyncio.wait_for(event_log.run_kafka_consumer_loop("t", "c", process, max_attempts=1, stop=stop), 5)
    assert consumer.commits == [] and 11 not in seen
    assert len(consumer.seeks) >= 2                   # rewound each time, not skipped


async def test_a_failure_on_one_partition_does_not_hold_up_another(monkeypatch):
    stop = asyncio.Event()
    log, [tp0, tp1] = _log([10, 11], [20, 21])
    consumer = _PositionConsumer(log, stop)
    _wire(monkeypatch, consumer)
    seen = []
    failed_once = {"done": False}

    async def process(payload):
        seen.append(payload["id"])
        if payload["id"] == 10 and not failed_once["done"]:
            failed_once["done"] = True
            raise RuntimeError("transient")

    await asyncio.wait_for(event_log.run_kafka_consumer_loop("t", "c", process, stop=stop), 5)
    assert seen.index(20) < seen.index(11) or seen.index(21) < seen.index(11)      # partition 1 kept moving
    assert seen.count(10) == 2 and seen.index(11) > seen.index(10, seen.index(10) + 1)    # 11 only after 10 succeeded
    assert consumer.committed == {tp0: 2, tp1: 2}


async def test_messages_of_other_source_types_still_commit_forward_without_processing(monkeypatch):
    stop = asyncio.Event()
    tp = _FakeTopicPartition(0)
    log = {tp: [_FakeMessage({"id": 1, "source_type": "CALENDAR_EVENT"}, offset=0),
                _FakeMessage({"id": 2, "source_type": "GMAIL_MESSAGE"}, offset=1)]}
    consumer = _PositionConsumer(log, stop)
    _wire(monkeypatch, consumer)
    seen = []

    async def process(payload):
        seen.append(payload["id"])

    await asyncio.wait_for(event_log.run_kafka_consumer_loop("t", "c", process, source_types=["GMAIL_MESSAGE"], stop=stop), 5)
    assert seen == [2] and consumer.commits == [(0, 1), (0, 2)]


async def test_an_undecodable_message_is_dead_lettered_without_its_bytes_and_the_next_one_still_runs(monkeypatch):
    stop = asyncio.Event()
    tp = _FakeTopicPartition(0)
    bad = _FakeMessage({}, offset=0)
    bad.value = b"From: someone@example.com not json"
    log = {tp: [bad, _FakeMessage({"id": 2, "source_type": "GMAIL_MESSAGE"}, offset=1)]}
    consumer = _PositionConsumer(log, stop)
    producer = AsyncMock()
    _wire(monkeypatch, consumer, producer)
    seen = []

    async def process(payload):
        seen.append(payload["id"])

    await asyncio.wait_for(event_log.run_kafka_consumer_loop("t", "c", process, stop=stop), 5)
    assert seen == [2] and consumer.commits == [(0, 1), (0, 2)]
    dead = json.loads(producer.send_and_wait.await_args_list[0].kwargs["value"])
    assert dead["offset"] == 0 and "someone@example.com" not in json.dumps(dead)
