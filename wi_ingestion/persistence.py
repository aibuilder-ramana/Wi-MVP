"""Every Postgres read/write wi_ingestion's pipeline needs, centralized
here rather than scattered across main.py/connectors/sync - every other
module in this service calls these functions instead of writing its own
SQLAlchemy query. Six groups, in order below:

1. Source rows (Gmail/Calendar) - every write here is an upsert keyed by
   the source's own unique constraint, so re-fetching the same item
   (expected on every incremental sync) updates it in place instead of
   erroring or duplicating. Postgres holds metadata only -
   sender/subject/timestamps/checkpoints, never raw email/event bodies.
   The one piece of content this pipeline archives at all - the
   normalized text handed to Graphiti - lives in cold storage
   (wi_data_access.storage), with Postgres holding just its content_hash
   (for dedup) and content_location (the S3 key). See
   GraphService.add_episode in wi_data_access.graphiti, called from
   pipeline.py once a document here is new or changed.
2. Ingestion documents - tracks whether a source row's content has been
   pushed to the graph yet.
3. Sync jobs - one durable, queryable row per sync attempt.
4. Connector checkpoints (ConnectorSyncState) - the provider-native
   tokens (Gmail historyId, Calendar syncToken) marking how far a
   connector has gotten. Kept separate from sync jobs - a checkpoint is
   "where to resume from," a SyncJob is "what happened on one attempt."
5. Google connections - active-connection lookups the
   scheduler/connection-setup code needs.
6. Topic links - the topic_links upsert for wi_ingestion's per-item topic
   extraction.
"""
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from wi_data_access.models import (
    CalendarEvent,
    ConnectorSyncState,
    GmailMessage,
    GmailThread,
    GoogleConnection,
    GoogleConnectionStatus,
    IngestionDocument,
    SourceType,
    SyncJob,
    TopicLink,
)
from wi_data_access.utils.database import db_manager

# --- 1. Source rows (Gmail/Calendar) ---------------------------------------

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _parse_address(header: str) -> Optional[str]:
    """Extract the bare email address out of a `Name <email>` style header."""
    match = _EMAIL_RE.search(header or "")
    return match.group(0) if match else None


def _parse_address_list(header: str) -> List[str]:
    if not header:
        return []
    return [addr for part in header.split(",") if (addr := _parse_address(part))]


async def persist_gmail_message(
    session: AsyncSession,
    user_id: uuid.UUID,
    connection_id: uuid.UUID,
    raw_data: Dict[str, Any],
) -> tuple[GmailMessage, bool, datetime]:
    """Upsert the thread and message rows for one fetched Gmail message.

    Returns (message, is_new, reference_time) - callers use is_new for
    created-vs-updated counts on the SyncJob record, and reference_time as
    the episode's timestamp in the knowledge graph.
    """
    thread_result = await session.execute(
        select(GmailThread).where(
            GmailThread.connection_id == connection_id,
            GmailThread.google_thread_id == raw_data.get("thread_id", ""),
        )
    )
    thread = thread_result.scalar_one_or_none()
    internal_date = datetime.fromisoformat(raw_data["internal_date"])
    if thread is None:
        thread = GmailThread(
            user_id=user_id,
            connection_id=connection_id,
            google_thread_id=raw_data.get("thread_id", ""),
        )
        try:
            # A SAVEPOINT, not the outer transaction - sync/runner.py now
            # processes several items concurrently (item_concurrency), so
            # two messages from the same thread can both see no existing
            # thread row above and both attempt this insert. The unique
            # constraint on (connection_id, google_thread_id) catches the
            # loser; on a real conflict-free path this savepoint just
            # commits along with everything else, no extra round trip.
            async with session.begin_nested():
                session.add(thread)
                await session.flush()  # assigns thread.id for the message FK below
        except IntegrityError:
            thread_result = await session.execute(
                select(GmailThread).where(
                    GmailThread.connection_id == connection_id,
                    GmailThread.google_thread_id == raw_data.get("thread_id", ""),
                )
            )
            thread = thread_result.scalar_one()
    thread.subject = raw_data.get("subject") or thread.subject
    thread.snippet = raw_data.get("snippet") or thread.snippet
    thread.labels = raw_data.get("labels", [])
    if thread.last_message_at is None or internal_date > thread.last_message_at:
        thread.last_message_at = internal_date

    message_result = await session.execute(
        select(GmailMessage).where(
            GmailMessage.connection_id == connection_id,
            GmailMessage.google_message_id == raw_data["id"],
        )
    )
    message = message_result.scalar_one_or_none()
    is_new_message = message is None
    if is_new_message:
        message = GmailMessage(
            thread_id=thread.id,
            connection_id=connection_id,
            google_message_id=raw_data["id"],
        )
        session.add(message)

    message.google_history_id = raw_data.get("history_id", "") or message.google_history_id or ""
    message.sender_email = _parse_address(raw_data.get("from", "")) or ""
    message.sender_name = (raw_data.get("from", "").split("<")[0].strip().strip('"')) or None
    message.recipients = _parse_address_list(raw_data.get("to", ""))
    message.cc = _parse_address_list(raw_data.get("cc", ""))
    message.bcc = []
    message.subject = raw_data.get("subject")
    message.internal_date = internal_date
    message.labels = raw_data.get("labels", [])

    if is_new_message:
        thread.message_count = (thread.message_count or 0) + 1
    await session.flush()  # assigns message.id for the caller's IngestionDocument link
    return message, is_new_message, message.internal_date


async def get_fully_ingested_gmail_message_ids(
    session: AsyncSession, connection_id: uuid.UUID, google_message_ids: List[str],
) -> set[str]:
    """Which of these message IDs already have a completed graph episode -
    safe to skip re-fetching entirely, not just re-processing, since Gmail
    messages are immutable once received. Only requires gmail.readonly
    (messages.list already returned these IDs) - this is a local dedup
    check, not an extra Gmail API scope/call.

    Deliberately checks graphiti_episode_uuid IS NOT NULL, not just "a
    GmailMessage row exists" - a row can exist from a sync that persisted
    the source row and then crashed before completing graph ingestion, and
    that message still needs its full content re-fetched to finish.
    """
    if not google_message_ids:
        return set()
    result = await session.execute(
        select(GmailMessage.google_message_id)
        .join(
            IngestionDocument,
            (IngestionDocument.source_type == SourceType.GMAIL_MESSAGE)
            & (IngestionDocument.source_id == GmailMessage.id),
        )
        .where(
            GmailMessage.connection_id == connection_id,
            GmailMessage.google_message_id.in_(google_message_ids),
            IngestionDocument.graphiti_episode_uuid.is_not(None),
        )
    )
    return {row[0] for row in result.all()}


async def persist_calendar_event(
    session: AsyncSession,
    user_id: uuid.UUID,
    connection_id: uuid.UUID,
    raw_data: Dict[str, Any],
) -> tuple[CalendarEvent, bool, Optional[datetime]]:
    """Upsert the row for one fetched Calendar event.

    Returns (event, is_new, reference_time) - callers use is_new for
    created-vs-updated counts on the SyncJob record, and reference_time as
    the episode's timestamp in the knowledge graph.
    """
    result = await session.execute(
        select(CalendarEvent).where(
            CalendarEvent.connection_id == connection_id,
            CalendarEvent.calendar_id == raw_data["calendar_id"],
            CalendarEvent.google_event_id == raw_data["google_event_id"],
        )
    )
    event = result.scalar_one_or_none()
    is_new_event = event is None
    if is_new_event:
        event = CalendarEvent(
            user_id=user_id,
            connection_id=connection_id,
            calendar_id=raw_data["calendar_id"],
            google_event_id=raw_data["google_event_id"],
        )
        session.add(event)

    previous_start_time = event.start_time if not is_new_event else None

    event.google_etag = raw_data.get("google_etag")
    event.status = raw_data.get("status", "CONFIRMED")
    event.title = raw_data.get("title")
    event.location = raw_data.get("location")
    event.start_time = _parse_event_time(raw_data.get("start_time"))
    # Stashed on the instance rather than added to this function's return
    # tuple, which PersistSourceRow unpacks generically for every connector
    # type (gmail/calendar) - changing that shared shape to carry one
    # calendar-only field would ripple into connectors that have nothing to
    # do with reschedules. See wi_ingestion/sync/steps.py's
    # WriteSupersedesEdge for the only reader of this attribute.
    if previous_start_time and event.start_time and previous_start_time != event.start_time:
        event._rescheduled_from = previous_start_time
    event.end_time = _parse_event_time(raw_data.get("end_time"))
    event.timezone = raw_data.get("timezone")
    event.is_all_day = bool(raw_data.get("is_all_day"))
    event.organizer_email = raw_data.get("organizer_email")
    event.html_link = raw_data.get("html_link")
    event.recurrence = raw_data.get("recurrence") or None
    event.attendees = raw_data.get("attendees") or None
    if raw_data.get("google_updated_at"):
        event.google_updated_at = _parse_event_time(raw_data["google_updated_at"])
    await session.flush()  # assigns event.id for the caller's IngestionDocument link
    return event, is_new_event, event.start_time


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
    wi_ingestion/sync/runner.py, which uses this to decide whether an item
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
    wi_ingestion/sync/runner.py), which is also what makes a crash between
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
    episode_uuid (see wi_ingestion/sync/runner.py).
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
    wi_ingestion/main.py's POST /sync/cancel/{user_id} (via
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
    wi_ingestion/sync/runner.py's sync_connector for why advancing the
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
    wi_ingestion.sync.connections.initialize_connectors."""
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.user_id == user_id,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
        )
        return list(result.scalars().all())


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
