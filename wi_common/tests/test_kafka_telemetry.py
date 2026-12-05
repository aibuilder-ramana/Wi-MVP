"""Kafka consumer telemetry: one CONSUMER span per message that continues
the producer's trace, an outcome counter, and consumer lag."""
import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

from opentelemetry import propagate, trace
from opentelemetry.trace import SpanKind, StatusCode

from llm_gateway.telemetry import testing
from wi_common.events import log as event_log


class _Message:
    def __init__(self, value: dict, offset: int = 0, headers: tuple = ()):
        self.value = json.dumps(value).encode("utf-8")
        self.key, self.offset, self.headers = b"k", offset, headers


class _TopicPartition:
    def __init__(self, topic: str = "ingestion-events", partition: int = 0):
        self.topic, self.partition = topic, partition


def _run(monkeypatch, messages, process_fn, *, highwater: int | None = None):
    stop = asyncio.Event()
    tp = _TopicPartition()
    done = {"sent": False}

    async def getmany(timeout_ms=1000):
        if done["sent"]:
            stop.set()
            return {}
        done["sent"] = True
        return {tp: messages}

    consumer = MagicMock()
    consumer.start, consumer.stop, consumer.commit = AsyncMock(), AsyncMock(), AsyncMock()
    consumer.getmany = getmany
    consumer.assignment = MagicMock(return_value={tp})
    consumer.highwater = MagicMock(return_value=highwater)
    consumer.position = AsyncMock(return_value=len(messages))
    monkeypatch.setattr(event_log, "_get_producer", AsyncMock(return_value=AsyncMock()))
    monkeypatch.setattr(event_log, "AIOKafkaConsumer", lambda *a, **k: consumer)
    monkeypatch.setattr(event_log.asyncio, "sleep", AsyncMock())
    return event_log.run_kafka_consumer_loop("ingestion-events", "test-consumer", process_fn, stop=stop, max_attempts=1)


async def test_each_message_gets_a_consumer_span_continuing_the_producers_trace(monkeypatch):
    spans = testing.span_exporter()
    tracer = trace.get_tracer("test")
    with tracer.start_as_current_span("request") as producer_span:
        carrier: dict[str, str] = {}
        propagate.inject(carrier)
    headers = tuple((k, v.encode()) for k, v in carrier.items())
    user_id = "33333333-3333-3333-3333-333333333333"

    await _run(monkeypatch, [_Message({"id": 1, "user_id": user_id}, headers=headers)], AsyncMock())

    (span,) = [s for s in spans.get_finished_spans() if s.name == "process ingestion-events"]
    assert span.kind == SpanKind.CONSUMER
    assert span.context.trace_id == producer_span.get_span_context().trace_id
    assert span.parent is not None and span.parent.span_id == producer_span.get_span_context().span_id
    attributes = dict(span.attributes or {})
    assert attributes["messaging.consumer.group.name"] == "test-consumer"
    assert attributes["wi.kafka.outcome"] == "processed" and attributes["wi.user_id"] == user_id


async def test_outcomes_are_counted_and_a_failure_marks_the_span(monkeypatch):
    testing.start_metrics()
    spans = testing.span_exporter()
    before = {o: testing.metric_value("wi.kafka.consumed", consumer="test-consumer", outcome=o)
              for o in ("processed", "dead_lettered", "undecodable")}

    async def process(payload):
        if payload["id"] == 2:
            raise RuntimeError("boom")

    bad = _Message({"id": 3}, offset=2)
    bad.value = b"not json"
    await _run(monkeypatch, [_Message({"id": 1}), _Message({"id": 2}, offset=1), bad], process)

    after = {o: testing.metric_value("wi.kafka.consumed", consumer="test-consumer", outcome=o) for o in before}
    assert {o: after[o] - before[o] for o in before} == {"processed": 1, "dead_lettered": 1, "undecodable": 1}
    failed = [s for s in spans.get_finished_spans() if dict(s.attributes or {}).get("wi.kafka.outcome") == "dead_lettered"]
    assert failed and failed[0].status.status_code == StatusCode.ERROR


async def test_consumer_lag_is_the_high_water_mark_minus_the_position(monkeypatch):
    testing.start_metrics()
    await _run(monkeypatch, [_Message({"id": 1})], AsyncMock(), highwater=8)
    assert testing.metric_value("wi.kafka.consumer.lag", consumer="test-consumer", topic="ingestion-events") == 7
