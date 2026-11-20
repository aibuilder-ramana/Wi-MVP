"""core/ingest.py's ingest_item and core/sources.py - one item end to end,
with the database and Kafka faked."""
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from wi_connectors.core import ingest, sources
from wi_connectors.core.ingest import hash_content

_CONTENT = "From: a@example.test\n\nPay by Friday"


class _SessionCM:
    async def __aenter__(self):
        return SimpleNamespace()

    async def __aexit__(self, *_args):
        return False


class _Processor:
    async def process(self, raw_item, *, user_id):
        return {"content": _CONTENT, "title": "Invoice", "metadata": {"sender": "example.test", "message_id": raw_item["id"]}}


@pytest.fixture
def fakes(monkeypatch):
    source_id = uuid.uuid4()
    when = datetime(2026, 11, 1, tzinfo=UTC)
    monkeypatch.setattr(sources, "_SOURCES", {})
    sources.register(sources.Source("fake", SimpleNamespace(REQUIRED_SCOPES=["scope.fake"]), _Processor(), lambda _c, _r: (source_id, when)))

    upsert = AsyncMock(side_effect=lambda _s, _u, _n, sid, doc_id, h, _m: SimpleNamespace(
        id=doc_id, source_type="GMAIL_MESSAGE", source_id=sid, content_hash=h,
    ))
    fake = SimpleNamespace(
        source_id=source_id, when=when, upsert=upsert, emit=AsyncMock(),
        existing=AsyncMock(return_value=None), earliest=AsyncMock(),
    )
    monkeypatch.setattr(ingest.db_manager, "session", lambda: _SessionCM())
    monkeypatch.setattr(ingest.persistence, "get_ingestion_document", fake.existing)
    monkeypatch.setattr(ingest.persistence, "upsert_ingestion_document", upsert)
    monkeypatch.setattr(ingest.persistence, "update_earliest_reference_time", fake.earliest)
    monkeypatch.setattr(ingest, "emit_ingestion_event", fake.emit)
    return fake


async def test_a_new_item_records_ids_only_and_sends_the_text_in_the_event(fakes):
    connection_id = uuid.uuid4()
    result = await ingest.ingest_item(uuid.uuid4(), connection_id, "fake", {"id": "m1"})

    assert result["status"] == "ingested" and result["is_new"] is True and result["title"] == "Invoice"
    # The row keeps ids only; sender and title travel in the event.
    assert fakes.upsert.await_args.args[-1] == {"connection_id": str(connection_id), "message_id": "m1"}
    sent = fakes.emit.await_args.kwargs
    assert sent["content"] == _CONTENT
    assert sent["metadata"] == {"sender": "example.test", "message_id": "m1", "title": "Invoice", "connection_id": str(connection_id)}
    assert sent["source_id"] == fakes.source_id
    fakes.earliest.assert_awaited_once()


async def test_an_item_already_recorded_with_the_same_content_is_skipped(fakes):
    fakes.existing.return_value = SimpleNamespace(id=uuid.uuid4(), content_hash=hash_content(_CONTENT))
    result = await ingest.ingest_item(uuid.uuid4(), uuid.uuid4(), "fake", {"id": "m1"})

    assert result["status"] == "unchanged" and result["is_new"] is False
    fakes.upsert.assert_not_awaited()
    fakes.emit.assert_not_awaited()


async def test_changed_content_keeps_the_same_document_and_sends_a_new_event(fakes):
    doc_id = uuid.uuid4()
    fakes.existing.return_value = SimpleNamespace(id=doc_id, content_hash="old-hash")
    result = await ingest.ingest_item(uuid.uuid4(), uuid.uuid4(), "fake", {"id": "m1"})

    assert result["status"] == "ingested" and result["is_new"] is False
    assert fakes.upsert.await_args.args[4] == doc_id
    fakes.emit.assert_awaited_once()


async def test_an_unknown_source_fails_loudly(fakes):
    with pytest.raises(ValueError):
        await ingest.ingest_item(uuid.uuid4(), uuid.uuid4(), "nope", {"id": "m1"})


def test_a_grant_maps_to_every_source_it_covers(monkeypatch):
    monkeypatch.setattr(sources, "_SOURCES", {})
    for name, scope in [("gmail", "gmail.readonly"), ("calendar", "calendar.readonly")]:
        sources.register(sources.Source(name, SimpleNamespace(REQUIRED_SCOPES=[scope]), None, None))
    assert sources.names_for_scopes(["gmail.readonly", "calendar.readonly"]) == ["gmail", "calendar"]
    assert sources.names_for_scopes(["calendar.readonly"]) == ["calendar"]
    assert sources.names_for_scopes(["openid"]) == []
