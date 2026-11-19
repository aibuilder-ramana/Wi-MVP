"""What wi_connectors keeps on the IngestionDocument row versus what it
sends to consumers inside the ingestion event."""
from wi_connectors.core.ingest import MAX_EVENT_CONTENT_BYTES, event_content, stored_metadata


def test_only_ids_are_kept_on_the_document_row():
    assert stored_metadata({
        "connector_type": "gmail", "message_id": "m1", "thread_id": "t1", "connection_id": "c1",
        "internal_date": "2026-11-09T10:00:00+00:00", "sender": "a@b.c", "recipients": "me@x.y",
        "title": "Email: Bill", "labels": ["INBOX"],
    }) == {
        "connector_type": "gmail", "message_id": "m1", "thread_id": "t1", "connection_id": "c1",
        "internal_date": "2026-11-09T10:00:00+00:00",
    }


def test_oversized_content_is_cut_to_fit_one_kafka_message():
    assert event_content("short") == "short"
    cut = event_content("é" * MAX_EVENT_CONTENT_BYTES)
    assert len(cut.encode("utf-8")) <= MAX_EVENT_CONTENT_BYTES
