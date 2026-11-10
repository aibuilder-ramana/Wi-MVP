import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from wi_connectors.core import persistence, steps


class _SessionCM:
    async def __aenter__(self):
        return SimpleNamespace()

    async def __aexit__(self, *_args):
        return False


@pytest.mark.asyncio
async def test_first_watch_registration_sets_and_renewal_preserves_discovery_boundary(monkeypatch):
    row = SimpleNamespace(
        extra={}, channel_expiration_at=None, channel_id=None, channel_resource_id=None,
    )
    monkeypatch.setattr(persistence.db_manager, "session", lambda: _SessionCM())
    monkeypatch.setattr(persistence, "_get_sync_state_row", AsyncMock(return_value=row))

    await persistence.save_watch_channel(uuid.uuid4(), "gmail")
    first = row.extra["nudges_discovery_started_at"]
    row.extra = {**row.extra, "other": "kept"}

    await persistence.save_watch_channel(uuid.uuid4(), "gmail")

    assert row.extra["nudges_discovery_started_at"] == first
    assert row.extra["other"] == "kept"


@pytest.mark.asyncio
async def test_ingestion_document_metadata_identifies_its_google_connection(monkeypatch):
    connection_id = uuid.uuid4()
    document_id = uuid.uuid4()
    upsert = AsyncMock(return_value=SimpleNamespace(
        id=document_id,
        source_type="GMAIL_MESSAGE",
        source_id=uuid.uuid4(),
        content_location="s3://x",
        content_hash="hash",
    ))
    monkeypatch.setattr(steps.db_manager, "session", lambda: _SessionCM())
    monkeypatch.setattr(steps.persistence, "upsert_ingestion_document", upsert)
    monkeypatch.setattr(steps.persistence, "update_earliest_reference_time", AsyncMock())
    emit = AsyncMock()
    monkeypatch.setattr(steps, "emit_ingestion_event", emit)

    ctx = SimpleNamespace(
        processed={"metadata": {"sender": "example.test"}},
        connection_id=connection_id,
        user_id=uuid.uuid4(),
        connector_type="gmail",
        source_row_id=uuid.uuid4(),
        doc_id=uuid.uuid4(),
        content_hash="hash",
        content="From: a@example.test\n\nPay by Friday",
        reference_time=None,
        document_id=None,
    )
    await steps.RecordIngestionDocument().run(ctx)

    # The row keeps ids only; sender and title travel in the event.
    assert upsert.await_args.args[-1] == {"connection_id": str(connection_id)}
    assert upsert.await_args.args[-2] is None              # no content_location: nothing stored
    assert emit.await_args.kwargs["metadata"] == {
        "sender": "example.test",
        "title": None,
        "connection_id": str(connection_id),
    }
    assert emit.await_args.kwargs["content"] == "From: a@example.test\n\nPay by Friday"
    assert ctx.document_id == document_id
