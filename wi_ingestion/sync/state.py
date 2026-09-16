"""Sync checkpoint persistence: the provider-native tokens (Gmail historyId,
Calendar syncToken, Drive pageToken) that mark how far a connector has
gotten. Kept separate from job tracking (see sync/runner.py) - a checkpoint
is "where to resume from," a SyncJob is "what happened on one attempt."
"""
from datetime import datetime
from typing import Any, Dict, Optional
import uuid

from sqlalchemy import select

from wi_data_access.models import GmailSyncState, CalendarSyncState, DriveSyncState
from wi_data_access.utils.database import db_manager

# Google Calendar's conventional id for a user's own default calendar. The
# connector and sync-state model support per-calendar sync, but nothing
# upstream enumerates a user's calendars yet, so this is the only calendar
# tracked today.
PRIMARY_CALENDAR_ID = "primary"


async def load_sync_state(
    connection_id: uuid.UUID,
    connector_type: str,
) -> Optional[Dict[str, Any]]:
    """Load persisted sync state for a connection, or None to start fresh."""
    async with db_manager.session() as session:
        if connector_type == 'gmail':
            row = await session.get(GmailSyncState, connection_id)
            if row is None:
                return None
            return {
                "last_sync_token": row.history_id,
                "sync_status": row.sync_status,
                "last_sync_at": row.last_successful_sync_at.isoformat()
                if row.last_successful_sync_at else None,
            }

        if connector_type == 'calendar':
            result = await session.execute(
                select(CalendarSyncState).where(
                    CalendarSyncState.connection_id == connection_id,
                    CalendarSyncState.calendar_id == PRIMARY_CALENDAR_ID,
                )
            )
            row = result.scalar_one_or_none()
            if row is None:
                return None
            return {
                "last_sync_token": row.sync_token,
                "sync_status": row.sync_status,
                "last_sync_at": row.last_successful_sync_at.isoformat()
                if row.last_successful_sync_at else None,
            }

        if connector_type == 'drive':
            row = await session.get(DriveSyncState, connection_id)
            if row is None:
                return None
            return {
                "last_sync_token": row.page_token or row.start_page_token,
                "sync_status": row.sync_status,
                "last_sync_at": row.last_successful_sync_at.isoformat()
                if row.last_successful_sync_at else None,
            }

        return None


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
        if connector_type == 'gmail':
            row = await session.get(GmailSyncState, connection_id)
            if row is None:
                row = GmailSyncState(
                    connection_id=connection_id,
                    history_id=sync_token or "",
                )
                session.add(row)
            elif sync_token:
                row.history_id = sync_token
            row.sync_status = sync_status
            row.last_successful_sync_at = now

        elif connector_type == 'calendar':
            result = await session.execute(
                select(CalendarSyncState).where(
                    CalendarSyncState.connection_id == connection_id,
                    CalendarSyncState.calendar_id == PRIMARY_CALENDAR_ID,
                )
            )
            row = result.scalar_one_or_none()
            if row is None:
                row = CalendarSyncState(
                    connection_id=connection_id,
                    calendar_id=PRIMARY_CALENDAR_ID,
                    sync_token=sync_token,
                )
                session.add(row)
            elif sync_token:
                row.sync_token = sync_token
            row.sync_status = sync_status
            row.last_successful_sync_at = now

        elif connector_type == 'drive':
            row = await session.get(DriveSyncState, connection_id)
            if row is None:
                row = DriveSyncState(
                    connection_id=connection_id,
                    page_token=sync_token,
                )
                session.add(row)
            elif sync_token:
                row.page_token = sync_token
            row.sync_status = sync_status
            row.last_successful_sync_at = now


async def mark_sync_attempt_failed(
    connection_id: uuid.UUID,
    connector_type: str,
    error_message: str,
) -> None:
    """Record a failed attempt without touching the checkpoint.

    Deliberately does NOT advance history_id/sync_token: if the token moved
    forward here, the next incremental fetch would start after whatever
    failed this run, silently losing it forever instead of retrying it.
    """
    async with db_manager.session() as session:
        row = None
        if connector_type == 'gmail':
            row = await session.get(GmailSyncState, connection_id)
            if row is None:
                row = GmailSyncState(connection_id=connection_id, history_id="")
                session.add(row)
        elif connector_type == 'calendar':
            result = await session.execute(
                select(CalendarSyncState).where(
                    CalendarSyncState.connection_id == connection_id,
                    CalendarSyncState.calendar_id == PRIMARY_CALENDAR_ID,
                )
            )
            row = result.scalar_one_or_none()
            if row is None:
                row = CalendarSyncState(connection_id=connection_id, calendar_id=PRIMARY_CALENDAR_ID)
                session.add(row)
        elif connector_type == 'drive':
            row = await session.get(DriveSyncState, connection_id)
            if row is None:
                row = DriveSyncState(connection_id=connection_id)
                session.add(row)

        row.sync_status = "FAILED"
        row.last_error_message = error_message[:2000]
