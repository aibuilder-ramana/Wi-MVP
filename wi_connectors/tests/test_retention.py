from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from wi_common.storage import ColdStorage
from wi_connectors.core.retention import purged_metadata

NOW = datetime(2026, 11, 10, 12, 0, tzinfo=timezone.utc)


def test_purged_metadata_keeps_only_ids_and_receive_time():
    metadata = {
        "connector_type": "gmail", "connection_id": "c1", "message_id": "m1", "thread_id": "t1",
        "internal_date": "2026-11-09T10:00:00+00:00",
        "sender": "Acme <billing@acme.com>", "recipients": "me@example.com",
        "title": "Email: Your bill", "labels": ["INBOX"], "extractor_model": "x",
    }
    assert purged_metadata(metadata, NOW) == {
        "connector_type": "gmail", "connection_id": "c1", "message_id": "m1", "thread_id": "t1",
        "internal_date": "2026-11-09T10:00:00+00:00", "content_purged_at": NOW.isoformat(),
    }


def test_purged_metadata_handles_missing_metadata():
    assert purged_metadata(None, NOW) == {"content_purged_at": NOW.isoformat()}


def _storage(response):
    storage = ColdStorage.__new__(ColdStorage)
    calls = []

    def delete_objects(**kwargs):
        calls.append(kwargs)
        return response

    storage._bucket = "b"
    storage._client = SimpleNamespace(delete_objects=delete_objects)
    return storage, calls


@pytest.mark.asyncio
async def test_delete_document_objects_removes_text_and_legacy_raw_copy():
    storage, calls = _storage({})
    await storage.delete_document_objects("doc-1", "ingestion-documents/doc-1.txt")
    assert calls == [{"Bucket": "b", "Delete": {"Objects": [
        {"Key": "ingestion-documents/doc-1.txt"}, {"Key": "raw-messages/doc-1.json"}], "Quiet": True}}]


@pytest.mark.asyncio
async def test_delete_document_objects_raises_when_storage_refuses():
    storage, _ = _storage({"Errors": [{"Key": "ingestion-documents/doc-1.txt", "Code": "AccessDenied"}]})
    with pytest.raises(RuntimeError):
        await storage.delete_document_objects("doc-1", "ingestion-documents/doc-1.txt")


@pytest.mark.asyncio
async def test_a_consumer_skips_an_email_whose_content_was_already_purged(monkeypatch):
    from botocore.exceptions import ClientError
    from wi_common.events import log

    class Gone:
        async def get_text(self, key):
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")

    handled = []

    async def handler(event, content):
        handled.append(content)

    monkeypatch.setattr(log, "get_cold_storage", lambda: Gone())
    payload = {"id": 1, "user_id": "00000000-0000-0000-0000-000000000001", "source_type": "GMAIL_MESSAGE",
               "source_id": "00000000-0000-0000-0000-000000000002", "content_location": "gone.txt",
               "content_hash": "h", "created_at": "2026-11-10T00:00:00+00:00"}
    await log.with_content(handler)(payload)
    assert handled == []


def test_only_ids_are_kept_on_the_document_row():
    from wi_connectors.core.steps import stored_metadata
    assert stored_metadata({
        "connector_type": "gmail", "message_id": "m1", "thread_id": "t1", "connection_id": "c1",
        "internal_date": "2026-11-09T10:00:00+00:00", "sender": "a@b.c", "recipients": "me@x.y",
        "title": "Email: Bill", "labels": ["INBOX"],
    }) == {
        "connector_type": "gmail", "message_id": "m1", "thread_id": "t1", "connection_id": "c1",
        "internal_date": "2026-11-09T10:00:00+00:00",
    }


def test_oversized_content_is_cut_to_fit_one_kafka_message():
    from wi_connectors.core.steps import MAX_EVENT_CONTENT_BYTES, event_content
    assert event_content("short") == "short"
    cut = event_content("é" * MAX_EVENT_CONTENT_BYTES)
    assert len(cut.encode("utf-8")) <= MAX_EVENT_CONTENT_BYTES
