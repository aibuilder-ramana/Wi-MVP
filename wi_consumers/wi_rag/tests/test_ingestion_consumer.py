"""wi_rag's ingestion consumer: graphs an email exactly once, and skips
redeliveries, superseded content and unknown documents."""
import uuid
from datetime import datetime, timezone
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
        created_at=datetime(2026, 11, 2, tzinfo=timezone.utc),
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
    assert kwargs["reference_time"] == datetime(2026, 11, 1, 10, 0, tzinfo=timezone.utc)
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
    assert kwargs["reference_time"] == datetime(2026, 11, 2, tzinfo=timezone.utc)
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
