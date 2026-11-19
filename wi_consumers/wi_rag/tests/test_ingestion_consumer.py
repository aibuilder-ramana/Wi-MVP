"""wi_rag's ingestion consumer: graphs an email exactly once, and skips
redeliveries, superseded content and unknown documents."""
import uuid
from datetime import UTC, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from wi_rag import ingestion_consumer as consumer


def _event(content_hash="h1", source_type="GMAIL_MESSAGE"):
    return SimpleNamespace(
        id=1, user_id=uuid.uuid4(), source_type=source_type,
        source_id=uuid.uuid4(), content_hash=content_hash,
    )


def _document(content_hash="h1", episode=None, metadata=None):
    return SimpleNamespace(
        id=uuid.uuid4(), content_hash=content_hash, graphiti_episode_uuid=episode,
        doc_metadata=metadata if metadata is not None else {
            "title": "Email: Rent due", "internal_date": "2026-11-01T10:00:00+00:00",
        },
        created_at=datetime(2026, 11, 2, tzinfo=UTC),
    )


@pytest.fixture
def graph(monkeypatch):
    episode = SimpleNamespace(episode=SimpleNamespace(uuid="ep-123"))
    service = SimpleNamespace(add_episode=AsyncMock(return_value=episode))
    monkeypatch.setattr(consumer, "get_graph_service", lambda: service)
    mark = AsyncMock()
    monkeypatch.setattr(consumer, "_mark_graphed", mark)
    return SimpleNamespace(service=service, mark=mark)


def _with_document(monkeypatch, document):
    monkeypatch.setattr(consumer, "_load_document", AsyncMock(return_value=document))


async def test_graphs_a_new_email_and_marks_it(monkeypatch, graph):
    document = _document()
    _with_document(monkeypatch, document)
    event = _event()

    await consumer._handle(event, "From: landlord\n\nRent is due")

    kwargs = graph.service.add_episode.await_args.kwargs
    assert kwargs["user_id"] == event.user_id
    assert kwargs["name"] == "Email: Rent due"
    assert kwargs["episode_body"] == "From: landlord\n\nRent is due"
    # The email TTL purge matches on this exact string.
    assert kwargs["source_description"] == "gmail via Wi ingestion"
    assert kwargs["reference_time"] == datetime(2026, 11, 1, 10, 0, tzinfo=UTC)
    assert kwargs["connector_type"] == "gmail"
    graph.mark.assert_awaited_once_with(document.id, "h1", "ep-123")


async def test_skips_already_graphed_document(monkeypatch, graph):
    _with_document(monkeypatch, _document(episode="ep-old"))
    await consumer._handle(_event(), "body")
    graph.service.add_episode.assert_not_awaited()


async def test_skips_superseded_content(monkeypatch, graph):
    _with_document(monkeypatch, _document(content_hash="h2"))
    await consumer._handle(_event(content_hash="h1"), "body")
    graph.service.add_episode.assert_not_awaited()


async def test_skips_missing_document(monkeypatch, graph):
    _with_document(monkeypatch, None)
    await consumer._handle(_event(), "body")
    graph.service.add_episode.assert_not_awaited()


async def test_ignores_other_source_types(monkeypatch, graph):
    load = AsyncMock()
    monkeypatch.setattr(consumer, "_load_document", load)
    await consumer._handle(_event(source_type="CALENDAR_EVENT"), "body")
    load.assert_not_awaited()
    graph.service.add_episode.assert_not_awaited()


async def test_falls_back_to_created_at_without_internal_date(monkeypatch, graph):
    _with_document(monkeypatch, _document(metadata={}))
    await consumer._handle(_event(), "body")
    kwargs = graph.service.add_episode.await_args.kwargs
    assert kwargs["reference_time"] == datetime(2026, 11, 2, tzinfo=UTC)
    assert kwargs["name"] == "Untitled"


@pytest.mark.asyncio
async def test_the_consumer_does_not_start_when_disabled(monkeypatch):
    from wi_common.config import get_settings

    monkeypatch.setattr(get_settings().feature_flags, "rag_ingestion_consumer_enabled", False)
    started = []

    async def loop(*args, **kwargs):
        started.append(True)

    monkeypatch.setattr(consumer, "run_kafka_consumer_loop", loop)
    await consumer.run()
    assert started == []


async def test_the_consumer_reads_gmail_events_when_enabled(monkeypatch):
    monkeypatch.setattr(consumer, "get_settings",
                        lambda: SimpleNamespace(feature_flags=SimpleNamespace(rag_ingestion_consumer_enabled=True)))
    calls = []

    async def loop(topic, name, handler, source_types, stop):
        calls.append((topic, name, source_types, stop))

    monkeypatch.setattr(consumer, "run_kafka_consumer_loop", loop)
    await consumer.run(stop="stop-event")
    assert calls == [(consumer.INGESTION_EVENTS_TOPIC, "wi_rag", ["GMAIL_MESSAGE"], "stop-event")]


def test_reference_time_handles_naive_and_unparseable_dates():
    naive = _document(metadata={"internal_date": "2026-11-01T10:00:00"})
    assert consumer._reference_time(naive) == datetime(2026, 11, 1, 10, tzinfo=UTC)
    garbage = _document(metadata={"internal_date": "yesterday-ish"})
    garbage.created_at = datetime(2026, 11, 2)   # naive created_at is read as UTC
    assert consumer._reference_time(garbage) == datetime(2026, 11, 2, tzinfo=UTC)
    missing = _document(metadata={})
    missing.created_at = None
    assert abs((consumer._reference_time(missing) - datetime.now(UTC)).total_seconds()) < 5


async def test_blank_content_is_never_graphed(monkeypatch, graph, caplog):
    _with_document(monkeypatch, _document())
    await consumer._handle(_event(), "  \n ")
    graph.service.add_episode.assert_not_awaited()
    assert "empty content" in caplog.text


async def test_the_event_title_wins_over_the_document_title(monkeypatch, graph):
    _with_document(monkeypatch, _document())
    event = _event()
    event.metadata = {"title": "Email: From the event"}
    await consumer._handle(event, "body")
    assert graph.service.add_episode.await_args.kwargs["name"] == "Email: From the event"


# --- topics after graphing ----------------------------------------------------------

@pytest.fixture
def topic_calls(monkeypatch):
    extract = AsyncMock(return_value=[SimpleNamespace(topic="Rent", category="Housing")])
    record = AsyncMock()
    monkeypatch.setattr(consumer, "extract_topics", extract)
    monkeypatch.setattr(consumer, "record_topic_links", record)
    return SimpleNamespace(extract=extract, record=record)


async def test_topics_are_recorded_for_the_graphed_email(monkeypatch, graph, topic_calls):
    connection_id = uuid.uuid4()
    _with_document(monkeypatch, _document(metadata={
        "title": "Rent", "internal_date": "2026-11-01T10:00:00+00:00",
        "connection_id": str(connection_id), "message_id": 12345,
    }))
    event = _event()
    await consumer._handle(event, "Rent is due")
    topic_calls.extract.assert_awaited_once_with(event.user_id, "Rent is due")
    topic_calls.record.assert_awaited_once_with(
        event.user_id, connection_id, "gmail", "12345", datetime(2026, 11, 1, 10, tzinfo=UTC), [("Rent", "Housing")],
    )


async def test_no_topics_means_no_rows(monkeypatch, graph, topic_calls):
    topic_calls.extract.return_value = []
    _with_document(monkeypatch, _document(metadata={"connection_id": str(uuid.uuid4()), "message_id": "m"}))
    await consumer._handle(_event(), "body")
    topic_calls.record.assert_not_awaited()


async def test_documents_without_ids_skip_topics(monkeypatch, graph, topic_calls):
    _with_document(monkeypatch, _document(metadata={"connection_id": str(uuid.uuid4())}))
    await consumer._handle(_event(), "body")
    topic_calls.extract.assert_not_awaited()
    graph.mark.assert_awaited_once()   # the graph write itself still happened


async def test_a_topic_failure_never_fails_the_event(monkeypatch, graph, topic_calls, caplog):
    topic_calls.record.side_effect = RuntimeError("db down")
    _with_document(monkeypatch, _document(metadata={"connection_id": "not-a-uuid", "message_id": "m"}))
    await consumer._handle(_event(), "body")
    assert "topic extraction failed" in caplog.text


# --- IngestionDocument reads/writes (Postgres) --------------------------------------

async def test_documents_are_loaded_and_marked_only_for_the_same_content(pg, monkeypatch):
    from wi_common.db.models import IngestionDocument

    monkeypatch.setattr(consumer, "db_manager", pg)
    user_id = await pg.user()
    document = IngestionDocument(user_id=user_id, source_type="GMAIL_MESSAGE", source_id=uuid.uuid4(),
                                 content_hash="h1", doc_metadata={})
    await pg.add(document)
    event = _event()
    event.source_id = document.source_id

    loaded = await consumer._load_document(event)
    assert loaded.id == document.id

    await consumer._mark_graphed(document.id, "stale-hash", "ep-old")
    assert (await consumer._load_document(event)).graphiti_episode_uuid is None
    await consumer._mark_graphed(document.id, "h1", "ep-1")
    assert (await consumer._load_document(event)).graphiti_episode_uuid == "ep-1"
    await consumer._mark_graphed(uuid.uuid4(), "h1", "ep-x")   # a deleted document is a no-op

    event.source_type = "CALENDAR_EVENT"
    assert await consumer._load_document(event) is None
