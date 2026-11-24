"""The producer/consumer event system between wi_connectors and its
consumers (wi_nudges, wi_personfinder, wi_rag, ...) - a real Kafka-API-
compatible broker (self-hosted Redpanda), not the Postgres-polling design
this replaces (2026-11-01).

IngestionEvent/emit_event (models in wi_common/db/models/ingestion_event.py)
stay exactly as they were: the same Postgres table, written in the same
transaction as wi_connectors/sync/steps.py's RecordIngestionDocument writes
IngestionDocument. This is NOT "still using Postgres instead of Kafka" -
it's the standard fix for the dual-write problem (an app cannot atomically
write to Postgres and Kafka in one operation). Without it, a crash between
the Postgres commit and a Kafka publish would silently and permanently
lose that event for any document whose content never changes again (see
PersistSourceRow's already-graphed/unchanged short-circuit - nothing would
ever re-trigger the publish). IngestionEvent is the durable outbox;
run_outbox_relay_loop below is the one thing that drains it into Kafka.

What moves fully onto Kafka, with no Postgres remnant: IngestionEventCursor
(-> Kafka consumer-group offsets, one real group per consumer) and
IngestionEventFailure (-> the ingestion-events-dlq topic) are both now
dead code, kept only through the cutover window (see run_consumer_loop's
own docstring) - not used by any producer or consumer any more.

Email content travels INSIDE the event (payload "content" and "metadata"),
never through any store: the outbox row holds it only until the relay
has published it, then the relay sets those columns to NULL. Kafka is the
only place it waits for consumers, for at most the topic's retention.

Topics (created explicitly, not auto-create - see scripts/create_kafka_topics.sh):
  ingestion-events: 3 partitions, keyed by user_id, 1-hour retention
    (10-minute segments, so every email is gone within 2 hours) - the
    consumers' whole window to read an email before it is gone. A consumer
    down for longer than that misses those emails.
  gmail-push-notifications: 1 partition - wi_connectors's Pub/Sub webhook
    durability fix (main.py), unrelated to IngestionEvent/the relay loop.
  ingestion-events-dlq: 1 partition, unbounded retention. Holds event ids
    and the error only, never content (see _without_content).
"""
import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, NotRequired, Optional, Protocol, Sequence, TypedDict
from uuid import UUID

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from opentelemetry import propagate, trace
from opentelemetry.metrics import CallbackOptions, Observation
from opentelemetry.trace import SpanKind, Status, StatusCode
from sqlalchemy import func, null, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.config import get_settings
from wi_common.db.models import IngestionEvent, IngestionEventCursor, IngestionEventFailure
from wi_common.db.session import db_manager
from wi_common.telemetry import get_meter, get_tracer

logger = logging.getLogger("wi_common.events.log")

# --- telemetry ----------------------------------------------------------------
# One CONSUMER span per message, continuing the producer's trace (W3C trace
# context in the Kafka headers, set by the aiokafka instrumentation). Labels
# are bounded: consumer and topic are code-defined, outcome is one of
# _OUTCOMES, partition is the topic's small fixed set.
_tracer = get_tracer("wi.kafka")
_meter = get_meter("wi.kafka")
_OUTCOMES = ("processed", "skipped", "retried", "dead_lettered", "undecodable")
_consumed = _meter.create_counter("wi.kafka.consumed", unit="{message}", description="Messages handled, by outcome")
_process_duration = _meter.create_histogram(
    "wi.kafka.process.duration", unit="s", description="Time to handle one message, by outcome",
)
_lag: dict[tuple[str, str, int], int] = {}


def _observe_lag(_options: CallbackOptions) -> Iterable[Observation]:
    for (consumer, topic, partition), lag in list(_lag.items()):
        yield Observation(lag, {"consumer": consumer, "topic": topic, "partition": partition})


_meter.create_observable_gauge(
    "wi.kafka.consumer.lag", callbacks=[_observe_lag], unit="{message}",
    description="Messages on the partition not yet handled by this consumer",
)

DEFAULT_BATCH_SIZE = 200
DEFAULT_POLL_INTERVAL_SECONDS = 30.0
DEFAULT_MAX_ATTEMPTS = 5

INGESTION_EVENTS_TOPIC = "ingestion-events"
DLQ_TOPIC = "ingestion-events-dlq"
_RELAY_CURSOR_NAME = "__kafka_relay__"

# run_kafka_consumer_loop's process_fn takes the raw decoded JSON payload
# (a dict) - deliberately not IngestionEvent-shaped, since not every topic
# carries that shape (gmail-push-notifications' payload is just
# {user_id, history_id, received_at}, no content/source_type at all).
# with_content below layers the IngestionEvent-specific shape on top,
# for the topics that actually need it.
ProcessFn = Callable[[dict[str, Any]], Awaitable[None]]
# What the three ingestion_consumer.py packages actually implement: given
# a reconstructed event and its content (taken from the Kafka message), do
# whatever that package does with it. Kept attribute-style (event.id, not
# event["id"]) to match their existing, unchanged _handle signatures.
ContentHandler = Callable[["ConsumedEvent", str], Awaitable[None]]


class IngestionEventMessage(TypedDict):
    """The JSON body of one ingestion-events message (see _event_to_json).
    content and metadata are absent only on events published before
    content moved into the message."""

    id: int
    user_id: str
    source_type: str
    source_id: str
    content_hash: str
    created_at: str
    content: NotRequired[str]
    metadata: NotRequired[dict[str, Any]]


class _TopicPartition(Protocol):
    """The part of aiokafka's TopicPartition read here (aiokafka has no
    type information of its own)."""

    @property
    def partition(self) -> int: ...


class _ConsumerRecord(Protocol):
    """The part of aiokafka's ConsumerRecord read here."""

    @property
    def offset(self) -> int: ...

    @property
    def key(self) -> bytes | None: ...

    @property
    def value(self) -> bytes: ...


class ConsumedEvent:
    """Reconstructs just enough of IngestionEvent's shape from a Kafka
    message's JSON body for a ContentHandler to use - consumers never got
    a real ORM row anyway (the whole point of decoupling them from
    Postgres), only ever read these same fields off it.
    """
    def __init__(self, payload: dict[str, Any]):
        self.id: int = payload["id"]
        self.user_id = UUID(payload["user_id"])
        self.source_type: str = payload["source_type"]
        self.source_id = UUID(payload["source_id"])
        self.content_hash: str = payload["content_hash"]
        # The item's metadata (sender, recipients, subject, labels, ...),
        # carried only in the event; the IngestionDocument keeps just ids.
        self.metadata: dict[str, Any] = payload.get("metadata") or {}


def _without_content(payload: dict[str, Any]) -> dict[str, Any]:
    """The payload safe to log or dead-letter: everything except the
    email's text and metadata."""
    return {key: value for key, value in payload.items() if key not in ("content", "metadata")}


def with_content(handler: ContentHandler) -> ProcessFn:
    """Wraps a consumer's handler(event, content) into the process_fn
    shape run_kafka_consumer_loop expects - every ingestion-events
    consumer passes its handler through this, so the IngestionEvent
    reconstruction happens in exactly one place.
    """
    async def process_fn(payload: dict[str, Any]) -> None:
        event = ConsumedEvent(payload)
        if payload.get("content") is None:
            # Only events published before content moved into the message
            # lack it; their content was in S3, which no longer exists.
            logger.warning("event has no content, skipping event_id=%s", payload.get("id"))
            return
        await handler(event, payload["content"])

    return process_fn


def log_task_exception(name: str) -> Callable[[asyncio.Task[object]], None]:
    """Attach via task.add_done_callback(...) to every background
    consumer/relay task - without this, an exception raised while a
    fire-and-forget asyncio.create_task'd task is running (not yet
    awaited) is completely silent: it surfaces only when something later
    awaits the task (e.g. at shutdown), or not at all. Confirmed live gap
    in wi_super_root/agent/server.py's lifespan before this existed.
    """
    def _cb(task: asyncio.Task[object]) -> None:
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.critical("background task %s died: %r", name, exc, exc_info=exc)
    return _cb


def _event_to_json(event: IngestionEvent) -> bytes:
    payload: IngestionEventMessage = {
        "id": event.id,
        "user_id": str(event.user_id),
        "source_type": event.source_type,
        "source_id": str(event.source_id),
        "content_hash": event.content_hash,
        "created_at": event.created_at.isoformat(),
    }
    if event.content is not None:
        payload["content"] = event.content
        payload["metadata"] = event.event_metadata or {}
    return json.dumps(payload).encode("utf-8")


_producer: AIOKafkaProducer | None = None
_producer_lock = asyncio.Lock()


async def _get_producer() -> AIOKafkaProducer:
    """Lazy singleton, guarded by a lock - concurrent first-callers are a
    real scenario here (multiple sync pipeline steps running concurrently
    across different users), and AIOKafkaProducer.start() is not safe to
    call twice concurrently.
    """
    global _producer
    if _producer is not None:
        return _producer
    async with _producer_lock:
        if _producer is None:
            producer = AIOKafkaProducer(
                bootstrap_servers=get_settings().kafka.bootstrap_servers,
                acks="all",
                enable_idempotence=True,
            )
            await producer.start()
            _producer = producer
        return _producer


async def publish_json(topic: str, *, key: str, payload: dict[str, Any]) -> None:
    """Publishes an arbitrary JSON payload to any topic, confirmed
    (send_and_wait) before returning - used by callers outside the
    IngestionEvent/ingestion-events flow, e.g. wi_connectors's Pub/Sub
    webhook publishing to gmail-push-notifications. Raises on failure
    (never swallows it) - the caller decides what "the publish failed"
    means for its own durability story (the webhook, for one, must NOT
    ack Pub/Sub if this raises).
    """
    producer = await _get_producer()
    await producer.send_and_wait(topic, value=json.dumps(payload).encode("utf-8"), key=key.encode("utf-8"))


async def emit_event(  # noqa: PLR0913 - keyword-only row columns, passed by name by every connector
    session: AsyncSession,
    *,
    user_id: UUID,
    source_type: str,
    source_id: UUID,
    content_hash: str,
    content: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Idempotent: ON CONFLICT DO NOTHING on (source_type, source_id,
    content_hash) - a retry of the same already-committed content never
    produces a second event. Call this in the same session/transaction as
    the write it's describing, not a separate one - either both commit or
    neither does. content/metadata ride along only until the relay has
    published this row (see run_outbox_relay_loop).
    """
    stmt = (
        pg_insert(IngestionEvent)
        .values(
            user_id=user_id,
            source_type=source_type,
            source_id=source_id,
            content_hash=content_hash,
            content=content,
            event_metadata=metadata,
        )
        .on_conflict_do_nothing(index_elements=["source_type", "source_id", "content_hash"])
    )
    await session.execute(stmt)


_RELAY_MAX_BACKOFF_SECONDS = 60.0


async def _relay_once(producer: AIOKafkaProducer) -> None:
    """One relay pass: publishes the next batch of outbox rows in id order
    and moves the cursor after each acked send."""
    async with db_manager.session() as session:
        cursor_row = await session.get(IngestionEventCursor, _RELAY_CURSOR_NAME)
        if cursor_row is None:
            cursor_row = IngestionEventCursor(consumer_name=_RELAY_CURSOR_NAME, last_processed_event_id=0)
            session.add(cursor_row)
            await session.flush()
        cursor = cursor_row.last_processed_event_id

        result = await session.execute(
            select(IngestionEvent)
            .where(IngestionEvent.id > cursor)
            .order_by(IngestionEvent.id)
            .limit(DEFAULT_BATCH_SIZE)
        )
        window = result.scalars().all()

        for event in window:
            await producer.send_and_wait(
                INGESTION_EVENTS_TOPIC, value=_event_to_json(event), key=str(event.user_id).encode("utf-8"),
            )
            cursor_row.last_processed_event_id = event.id
            if event.content is not None or event.event_metadata is not None:
                # Published and acked: Kafka now holds the only copy.
                await session.execute(
                    update(IngestionEvent).where(IngestionEvent.id == event.id)
                    # null(), not None: None on a JSONB column writes the
                    # JSON literal null instead of clearing it.
                    .values(content=None, event_metadata=null())
                    .execution_options(synchronize_session=False)
                )
            await session.flush()



async def run_outbox_relay_loop(
    *, stop: asyncio.Event | None = None, poll_interval_seconds: float = 5.0,
) -> None:
    """Drains IngestionEvent rows into the ingestion-events Kafka topic,
    in id order, advancing a single fixed-name relay cursor only after a
    confirmed broker ack (send_and_wait) - a crash at any point just means
    those rows get republished on the next pass (at-least-once into
    Kafka), never silently lost. One instance only: if wi_connectors ever
    runs >1 replica, guard with a Postgres advisory lock (not needed at
    today's scale - double-publish is otherwise tolerable since every
    downstream consumer is already idempotent/at-least-once).

    Started only in wi_connectors's own lifespan - this is the producer
    side, not something any consumer package runs.
    """
    failures = 0
    while stop is None or not stop.is_set():
        try:
            await _relay_once(await _get_producer())
            failures = 0
            delay = poll_interval_seconds
        except Exception:
            # A dropped database connection (Postgres restarting) or Kafka
            # being briefly unreachable must never end the relay for good:
            # unsent rows stay in the outbox and the cursor only moves after
            # an ack, so trying again later loses and duplicates nothing new.
            failures += 1
            delay = min(poll_interval_seconds * 2 ** min(failures, 4), _RELAY_MAX_BACKOFF_SECONDS)
            logger.error("outbox relay pass failed; retrying in %.0fs", delay, exc_info=True,
                         extra={"consecutive_failures": failures})
        if stop is None:
            await asyncio.sleep(delay)
        else:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=delay)


@dataclass
class _ConsumerRun:
    """What one run_kafka_consumer_loop call passes to each step: where to
    dead-letter, how many attempts a message gets, which source types it
    reads, the per-message attempt counts (keyed (partition, offset)), and
    the currently connected consumer."""
    producer: AIOKafkaProducer
    consumer_name: str
    process_fn: ProcessFn
    dlq_topic: str
    max_attempts: int
    source_type_set: set[str] | None
    attempt_counts: dict[tuple[int, int], int] = field(default_factory=dict)
    consumer: AIOKafkaConsumer | None = None

    def connected(self) -> AIOKafkaConsumer:
        """The consumer run_kafka_consumer_loop connected before any step runs."""
        if self.consumer is None:
            raise RuntimeError(f"consumer={self.consumer_name} used before it connected")
        return self.consumer


async def _dead_letter_undecodable(  # noqa: PLR0913 - tests call this exact signature
    producer: AIOKafkaProducer, dlq_topic: str, consumer_name: str,
    tp: _TopicPartition, message: _ConsumerRecord, exc: Exception,
) -> None:
    record: dict[str, object] = {
        "error": f"undecodable: {exc!r}", "consumer": consumer_name,
        "topic": getattr(tp, "topic", None), "partition": tp.partition, "offset": message.offset,
    }
    logger.critical("consumer=%s dead-lettering undecodable message %s", consumer_name, record)
    try:
        await producer.send_and_wait(dlq_topic, value=json.dumps(record).encode("utf-8"), key=message.key)
    except Exception:
        logger.exception("consumer=%s could not dead-letter undecodable message", consumer_name)


async def _connect(topic: str, consumer_name: str) -> AIOKafkaConsumer | None:
    """A started consumer for `topic`, or None (after logging) when the broker is unreachable."""
    try:
        consumer = AIOKafkaConsumer(
            topic,
            bootstrap_servers=get_settings().kafka.bootstrap_servers,
            group_id=consumer_name,
            enable_auto_commit=False,
        )
        await consumer.start()
    except Exception:
        logger.exception("consumer=%s failed to connect to broker, retrying", consumer_name)
        return None
    return consumer


async def _retry_or_dead_letter(
    run: _ConsumerRun, tp: _TopicPartition, message: _ConsumerRecord, safe: dict[str, Any], exc: Exception,
) -> bool:
    """After a failed process_fn: rewind to retry, or dead-letter and commit
    forward. Returns False when the partition must stop here for this batch."""
    consumer, consumer_name, max_attempts = run.connected(), run.consumer_name, run.max_attempts
    msg_key = (tp.partition, message.offset)
    attempts = run.attempt_counts.get(msg_key, 0) + 1
    run.attempt_counts[msg_key] = attempts
    if attempts < max_attempts:
        logger.warning(
            "consumer=%s payload=%s failed (attempt %d/%d), will retry: %r",
            consumer_name, safe, attempts, max_attempts, exc, exc_info=exc,
        )
        await asyncio.sleep(min(2 ** attempts, 30))
        consumer.seek(tp, message.offset)
        return False
    try:
        await run.producer.send_and_wait(
            run.dlq_topic,
            value=json.dumps({"error": repr(exc), "event": safe}).encode("utf-8"),
            key=message.key,
        )
    except Exception:
        logger.exception(
            "consumer=%s payload=%s failed to DLQ after %d attempts - "
            "not committing, will retry",
            consumer_name, safe, attempts,
        )
        consumer.seek(tp, message.offset)
        return False
    logger.critical(
        "consumer=%s dead-lettering payload=%s after %d attempts: %r",
        consumer_name, safe, attempts, exc, exc_info=exc,
    )
    run.attempt_counts.pop(msg_key, None)
    await consumer.commit({tp: message.offset + 1})
    return True


def _trace_context(message: _ConsumerRecord) -> Any:
    """The producer's trace context from the message headers (none for a
    message produced without one)."""
    headers = getattr(message, "headers", None) or ()
    carrier = {key: value.decode("utf-8", "replace") for key, value in headers if isinstance(value, bytes)}
    return propagate.extract(carrier)


async def _handle_message(run: _ConsumerRun, tp: _TopicPartition, message: _ConsumerRecord) -> bool:
    """Decodes, filters and processes one message, committing past it when
    done with it. Returns False when the rest of this partition's batch must
    wait. Traced and counted by outcome."""
    topic = str(getattr(tp, "topic", "") or "")
    started = time.monotonic()
    with _tracer.start_as_current_span(
        f"process {topic}", context=_trace_context(message), kind=SpanKind.CONSUMER,
    ) as span:
        span.set_attribute("messaging.system", "kafka")
        span.set_attribute("messaging.operation.type", "process")
        span.set_attribute("messaging.destination.name", topic)
        span.set_attribute("messaging.consumer.group.name", run.consumer_name)
        span.set_attribute("messaging.destination.partition.id", str(tp.partition))
        span.set_attribute("messaging.kafka.offset", message.offset)
        carry_on, outcome = await _handle_decoded(run, tp, message)
        span.set_attribute("wi.kafka.outcome", outcome)
        if outcome in ("retried", "dead_lettered", "undecodable"):
            span.set_status(Status(StatusCode.ERROR, outcome))
    labels = {"consumer": run.consumer_name, "topic": topic, "outcome": outcome}
    _consumed.add(1, labels)
    _process_duration.record(time.monotonic() - started, labels)
    return carry_on


async def _handle_decoded(run: _ConsumerRun, tp: _TopicPartition, message: _ConsumerRecord) -> tuple[bool, str]:
    """_handle_message's work: (carry on with this partition's batch, outcome)."""
    consumer = run.connected()
    try:
        payload = json.loads(message.value)
        if not isinstance(payload, dict):
            raise ValueError("payload is not a JSON object")
    except ValueError as exc:
        # A message that can never be processed: dead-letter
        # where it was (never its bytes - they may hold
        # email content) and move on, instead of crashing
        # this consumer on every restart.
        await _dead_letter_undecodable(run.producer, run.dlq_topic, run.consumer_name, tp, message, exc)
        await consumer.commit({tp: message.offset + 1})
        return True, "undecodable"
    safe = _without_content(payload)
    user_id = payload.get("user_id")
    if user_id:
        trace.get_current_span().set_attribute("wi.user_id", str(user_id))

    if run.source_type_set is not None and payload.get("source_type") not in run.source_type_set:
        await consumer.commit({tp: message.offset + 1})
        return True, "skipped"

    try:
        await run.process_fn(payload)
        run.attempt_counts.pop((tp.partition, message.offset), None)
        await consumer.commit({tp: message.offset + 1})
    except Exception as exc:  # noqa: BLE001 - _retry_or_dead_letter logs it with exc_info
        trace.get_current_span().record_exception(exc)
        dead_lettered = await _retry_or_dead_letter(run, tp, message, safe, exc)
        return dead_lettered, "dead_lettered" if dead_lettered else "retried"
    return True, "processed"


async def _receive(run: _ConsumerRun, stop: asyncio.Event | None) -> None:
    """Polls and handles batches until `stop` is set or the broker connection fails."""
    consumer = run.connected()
    while stop is None or not stop.is_set():
        try:
            batches = await consumer.getmany(timeout_ms=1000)
        except Exception:
            logger.exception("consumer=%s broker error while receiving, reconnecting", run.consumer_name)
            return

        for tp, messages in batches.items():
            for message in messages:
                if not await _handle_message(run, tp, message):
                    break
        await _record_lag(run, consumer)


async def _record_lag(run: _ConsumerRun, consumer: AIOKafkaConsumer) -> None:
    """Per assigned partition: the broker's high-water mark (known from the
    last fetch, no extra request) minus this consumer's position. Never
    allowed to disturb consumption."""
    try:
        for tp in consumer.assignment():
            highwater = consumer.highwater(tp)
            if highwater is None:
                continue
            position = await consumer.position(tp)
            _lag[(run.consumer_name, tp.topic, tp.partition)] = max(highwater - position, 0)
    except Exception:
        logger.debug("consumer=%s could not read its lag", run.consumer_name, exc_info=True)


async def run_kafka_consumer_loop(  # noqa: PLR0913 - public API; options are keyword-only and every consumer passes them by name
    topic: str,
    consumer_name: str,
    process_fn: ProcessFn,
    *,
    source_types: Sequence[str] | None = None,
    dlq_topic: str = DLQ_TOPIC,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    stop: asyncio.Event | None = None,
) -> None:
    """Runs forever - start as a background task alongside whatever else
    that service's process is already doing, gated by that consumer's own
    feature flag at the call site (see wi_common.config.FeatureFlags).

    If source_types is given, a non-matching message is committed forward
    immediately, before with_content/process_fn ever runs - never fetch
    content for an event type this consumer doesn't care about (mirrors
    the old Postgres poller's query-level filter).

    Per-message retry: below max_attempts, back off, REWIND the partition
    to the failed offset (consumer.seek) and retry without committing -
    getmany() has already advanced the in-memory position past the whole
    batch, so without the seek the next poll would hand over the messages
    AFTER the failed one and a later commit would silently skip it. No
    later offset on that partition is processed until the failed one
    succeeds or is dead-lettered. At
    max_attempts, publish to dlq_topic and only commit forward once THAT
    publish itself succeeds - retried on its own failure, so a DLQ-publish
    hiccup never forces a commit that would silently drop a message that
    didn't actually reach the DLQ.

    The outer receive loop also catches broker-connectivity errors
    specifically (distinct from per-message processing failures, which
    have their own retry/DLQ path above) and backs off/resumes - a
    transient Redpanda restart shouldn't permanently kill a consumer.
    """
    run = _ConsumerRun(
        producer=await _get_producer(), consumer_name=consumer_name, process_fn=process_fn, dlq_topic=dlq_topic,
        max_attempts=max_attempts, source_type_set=set(source_types) if source_types is not None else None,
    )

    while stop is None or not stop.is_set():
        consumer = await _connect(topic, consumer_name)
        if consumer is None:
            await asyncio.sleep(5.0)
            continue
        run.consumer = consumer
        try:
            await _receive(run, stop)
        finally:
            await consumer.stop()
