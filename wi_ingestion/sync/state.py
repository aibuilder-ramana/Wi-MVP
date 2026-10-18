"""Sync checkpoint persistence: the provider-native tokens (Gmail historyId,
Calendar syncToken) that mark how far a connector has
gotten. Kept separate from job tracking (see sync/runner.py) - a checkpoint
is "where to resume from," a SyncJob is "what happened on one attempt."

Every connector type shares one table (ConnectorSyncState), so nothing here
branches on connector_type - a newly registered connector gets checkpoint
persistence with no edit to this file.
"""
from datetime import datetime
from typing import Any, Dict, Optional
import uuid

from sqlalchemy import select

from wi_data_access.models import ConnectorSyncState
from wi_data_access.utils.database import db_manager

# Google Calendar's conventional id for a user's own default calendar. The
# connector and sync-state model support per-calendar sync, but nothing
# upstream enumerates a user's calendars yet, so this is the only calendar
# tracked today.
PRIMARY_CALENDAR_ID = "primary"

# Which sub-resource a connector's single checkpoint covers today. A
# connector with no entry syncs one stream per connection and uses "".
_RESOURCE_KEY_BY_CONNECTOR = {
    "calendar": PRIMARY_CALENDAR_ID,
}


def _resource_key(connector_type: str) -> str:
    return _RESOURCE_KEY_BY_CONNECTOR.get(connector_type, "")


async def _get_row(session, connection_id: uuid.UUID, connector_type: str) -> Optional[ConnectorSyncState]:
    result = await session.execute(
        select(ConnectorSyncState).where(
            ConnectorSyncState.connection_id == connection_id,
            ConnectorSyncState.connector_type == connector_type,
            ConnectorSyncState.resource_key == _resource_key(connector_type),
        )
    )
    return result.scalar_one_or_none()


def _new_row(connection_id: uuid.UUID, connector_type: str, **fields) -> ConnectorSyncState:
    return ConnectorSyncState(
        connection_id=connection_id,
        connector_type=connector_type,
        resource_key=_resource_key(connector_type),
        **fields,
    )


async def load_sync_state(
    connection_id: uuid.UUID,
    connector_type: str,
) -> Optional[Dict[str, Any]]:
    """Load persisted sync state for a connection, or None to start fresh."""
    async with db_manager.session() as session:
        row = await _get_row(session, connection_id, connector_type)
        if row is None:
            return None
        return {
            "last_sync_token": row.sync_token,
            "sync_status": row.sync_status,
            "last_sync_at": row.last_successful_sync_at.isoformat()
            if row.last_successful_sync_at else None,
        }


async def save_sync_state(
    connection_id: uuid.UUID,
    connector_type: str,
    sync_state: Dict[str, Any],
) -> None:
    """Persist sync state so the next incremental run resumes from here.

    Only call this after a fully successful pass - see runner.py's
    sync_connector for why advancing the checkpoint on a partial failure
    would silently lose whatever didn't succeed.
    """
    now = datetime.utcnow()
    sync_token = sync_state.get("last_sync_token")
    sync_status = sync_state.get("sync_status", "ACTIVE")

    async with db_manager.session() as session:
        row = await _get_row(session, connection_id, connector_type)
        if row is None:
            row = _new_row(connection_id, connector_type, sync_token=sync_token)
            session.add(row)
        elif sync_token:
            row.sync_token = sync_token
        row.sync_status = sync_status
        row.last_successful_sync_at = now


async def mark_sync_attempt_failed(
    connection_id: uuid.UUID,
    connector_type: str,
    error_message: str,
) -> None:
    """Record a failed attempt without touching the checkpoint.

    Deliberately does NOT advance sync_token: if the token moved
    forward here, the next incremental fetch would start after whatever
    failed this run, silently losing it forever instead of retrying it.
    """
    async with db_manager.session() as session:
        row = await _get_row(session, connection_id, connector_type)
        if row is None:
            row = _new_row(connection_id, connector_type)
            session.add(row)

        row.sync_status = "FAILED"
        row.last_error_message = error_message[:2000]
