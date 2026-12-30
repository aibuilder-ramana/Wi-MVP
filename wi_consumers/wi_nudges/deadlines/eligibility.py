"""Eligibility boundary for proactive deadline discovery.

The first Gmail sync backfills older mailbox contents for search. Those
documents must not look like newly-arrived mail and generate unsolicited
WhatsApp suggestions. The first Gmail watch registration is the boundary
(connections that predate it fall back to when the account was connected).
"""
import uuid
from datetime import UTC, datetime, timezone
from email.utils import getaddresses
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import ConnectorSyncState, GoogleConnection, GoogleConnectionStatus, IngestionDocument


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _parse(value: object) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return _utc(parsed)


async def _connection_for(session: AsyncSession, document: IngestionDocument) -> GoogleConnection | None:
    raw_id = (document.doc_metadata or {}).get("connection_id")
    if raw_id:
        try:
            connection = await session.get(GoogleConnection, uuid.UUID(str(raw_id)))
        except ValueError:
            connection = None
        if connection is not None:
            return connection if connection.user_id == document.user_id else None

    # Include historical addresses for attribution only. After an account
    # switch, a legacy document must never inherit the new mailbox's boundary.
    connections = list((await session.scalars(
        select(GoogleConnection).where(GoogleConnection.user_id == document.user_id)
    )).all())
    header = str((document.doc_metadata or {}).get("recipients") or "")
    recipients = {address.casefold() for _, address in getaddresses([header])}
    matched = [c for c in connections if c.google_email.casefold() in recipients]
    if len(matched) == 1:
        return matched[0]
    return connections[0] if len(connections) == 1 else None


async def received_after_discovery_started(
    session: AsyncSession, document: IngestionDocument, received_at: datetime,
) -> bool:
    connection = await _connection_for(session, document)
    if connection is None or connection.status != GoogleConnectionStatus.ACTIVE:
        return False
    stream = (await session.execute(
        select(ConnectorSyncState).where(
            ConnectorSyncState.connection_id == connection.id,
            ConnectorSyncState.connector_type == "gmail",
            ConnectorSyncState.resource_key == "",
        )
    )).scalar_one_or_none()
    started = _parse((stream.extra or {}).get("nudges_discovery_started_at")) if stream else None
    if started is None and connection.connected_at is not None:
        # A connection made before the boundary was recorded (every one that existed at
        # rollout): mail that arrived after the account was connected is new mail, mail
        # from before it is the initial backfill.
        started = _utc(connection.connected_at)
    return started is not None and _utc(received_at) >= started


async def source_received_after_discovery_started(
    session: AsyncSession, user_id: uuid.UUID, source_id: uuid.UUID, received_at: datetime,
) -> bool:
    document = (await session.execute(
        select(IngestionDocument).where(
            IngestionDocument.user_id == user_id,
            IngestionDocument.source_type == "GMAIL_MESSAGE",
            IngestionDocument.source_id == source_id,
        )
    )).scalar_one_or_none()
    return document is not None and await received_after_discovery_started(session, document, received_at)
