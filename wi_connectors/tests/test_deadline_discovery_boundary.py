import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from wi_connectors.core import persistence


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
