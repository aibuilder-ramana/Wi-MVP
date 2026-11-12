"""Every Postgres read/write wi_connectors's pipeline needs, centralized
here rather than scattered across main.py/connectors/sync - every other
module in this service calls these functions instead of writing its own
SQLAlchemy query. Five groups, in order below:

1. Source identity (Gmail) - no stored row any more (the old
   gmail_messages/gmail_threads tables were dropped, 2026-10-31 - see
   migration e7a2f5c9d816_drop_gmail_and_calendar_source_tables.py). Each
   item's identity is a deterministic id derived straight from Gmail's own
   message id (gmail_source_id below - no DB round trip needed to compute
   it), and its metadata (sender/recipients/labels/thread_id/...) is
   already written into
   IngestionDocument.doc_metadata (ids only - see steps.STORED_METADATA_KEYS).
   No email content is stored anywhere: the cleaned text and its
   sender/recipients/subject go to consumers inside the ingestion event.
2. Ingestion documents - one row per recorded item; its ingestion event
   is written in the same transaction.
3. Sync jobs - one durable, queryable row per sync attempt.
4. Connector checkpoints (ConnectorSyncState) - the provider-native
   token (Gmail historyId) marking how far a
   connector has gotten. Kept separate from sync jobs - a checkpoint is
   "where to resume from," a SyncJob is "what happened on one attempt."
5. Google connections - active-connection lookups the
   connection-setup and watch code needs.
"""
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("wi_connectors.core.persistence")

from wi_common.db.models import (
    ConnectorSyncState,
    GoogleConnection,
    GoogleConnectionStatus,
    IngestionDocument,
    SourceType,
    SyncJob,
)
from wi_common.db.session import db_manager

# --- 1. Source identity (Gmail) -------------------------------------------

# Fixed forever, arbitrary - never change this constant. gmail_source_id's
# whole point is that the same (connection_id,
# provider id) always derives the same uuid; changing the namespace would
# silently re-derive a different id for every item ever synced, which is
# exactly the bug the one-time backfill migration (see
# wi_common/db/migrations/versions/e7a2f5c9d816_drop_gmail_and_calendar_source_tables.py) fixed for
# existing rows when this scheme was introduced.
_SOURCE_ID_NAMESPACE = uuid.UUID("c3c1a9b4-6e82-4f3a-9b1d-2a7e5f8d0c41")


def gmail_source_id(connection_id: uuid.UUID, google_message_id: str) -> uuid.UUID:
    return uuid.uuid5(_SOURCE_ID_NAMESPACE, f"gmail:{connection_id}:{google_message_id}")


async def resolve_gmail_source(
    connection_id: uuid.UUID, raw_data: Dict[str, Any],
) -> tuple[uuid.UUID, datetime]:
    """No DB write any more - see this module's docstring. Returns
    (source_id, reference_time); registered as the gmail connector's
    persist_fn (see connectors/gmail.py), called by
    sync/steps.py's PersistSourceRow. Still async, with nothing to await,
    purely so that call site doesn't need to know this connector type
    happens not to need the database - a future connector's persist_fn
    might.
    """
    return gmail_source_id(connection_id, raw_data["id"]), datetime.fromisoformat(raw_data["internal_date"])


async def get_recorded_gmail_message_ids(
    session: AsyncSession, connection_id: uuid.UUID, google_message_ids: List[str],
) -> set[str]:
    """Which of these message IDs already have an IngestionDocument - safe
    to skip re-fetching entirely, since Gmail messages are immutable once
    received and recording a document emits its ingestion event in the
    same transaction (so wi_consumers/wi_rag/wi_nudges/wi_personfinder already have
    it). A local dedup check - no extra Gmail API call or scope.
    """
    if not google_message_ids:
        return set()
    by_source_id = {gmail_source_id(connection_id, mid): mid for mid in google_message_ids}
    result = await session.execute(
        select(IngestionDocument.source_id).where(
            IngestionDocument.source_type == SourceType.GMAIL_MESSAGE,
            IngestionDocument.source_id.in_(by_source_id.keys()),
        )
    )
    return {by_source_id[row[0]] for row in result.all()}


def calendar_source_id(connection_id: uuid.UUID, google_event_id: str) -> uuid.UUID:
    return uuid.uuid5(_SOURCE_ID_NAMESPACE, f"calendar:{connection_id}:{google_event_id}")


async def resolve_calendar_source(
    connection_id: uuid.UUID, raw_event: Dict[str, Any],
) -> tuple[uuid.UUID, datetime]:
    """The calendar connector's persist_fn: one IngestionDocument per event
    (an edit is a new version of it), timed by Google's `updated`."""
    updated = raw_event.get("updated")
    try:
        reference_time = datetime.fromisoformat(updated.replace("Z", "+00:00")) if updated else None
    except ValueError:
        reference_time = None
    return calendar_source_id(connection_id, raw_event["id"]), reference_time or datetime.now(timezone.utc)


# --- 2. Ingestion documents --------------------------------------------------

_SOURCE_TYPE_BY_CONNECTOR = {
    "gmail": SourceType.GMAIL_MESSAGE,
    "calendar": SourceType.CALENDAR_EVENT,
}


async def get_ingestion_document(
    session: AsyncSession,
    connector_type: str,
    source_id: uuid.UUID,
) -> Optional[IngestionDocument]:
    """Read-only lookup by (source_type, source_id) - no writes, so it's
    safe to call without holding any external call behind it (see
    wi_connectors/sync/runner.py, which uses this to decide whether an item
    needs any more work before doing the slow LLM calls).
    """
    source_type = _SOURCE_TYPE_BY_CONNECTOR[connector_type]
    result = await session.execute(
        select(IngestionDocument).where(
            IngestionDocument.source_type == source_type,
            IngestionDocument.source_id == source_id,
        )
    )
    return result.scalar_one_or_none()


async def upsert_ingestion_document(
    session: AsyncSession,
    user_id: uuid.UUID,
    connector_type: str,
    source_id: uuid.UUID,
    doc_id: uuid.UUID,
    content_hash: str,
    doc_metadata: Optional[Dict[str, Any]] = None,
) -> IngestionDocument:
    """Record an item's identity and content_hash - a fast, Postgres-only
    write. Content is never stored; it travels in the ingestion event.

    Clears graphiti_episode_uuid when content actually changed (a new
    version needs a new episode) or when creating a fresh row (starts
    ungraphed). wi_rag's ingestion consumer sets it once the episode is
    written - it is the "has this been graphed" marker.
    """
    source_type = _SOURCE_TYPE_BY_CONNECTOR[connector_type]
    document = await get_ingestion_document(session, connector_type, source_id)

    if document is None:
        document = IngestionDocument(
            id=doc_id,
            user_id=user_id,
            source_type=source_type,
            source_id=source_id,
            content_hash=content_hash,
            doc_metadata=doc_metadata or {},
        )
        session.add(document)
    else:
        document.content_hash = content_hash
        document.doc_metadata = doc_metadata or {}
        document.version += 1
        document.graphiti_episode_uuid = None

    await session.flush()
    return document


# --- 3. Sync jobs ------------------------------------------------------------

async def create_sync_job(
    session: AsyncSession,
    user_id: uuid.UUID,
    connection_id: uuid.UUID,
    resource_type: str,
    sync_type: str,
) -> SyncJob:
    """Open a durable, queryable record of one sync attempt.

    This is what makes a sync run an actual observable "job" rather than a
    fire-and-forget background task: its status/counts/error survive a
    process crash, so /sync/status can answer "is one running, did the last
    one fail, why" without guessing from logs.
    """
    job = SyncJob(
        user_id=user_id,
        connection_id=connection_id,
        provider="GOOGLE",
        resource_type=resource_type.upper(),
        sync_type=sync_type,
        status="RUNNING",
        started_at=datetime.utcnow(),
    )
    session.add(job)
    await session.flush()
    return job


async def is_cancel_requested(session: AsyncSession, job_id: uuid.UUID) -> bool:
    """Cheap poll for SyncRunner.sync_connector's item loop - see
    wi_connectors/main.py's POST /sync/cancel/{user_id} (via
    request_sync_cancellation below), the only writer of this flag.
    """
    job = await session.get(SyncJob, job_id)
    return bool(job and job.cancel_requested)


async def finish_sync_job(
    session: AsyncSession,
    job_id: uuid.UUID,
    status: str,
    records_processed: int,
    records_created: int,
    records_updated: int,
    error_message: Optional[str] = None,
) -> None:
    job = await session.get(SyncJob, job_id)
    if job is None:
        return
    job.status = status
    job.completed_at = datetime.utcnow()
    job.records_processed = records_processed
    job.records_created = records_created
    job.records_updated = records_updated
    job.error_message = error_message


async def request_sync_cancellation(
    user_id: uuid.UUID, connector_types: Optional[List[str]] = None,
) -> List[Tuple[uuid.UUID, str]]:
    """Sets cancel_requested on every RUNNING sync_jobs row for this user
    (optionally scoped to connector_types) - SyncRunner.sync_connector
    polls is_cancel_requested between items and stops pulling new ones
    once it sees it, letting already-dispatched items finish. Not
    instant: a job only actually finalizes as CANCELLED once the runner
    next checks. Returns the (job_id, resource_type) pairs that matched.
    """
    async with db_manager.session() as session:
        conditions = [SyncJob.user_id == user_id, SyncJob.status == "RUNNING"]
        if connector_types:
            conditions.append(SyncJob.resource_type.in_([c.upper() for c in connector_types]))

        result = await session.execute(select(SyncJob.id, SyncJob.resource_type).where(*conditions))
        matched = result.all()
        if matched:
            await session.execute(
                update(SyncJob).where(SyncJob.id.in_([row[0] for row in matched])).values(cancel_requested=True)
            )
    return [(row[0], row[1]) for row in matched]


async def get_latest_sync_jobs(user_id: uuid.UUID) -> List[SyncJob]:
    """Every resource_type's most recent sync_jobs row for this user,
    newest first within each resource_type - the caller (GET
    /sync/status/{user_id}) picks the first one seen per resource_type.
    """
    async with db_manager.session() as session:
        result = await session.execute(
            select(SyncJob)
            .where(SyncJob.user_id == user_id)
            .order_by(SyncJob.resource_type, SyncJob.created_at.desc())
        )
        return list(result.scalars().all())


# --- 4. Connector checkpoints (ConnectorSyncState) ---------------------------

def _resource_key(connector_type: str) -> str:
    """Which sub-resource a connector's checkpoint covers - Gmail has one
    stream per connection, so always "" (the column stays for existing
    rows' unique key)."""
    return ""


async def _get_sync_state_row(
    session: AsyncSession, connection_id: uuid.UUID, connector_type: str,
) -> Optional[ConnectorSyncState]:
    result = await session.execute(
        select(ConnectorSyncState).where(
            ConnectorSyncState.connection_id == connection_id,
            ConnectorSyncState.connector_type == connector_type,
            ConnectorSyncState.resource_key == _resource_key(connector_type),
        )
    )
    return result.scalar_one_or_none()


def _new_sync_state_row(connection_id: uuid.UUID, connector_type: str, **fields) -> ConnectorSyncState:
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
        row = await _get_sync_state_row(session, connection_id, connector_type)
        if row is None:
            return None
        return {
            "last_sync_token": row.sync_token,
            "sync_status": row.sync_status,
            "last_sync_at": row.last_successful_sync_at.isoformat()
            if row.last_successful_sync_at else None,
        }


async def get_watch_expiration(
    connection_id: uuid.UUID, connector_type: str,
) -> Optional[datetime]:
    """When this connection's push watch expires (save_watch_channel), or
    None if it was never registered."""
    async with db_manager.session() as session:
        row = await _get_sync_state_row(session, connection_id, connector_type)
        return row.channel_expiration_at if row is not None else None


async def save_sync_state(
    connection_id: uuid.UUID,
    connector_type: str,
    sync_state: Dict[str, Any],
) -> None:
    """Persist sync state so the next incremental run resumes from here.

    Only call this after a fully successful pass - see
    wi_connectors/sync/runner.py's sync_connector for why advancing the
    checkpoint on a partial failure would silently lose whatever didn't
    succeed.
    """
    now = datetime.utcnow()
    sync_token = sync_state.get("last_sync_token")
    sync_status = sync_state.get("sync_status", "ACTIVE")

    async with db_manager.session() as session:
        row = await _get_sync_state_row(session, connection_id, connector_type)
        if row is None:
            row = _new_sync_state_row(connection_id, connector_type, sync_token=sync_token)
            session.add(row)
        elif sync_token:
            row.sync_token = sync_token
        row.sync_status = sync_status
        row.last_successful_sync_at = now


async def save_watch_channel(
    connection_id: uuid.UUID,
    connector_type: str,
    expiration_at: Optional[datetime] = None,
    channel_id: Optional[str] = None,
    channel_resource_id: Optional[str] = None,
    channel_token: Optional[str] = None,
) -> None:
    """Record a push-notification subscription's own state (Gmail
    users.watch()'s expiration; a Calendar channel's id, resourceId and the
    secret token Google sends back with each notification), separate from
    save_sync_state's checkpoint fields so registering/renewing a watch
    never has to touch (or risk clobbering) sync_token.
    """
    async with db_manager.session() as session:
        row = await _get_sync_state_row(session, connection_id, connector_type)
        if row is None:
            row = _new_sync_state_row(connection_id, connector_type)
            session.add(row)
        row.channel_expiration_at = expiration_at
        row.channel_id = channel_id
        row.channel_resource_id = channel_resource_id
        # Preserve the first moment this Gmail stream became live. Initial
        # mailbox syncs intentionally backfill older mail for search, but
        # Nudges must not present that backfill as newly-arrived deadlines.
        # Daily watch renewals must never move this boundary.
        extra = dict(row.extra or {})
        extra.setdefault("nudges_discovery_started_at", datetime.now(timezone.utc).isoformat())
        if channel_token is not None:
            extra["channel_token"] = channel_token
        else:
            extra.pop("channel_token", None)
        row.extra = extra


async def get_watch_channel(connection_id: uuid.UUID, connector_type: str) -> Optional[Dict[str, Any]]:
    """The connection's current push channel ({channel_id, resource_id,
    expiration_at}), or None if there is none."""
    async with db_manager.session() as session:
        row = await _get_sync_state_row(session, connection_id, connector_type)
        if row is None or not row.channel_id:
            return None
        return {
            "channel_id": row.channel_id,
            "resource_id": row.channel_resource_id,
            "expiration_at": row.channel_expiration_at,
        }


async def find_active_channel(channel_id: str, connector_type: str) -> Optional[Dict[str, Any]]:
    """Maps a push notification's channel id to its connection and user -
    only for a connection that is still ACTIVE. Includes the channel's
    secret token for the webhook to check."""
    if not channel_id:
        return None
    async with db_manager.session() as session:
        result = await session.execute(
            select(ConnectorSyncState, GoogleConnection)
            .join(GoogleConnection, GoogleConnection.id == ConnectorSyncState.connection_id)
            .where(
                ConnectorSyncState.channel_id == channel_id,
                ConnectorSyncState.connector_type == connector_type,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
        )
        row = result.first()
        if row is None:
            return None
        state, connection = row
        return {
            "connection_id": connection.id,
            "user_id": connection.user_id,
            "token": (state.extra or {}).get("channel_token") or "",
        }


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
        row = await _get_sync_state_row(session, connection_id, connector_type)
        if row is None:
            row = _new_sync_state_row(connection_id, connector_type)
            session.add(row)

        row.sync_status = "FAILED"
        row.last_error_message = error_message[:2000]


# --- 5. Google connections ---------------------------------------------------

async def get_active_connections_for_user(user_id: uuid.UUID) -> List[GoogleConnection]:
    """One user's active Google connections, ready for
    wi_connectors.core.google_connections.initialize_connectors."""
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.user_id == user_id,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
        )
        return list(result.scalars().all())


async def get_connection_by_id(connection_id: uuid.UUID) -> Optional[GoogleConnection]:
    """Status-agnostic lookup (unlike get_active_connections_for_user) -
    push_gmail.stop_watch needs to find a connection that's already been
    flipped to DISCONNECTED by the caller (wi_web_service's
    disconnect_google sets that status in its own transaction before
    telling wi_connectors to stop watching it), so filtering to ACTIVE here
    would always return nothing for exactly the case this exists for.
    """
    async with db_manager.session() as session:
        return await session.get(GoogleConnection, connection_id)


async def get_connection_by_google_email(google_email: str) -> Optional[GoogleConnection]:
    """Maps a Gmail push notification's bare `emailAddress` back to a
    connection/user_id - the webhook gets no other identifier. google_email
    has no unique constraint (the demo-clone flow in wi_web_service can
    give two users the same connected address, see GoogleConnection's own
    is_demo docstring), so this doesn't assume one match: it picks the
    oldest active connection deterministically and logs when more than
    one genuinely exists, rather than silently guessing.
    """
    normalized_email = (google_email or "").strip().casefold()
    if not normalized_email:
        return None
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection)
            .where(
                func.lower(GoogleConnection.google_email) == normalized_email,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
            .order_by(GoogleConnection.connected_at.asc())
        )
        matches = list(result.scalars().all())
        if len(matches) > 1:
            logger.warning(
                "multiple active connections share google_email=%s (%s) - using the oldest",
                normalized_email, [str(c.id) for c in matches],
            )
        return matches[0] if matches else None


async def get_all_active_connections() -> List[GoogleConnection]:
    """Every active Google connection, for the daily scheduler sweep."""
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection).where(GoogleConnection.status == GoogleConnectionStatus.ACTIVE)
        )
        return list(result.scalars().all())


async def get_user_ids_with_active_connection() -> List[uuid.UUID]:
    """Every distinct user with at least one active Google connection -
    for the nightly community-rebuild sweep."""
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection.user_id)
            .where(GoogleConnection.status == GoogleConnectionStatus.ACTIVE)
            .distinct()
        )
        return [row[0] for row in result.all()]


async def mark_connection_reauth_required(connection_id: uuid.UUID) -> bool:
    """Flips the connection to REAUTH_REQUIRED. Returns False (no write)
    if it was already in that state - callers use this to notify the user
    only on the transition INTO that state, not on every subsequent sync
    pass that hits the same still-broken connection.
    """
    async with db_manager.session() as session:
        conn = await session.get(GoogleConnection, connection_id)
        if conn is None or conn.status == GoogleConnectionStatus.REAUTH_REQUIRED:
            return False
        conn.status = GoogleConnectionStatus.REAUTH_REQUIRED
        await session.commit()
        return True


async def update_earliest_reference_time(
    session: AsyncSession, connection_id: uuid.UUID, connector_type: str, reference_time: Optional[datetime],
) -> None:
    """Keeps GoogleConnection.earliest_gmail_at as a running minimum - called from sync/steps.py's RecordIngestionDocument
    once per newly-recorded document. See wi_rag.answer's
    CheckDataCompleteness, the only reader - this
    replaced a live MIN() scan over gmail_messages/calendar_events once
    those tables were dropped.
    """
    if reference_time is None or connector_type != "gmail":
        return
    column = "earliest_gmail_at"
    conn = await session.get(GoogleConnection, connection_id)
    if conn is None:
        return
    current = getattr(conn, column)
    if current is None or reference_time < current:
        setattr(conn, column, reference_time)
