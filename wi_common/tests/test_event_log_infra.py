"""The infrastructure edges of wi_common/events/log.py not covered by
test_event_log.py: the producer singleton, publish_json, emit_event's
idempotent insert, background-task crash logging, the relay's first-run
cursor, and the consumer loop's broker-failure recovery. No live Kafka:
AIOKafkaProducer/AIOKafkaConsumer are fakes.
"""
import asyncio
import json
import logging
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.dialects import postgresql

from wi_common.events import log as event_log

pytestmark = pytest.mark.asyncio


class FakeProducer:
    instances: list["FakeProducer"] = []

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.started = 0
        self.sent = []
        FakeProducer.instances.append(self)

    async def start(self):
        await asyncio.sleep(0)  # let concurrent first-callers interleave
        self.started += 1

    async def send_and_wait(self, topic, value, key):
        self.sent.append((topic, value, key))


@pytest.fixture
def fake_producer(monkeypatch):
    FakeProducer.instances = []
    monkeypatch.setattr(event_log, "AIOKafkaProducer", FakeProducer)
    monkeypatch.setattr(event_log, "_producer", None)
    return FakeProducer


# ------------------------------------------------------------------ producer

async def test_the_producer_is_started_once_even_for_concurrent_first_callers(fake_producer):
    producers = await asyncio.gather(*(event_log._get_producer() for _ in range(5)))
    assert len(fake_producer.instances) == 1
    assert all(p is producers[0] for p in producers)
    assert producers[0].started == 1
    assert producers[0].kwargs["acks"] == "all" and producers[0].kwargs["enable_idempotence"] is True


async def test_publish_json_sends_utf8_json_with_the_key(fake_producer):
    await event_log.publish_json("gmail-push-notifications", key="user-1", payload={"historyId": 42, "name": "Zoë"})
    [(topic, value, key)] = fake_producer.instances[0].sent
    assert topic == "gmail-push-notifications"
    assert json.loads(value.decode("utf-8")) == {"historyId": 42, "name": "Zoë"}
    assert key == b"user-1"


async def test_publish_json_failure_is_raised(fake_producer, monkeypatch):
    async def broken(self, topic, value, key):
        raise ConnectionError("broker down")

    monkeypatch.setattr(FakeProducer, "send_and_wait", broken)
    with pytest.raises(ConnectionError):
        await event_log.publish_json("t", key="k", payload={})


# ---------------------------------------------------------------- emit_event

async def test_emit_event_is_an_idempotent_insert():
    session = SimpleNamespace(statements=[])

    async def execute(statement):
        session.statements.append(statement)

    session.execute = execute
    user_id, source_id = uuid.uuid4(), uuid.uuid4()
    await event_log.emit_event(
        session, user_id=user_id, source_type="GMAIL_MESSAGE", source_id=source_id,
        content_hash="h1", content="body", metadata={"subject": "s"},
    )
    [statement] = session.statements
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert sql.startswith("INSERT INTO ingestion_events")
    assert "ON CONFLICT (source_type, source_id, content_hash) DO NOTHING" in sql
    params = statement.compile(dialect=postgresql.dialect()).params
    assert params["user_id"] == user_id and params["content"] == "body" and params["event_metadata"] == {"subject": "s"}


# -------------------------------------------------------- log_task_exception

async def test_a_crashed_background_task_is_logged_critically(caplog):
    async def boom():
        raise RuntimeError("consumer died")

    task = asyncio.create_task(boom())
    with pytest.raises(RuntimeError):
        await task
    with caplog.at_level(logging.CRITICAL, logger=event_log.logger.name):
        event_log.log_task_exception("rag-consumer")(task)
    assert "background task rag-consumer died" in caplog.text


async def test_a_cancelled_or_finished_task_logs_nothing(caplog):
    async def fine():
        return 1

    async def forever():
        await asyncio.Event().wait()

    done = asyncio.create_task(fine())
    await done
    cancelled = asyncio.create_task(forever())
    await asyncio.sleep(0)
    cancelled.cancel()
    with pytest.raises(asyncio.CancelledError):
        await cancelled
    with caplog.at_level(logging.DEBUG, logger=event_log.logger.name):
        event_log.log_task_exception("x")(done)
        event_log.log_task_exception("x")(cancelled)
    assert caplog.text == ""


# --------------------------------------------------------------- relay loop

async def test_the_relay_creates_its_cursor_on_first_run(monkeypatch):
    stop = asyncio.Event()
    added = []

    class Session:
        async def get(self, model, key):
            return None

        def add(self, row):
            added.append(row)

        async def flush(self):
            pass

        async def execute(self, statement):
            stop.set()
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))

    class SessionCM:
        async def __aenter__(self):
            return Session()

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(event_log, "_get_producer", AsyncMock())
    monkeypatch.setattr(event_log.db_manager, "session", lambda: SessionCM())
    await asyncio.wait_for(event_log.run_outbox_relay_loop(stop=stop, poll_interval_seconds=0), 5)
    [cursor] = added
    assert cursor.consumer_name == event_log._RELAY_CURSOR_NAME and cursor.last_processed_event_id == 0


async def test_the_relay_waits_out_its_poll_interval_between_passes(monkeypatch):
    stop = asyncio.Event()
    passes = []

    class Session:
        async def get(self, model, key):
            return SimpleNamespace(last_processed_event_id=0)

        async def execute(self, statement):
            passes.append(1)
            if len(passes) == 2:
                stop.set()
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))

    class SessionCM:
        async def __aenter__(self):
            return Session()

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(event_log, "_get_producer", AsyncMock())
    monkeypatch.setattr(event_log.db_manager, "session", lambda: SessionCM())
    await asyncio.wait_for(event_log.run_outbox_relay_loop(stop=stop, poll_interval_seconds=0.01), 5)
    assert len(passes) == 2


# ------------------------------------------------------ consumer: broker loss

class FlakyConsumer:
    """start() fails `start_failures` times; then getmany() fails once and
    finally yields nothing, setting stop."""

    def __init__(self, stop, start_failures=1, getmany_failures=1):
        self.stop_event = stop
        self.start_failures = start_failures
        self.getmany_failures = getmany_failures
        self.starts = self.stops = self.polls = 0

    async def start(self):
        self.starts += 1
        if self.start_failures:
            self.start_failures -= 1
            raise ConnectionError("broker unreachable")

    async def getmany(self, timeout_ms=1000):
        self.polls += 1
        if self.getmany_failures:
            self.getmany_failures -= 1
            raise ConnectionError("broker restarted")
        self.stop_event.set()
        return {}

    async def stop(self):
        self.stops += 1


async def test_the_consumer_reconnects_after_broker_failures(monkeypatch, caplog):
    stop = asyncio.Event()
    consumer = FlakyConsumer(stop)
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr(event_log, "_get_producer", AsyncMock())
    monkeypatch.setattr(event_log, "AIOKafkaConsumer", lambda *a, **k: consumer)
    monkeypatch.setattr(event_log.asyncio, "sleep", fake_sleep)
    with caplog.at_level(logging.ERROR, logger=event_log.logger.name):
        await asyncio.wait_for(event_log.run_kafka_consumer_loop("t", "c", AsyncMock(), stop=stop), 5)

    assert sleeps == [5.0]                    # backed off after the failed connect
    assert consumer.starts == 3               # failed, then two good connects
    assert consumer.stops == 2                # every started consumer is stopped
    assert "failed to connect to broker" in caplog.text
    assert "broker error while receiving" in caplog.text


async def test_an_undecodable_message_that_cannot_be_dead_lettered_is_logged_and_skipped(monkeypatch, caplog):
    class Producer:
        async def send_and_wait(self, *a, **k):
            raise ConnectionError("dlq down")

    tp = SimpleNamespace(partition=0, topic="t")
    message = SimpleNamespace(value=b"[1, 2]", key=b"k", offset=7)
    with caplog.at_level(logging.ERROR, logger=event_log.logger.name):
        await event_log._dead_letter_undecodable(Producer(), "dlq", "c", tp, message, ValueError("not an object"))
    assert "could not dead-letter undecodable message" in caplog.text
