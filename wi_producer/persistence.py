"""Every Postgres read/write wi_producer's pipeline needs, centralized
here rather than scattered across main.py/connectors/sync - every other
module in this service calls these functions instead of writing its own
SQLAlchemy query. Six groups, in order below:

1. Source identity (Gmail/Calendar) - no stored row any more (the old
   gmail_messages/gmail_threads/calendar_events tables were dropped,
   2026-10-31 - see migration e7a2f5c9d816_drop_gmail_and_calendar_source_tables.py). What they used
   to provide is covered elsewhere: each item's identity is now a
   deterministic id derived straight from the provider's own id
   (gmail_source_id/calendar_source_id below - no DB round trip needed to
   compute it), and their metadata (sender/recipients/labels/thread_id/
   organizer/attendees/...) is already written into
   IngestionDocument.doc_metadata by each connector's processor. Postgres
   never held raw email/event bodies either way - the one piece of
   content this pipeline archives, the normalized text handed to
   Graphiti, lives in cold storage (wi_data_access.storage), with
   Postgres holding just its content_hash (for dedup) and
   content_location (the S3 key). See GraphService.add_episode in
   wi_data_access.graphiti, called from pipeline.py once a document here
   is new or changed.
2. Ingestion documents - tracks whether a source row's content has been
   pushed to the graph yet.
3. Sync jobs - one durable, queryable row per sync attempt.
4. Connector checkpoints (ConnectorSyncState) - the provider-native
   tokens (Gmail historyId, Calendar syncToken) marking how far a
   connector has gotten. Kept separate from sync jobs - a checkpoint is
   "where to resume from," a SyncJob is "what happened on one attempt."
5. Google connections - active-connection lookups the
   scheduler/connection-setup code needs.
6. Topic links - the topic_links upsert for wi_producer's per-item topic
   extraction.
"""
import logging
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger("wi_producer.persistence")

from wi_data_access.models import (
    ConnectorSyncState,
    GoogleConnection,
    GoogleConnectionStatus,
    IngestionDocument,
    SourceType,
    SyncJob,
    TopicLink,
)
from wi_data_access.utils.database import db_manager

# --- 1. Source identity (Gmail/Calendar) ------------------------------------

# Fixed forever, arbitrary - never change this constant. gmail_source_id/
# calendar_source_id's whole point is that the same (connection_id,
# provider id) always derives the same uuid; changing the namespace would
# silently re-derive a different id for every item ever synced, which is
# exactly the bug the one-time backfill migration (see
# wi_producer/migrations/versions/e7a2f5c9d816_drop_gmail_and_calendar_source_tables.py) fixed for
# existing rows when this scheme was introduced.
_SOURCE_ID_NAMESPACE = uuid.UUID("c3c1a9b4-6e82-4f3a-9b1d-2a7e5f8d0c41")


def gmail_source_id(connection_id: uuid.UUID, google_message_id: str) -> uuid.UUID:
    return uuid.uuid5(_SOURCE_ID_NAMESPACE, f"gmail:{connection_id}:{google_message_id}")


def calendar_source_id(connection_id: uuid.UUID, calendar_id: str, google_event_id: str) -> uuid.UUID:
    return uuid.uuid5(_SOURCE_ID_NAMESPACE, f"calendar:{connection_id}:{calendar_id}:{google_event_id}")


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


async def get_fully_ingested_gmail_message_ids(
    session: AsyncSession, connection_id: uuid.UUID, google_message_ids: List[str],
) -> set[str]:
    """Which of these message IDs already have a completed graph episode -
    safe to skip re-fetching entirely, not just re-processing, since Gmail
    messages are immutable once received. Only requires gmail.readonly
    (messages.list already returned these IDs) - this is a local dedup
    check, not an extra Gmail API scope/call.

    No join needed any more (there's no gmail_messages table to join
    through) - gmail_source_id is computable straight from the ids we
    already have, so this is a direct IN-list lookup against
    IngestionDocument.

    Deliberately checks graphiti_episode_uuid IS NOT NULL, not just "an
    IngestionDocument row exists" - a row can exist from a sync that
    recorded the content and then crashed before completing graph
    ingestion, and that message still needs its full content re-fetched
    to finish.
    """
    if not google_message_ids:
        return set()
    by_source_id = {gmail_source_id(connection_id, mid): mid for mid in google_message_ids}
    result = await session.execute(
        select(IngestionDocument.source_id).where(
            IngestionDocument.source_type == SourceType.GMAIL_MESSAGE,
            IngestionDocument.source_id.in_(by_source_id.keys()),
            IngestionDocument.graphiti_episode_uuid.is_not(None),
        )
    )
    return {by_source_id[row[0]] for row in result.all()}


async def resolve_calendar_source(
    connection_id: uuid.UUID, raw_data: Dict[str, Any],
) -> tuple[uuid.UUID, Optional[datetime]]:
    """No DB write any more - see this module's docstring. Returns
    (source_id, reference_time); registered as the calendar connector's
    persist_fn (see connectors/calendar.py), called by
    sync/steps.py's PersistSourceRow, which also does reschedule
    detection (see detect_reschedule below) using this same
    reference_time against the previously-stored one.
    """
    source_id = calendar_source_id(connection_id, raw_data["calendar_id"], raw_data["google_event_id"])
    return source_id, _parse_event_time(raw_data.get("start_time"))


def detect_reschedule(
    connector_type: str,
    existing_document: Optional[IngestionDocument],
    new_reference_time: Optional[datetime],
) -> Optional[datetime]:
    """Calendar-only: the previous start_time, when this sync's start_time
    for the same event genuinely changed since the last one - see
    sync/steps.py's WriteSupersedesEdge, the only reader. The previous
    value comes from the existing IngestionDocument's doc_metadata
    (processors/calendar.py writes 'start_time' there, the same raw
    string _parse_event_time already knows how to parse) - this must be
    called with the document as it was *before* this sync's
    upsert_ingestion_document call overwrites doc_metadata (see
    PersistSourceRow, which reads it for exactly this reason before
    RecordIngestionDocument runs).
    """
    if connector_type != "calendar" or existing_document is None or new_reference_time is None:
        return None
    previous_raw = (existing_document.doc_metadata or {}).get("start_time")
    if not previous_raw:
        return None
    previous = _parse_event_time(previous_raw)
    if previous and previous != new_reference_time:
        return previous
    return None


def _parse_event_time(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    # All-day events carry a bare date ("2026-03-05"), timed events an RFC3339
    # datetime - both parse fine via fromisoformat once a synthetic time is added.
    if len(value) == 10:
        value = f"{value}T00:00:00"
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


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
    wi_producer/sync/runner.py, which uses this to decide whether an item
    needs any more work before doing the slow S3/Neo4j calls).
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
    content_location: str,
    doc_metadata: Optional[Dict[str, Any]] = None,
) -> IngestionDocument:
    """Record a content_hash/content_location that's already durable in
    cold storage by the time this is called - a fast, Postgres-only write
    that never uploads anything and never waits on a slow external call.

    Clears graphiti_episode_uuid when content actually changed (a new
    version needs a new episode) or when creating a fresh row (starts
    ungraphed) - callers use that as the "does this still need the graph
    step" signal (see get_ingestion_document's caller in
    wi_producer/sync/runner.py), which is also what makes a crash between
    this call and mark_graphiti_episode_synced safely resumable: the next
    attempt sees the hash/location already saved, an empty
    graphiti_episode_uuid, and knows to redo only the graph step, not
    re-fetch or re-upload.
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
            content_location=content_location,
            doc_metadata=doc_metadata or {},
        )
        session.add(document)
    else:
        document.content_hash = content_hash
        document.content_location = content_location
        document.doc_metadata = doc_metadata or {}
        document.version += 1
        document.graphiti_episode_uuid = None

    await session.flush()
    return document


async def mark_graphiti_episode_synced(
    session: AsyncSession,
    document_id: uuid.UUID,
    episode_uuid: str,
) -> None:
    """Record which Graphiti episode a document became, once add_episode
    has already succeeded - a standalone fast write, deliberately not
    sharing a transaction with the slow Neo4j/LLM call that produced
    episode_uuid (see wi_producer/sync/runner.py).
    """
    document = await session.get(IngestionDocument, document_id)
    if document is not None:
        document.graphiti_episode_uuid = episode_uuid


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
    wi_producer/main.py's POST /sync/cancel/{user_id} (via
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


async def save_sync_state(
    connection_id: uuid.UUID,
    connector_type: str,
    sync_state: Dict[str, Any],
) -> None:
    """Persist sync state so the next incremental run resumes from here.

    Only call this after a fully successful pass - see
    wi_producer/sync/runner.py's sync_connector for why advancing the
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
) -> None:
    """Record a push-notification subscription's own state (Gmail
    users.watch()'s expiration, or - once built - a Calendar channel's
    id/resourceId), separate from save_sync_state's checkpoint fields so
    registering/renewing a watch never has to touch (or risk clobbering)
    sync_token.
    """
    async with db_manager.session() as session:
        row = await _get_sync_state_row(session, connection_id, connector_type)
        if row is None:
            row = _new_sync_state_row(connection_id, connector_type)
            session.add(row)
        row.channel_expiration_at = expiration_at
        row.channel_id = channel_id
        row.channel_resource_id = channel_resource_id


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
    wi_producer.sync.connections.initialize_connectors."""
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
    telling wi_producer to stop watching it), so filtering to ACTIVE here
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
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection)
            .where(
                GoogleConnection.google_email == google_email,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
            .order_by(GoogleConnection.connected_at.asc())
        )
        matches = list(result.scalars().all())
        if len(matches) > 1:
            logger.warning(
                "multiple active connections share google_email=%s (%s) - using the oldest",
                google_email, [str(c.id) for c in matches],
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
    """Keeps GoogleConnection.earliest_gmail_at/earliest_calendar_at as a
    running minimum - called from sync/steps.py's RecordIngestionDocument
    once per newly-recorded document. See wi_answer_query's
    CheckDataCompleteness (and wi_demo's copy), the only reader - this
    replaced a live MIN() scan over gmail_messages/calendar_events once
    those tables were dropped.
    """
    if reference_time is None or connector_type not in ("gmail", "calendar"):
        return
    column = "earliest_gmail_at" if connector_type == "gmail" else "earliest_calendar_at"
    conn = await session.get(GoogleConnection, connection_id)
    if conn is None:
        return
    current = getattr(conn, column)
    if current is None or reference_time < current:
        setattr(conn, column, reference_time)


# --- 6. Topic links ------------------------------------------------------------

async def record_topic_links(
    user_id: uuid.UUID,
    connection_id: uuid.UUID,
    connector_type: str,
    raw_item_id: str,
    occurred_at: datetime,
    topics: List[Tuple[str, str]],
) -> None:
    """Upsert one topic_links row per (topic, category) pair extracted for
    one item - on_conflict_do_nothing on (connection_id, raw_item_id,
    topic) makes this safe to call again for the same item (an
    incremental re-sync of an unchanged item) without duplicating rows.
    """
    async with db_manager.session() as session:
        for topic, category in topics:
            stmt = pg_insert(TopicLink).values(
                user_id=user_id,
                connection_id=connection_id,
                raw_item_id=raw_item_id,
                connector_type=connector_type,
                topic=topic,
                category=category,
                occurred_at=occurred_at,
            ).on_conflict_do_nothing(
                index_elements=["connection_id", "raw_item_id", "topic"],
            )
            await session.execute(stmt)
