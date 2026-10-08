"""Ingestion Pipeline - Main entry point with API routes."""
import asyncio
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional
from datetime import datetime, timedelta, timezone
import uuid

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import base64
from email.mime.text import MIMEText

from sqlalchemy import select

from .config import get_settings
from wi_data_access.auth import GoogleOAuthManager
from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import Base, GoogleConnection, GoogleConnectionStatus, User
from wi_data_access.utils.database import db_manager, get_db
from wi_data_access.utils.endpoint_logging import install_endpoint_logging
from wi_data_access.utils.logging import configure_logging
from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user
from sqlalchemy.ext.asyncio import AsyncSession

from .orchestration.pipeline import IngestionPipeline
from .connectors.base import ConnectorRegistry
from wi_data_access.graphiti.ontology import ENTITY_TYPES
from llm_gateway.clients import build_client

import logging

configure_logging("wi-ingestion")
logger = logging.getLogger("wi_ingestion")

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager.

    Schema is Alembic's job now (run as a deploy/release step), not
    something a service creates for itself on boot - db_manager.create_tables()
    used to run here, which works fine on a from-scratch database but
    silently diverges from migration history the moment a real ALTER
    (not just a new table) is needed, and collides with alembic upgrade
    if it's ever run against the same already-booted database.
    """
    # Startup
    await get_graph_service().initialize()
    yield
    # Shutdown
    await get_graph_service().close()
    await db_manager.close()


app = FastAPI(
    title="Ingestion Pipeline",
    description="Gmail/Calendar ingestion into the Graphiti temporal knowledge graph",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

install_endpoint_logging(app, "wi-ingestion")


@app.exception_handler(Exception)
async def log_unhandled_exception(request: Request, exc: Exception):
    logger.error(
        "unhandled exception", exc_info=exc,
        extra={"path": request.url.path, "method": request.method},
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


# Request/Response models
class SyncRequest(BaseModel):
    user_id: str
    connector_types: Optional[List[str]] = None
    full_sync: bool = False
    # For /sync/full: either pass from_date/to_date explicitly, or max_days
    # as a convenience and this API resolves it to an absolute window
    # against the current time - this is the one place allowed to do that
    # translation. Everything past this endpoint (the queue, the worker,
    # the pipeline) only ever sees the resulting absolute dates.
    from_date: Optional[datetime] = None
    to_date: Optional[datetime] = None
    max_days: Optional[int] = None


class CancelSyncRequest(BaseModel):
    connector_types: Optional[List[str]] = None


class SyncResponse(BaseModel):
    status: str
    results: Dict
    timestamp: datetime


# Health check
@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "ingestion-pipeline"}


# Ingestion endpoints - run the sync directly, in-process, via
# BackgroundTasks: the HTTP request returns immediately (202-style
# "accepted"), the actual work happens after the response is sent. There is
# no queue behind this - a crash mid-sync means the caller (wi_web_service
# on connect, the scheduler, or the future agent) needs to notice via
# /sync/status and retry if it cares, rather than a message being
# automatically redelivered.
async def _run_incremental_sync(user_id: uuid.UUID, connector_types: List[str]) -> None:
    try:
        pipeline = IngestionPipeline()
        connections = await pipeline.load_active_connections(user_id)
        await pipeline.initialize_connectors(user_id, connections)
        await pipeline.run_incremental_sync(user_id, connector_types=connector_types)
        logger.info("incremental sync finished for user=%s connector_types=%s", user_id, connector_types)
    except Exception:
        logger.exception("incremental sync crashed for user=%s connector_types=%s", user_id, connector_types)


async def _run_full_sync(
    user_id: uuid.UUID, connector_types: List[str], from_date: datetime, to_date: datetime,
) -> None:
    try:
        pipeline = IngestionPipeline()
        connections = await pipeline.load_active_connections(user_id)
        await pipeline.initialize_connectors(user_id, connections)
        await pipeline.run_full_sync(
            user_id, from_date=from_date, to_date=to_date, connector_types=connector_types,
        )
        logger.info("full sync finished for user=%s connector_types=%s", user_id, connector_types)
    except Exception:
        logger.exception("full sync crashed for user=%s connector_types=%s", user_id, connector_types)
        return

    # Entity-resolution backfill (see wi_data_access/graphiti/
    # resolution_backfill.py) - cleans up any already-fragmented nodes
    # from this sync, piggybacking on the full sync's own existing daily
    # cadence rather than needing separate scheduling infra. Never allowed
    # to affect the sync's own success/failure - this is strictly
    # additive cleanup, same "never a hard dependency" principle as the
    # topic-extraction step.
    try:
        from wi_data_access.graphiti.resolution_backfill import run_backfill_all_labels
        backfill_results = await run_backfill_all_labels(user_id)
        logger.info("entity-resolution backfill finished for user=%s: %s", user_id, backfill_results)
    except Exception:
        logger.exception("entity-resolution backfill crashed for user=%s", user_id)


@app.post("/sync/incremental", response_model=SyncResponse)
async def incremental_sync(request: SyncRequest, background_tasks: BackgroundTasks):
    """Kick off an incremental sync for each requested connector type.

    Returns immediately; check /sync/status/{user_id} for progress/result.
    """
    user_id = uuid.UUID(request.user_id)
    connector_types = request.connector_types or ConnectorRegistry.list_registered()

    background_tasks.add_task(_run_incremental_sync, user_id, connector_types)

    return SyncResponse(
        status="accepted",
        results={"message": "Incremental sync started", "connector_types": connector_types},
        timestamp=datetime.utcnow()
    )


@app.post("/sync/full", response_model=SyncResponse)
async def full_sync(request: SyncRequest, background_tasks: BackgroundTasks):
    """Kick off a full resync for each requested connector type.

    Resolves to_date/from_date here, at the API boundary, if the caller
    passed max_days instead of explicit dates - the pipeline itself only
    ever deals in absolute dates, never "now" or a day count. Returns
    immediately; check /sync/status/{user_id} for progress/result.
    """
    user_id = uuid.UUID(request.user_id)
    connector_types = request.connector_types or ConnectorRegistry.list_registered()

    to_date = request.to_date or datetime.now(timezone.utc)
    if request.from_date:
        from_date = request.from_date
    else:
        max_days = request.max_days or get_data_access_settings().ingestion.default_full_sync_days
        from_date = to_date - timedelta(days=max_days)

    background_tasks.add_task(_run_full_sync, user_id, connector_types, from_date, to_date)

    return SyncResponse(
        status="accepted",
        results={
            "message": "Full sync started",
            "from_date": from_date.isoformat(),
            "to_date": to_date.isoformat(),
            "connector_types": connector_types,
        },
        timestamp=datetime.utcnow()
    )


@app.post("/sync/cancel/{user_id}")
async def cancel_sync(user_id: str, request: Optional[CancelSyncRequest] = None):
    """Requests cancellation of whichever sync(s) are currently RUNNING for
    this user (optionally scoped to connector_types). Sets cancel_requested
    on the matching sync_jobs row(s) - SyncRunner.sync_connector polls this
    between items and stops pulling new ones once it sees it, letting
    already-dispatched items finish (see sync/runner.py). Not instant: the
    job only actually finalizes as CANCELLED once the runner next checks.
    """
    from sqlalchemy import select, update
    from wi_data_access.models import SyncJob

    user_uuid = uuid.UUID(user_id)
    connector_types = (request or CancelSyncRequest()).connector_types

    async with db_manager.session() as session:
        conditions = [SyncJob.user_id == user_uuid, SyncJob.status == "RUNNING"]
        if connector_types:
            conditions.append(SyncJob.resource_type.in_([c.upper() for c in connector_types]))

        result = await session.execute(select(SyncJob.id, SyncJob.resource_type).where(*conditions))
        matched = result.all()
        if matched:
            await session.execute(
                update(SyncJob).where(SyncJob.id.in_([row[0] for row in matched])).values(cancel_requested=True)
            )

    return {
        "user_id": user_id,
        "cancelled_job_ids": [str(row[0]) for row in matched],
        "resource_types": [row[1] for row in matched],
    }


@app.get("/sync/status/{user_id}")
async def get_sync_status(user_id: str):
    """Return the most recent sync job per resource type for this user."""
    from sqlalchemy import select
    from wi_data_access.models import SyncJob

    user_uuid = uuid.UUID(user_id)
    async with db_manager.session() as session:
        result = await session.execute(
            select(SyncJob)
            .where(SyncJob.user_id == user_uuid)
            .order_by(SyncJob.resource_type, SyncJob.created_at.desc())
        )
        jobs = result.scalars().all()

    latest_by_resource: Dict[str, Any] = {}
    for job in jobs:
        if job.resource_type in latest_by_resource:
            continue
        latest_by_resource[job.resource_type] = {
            "job_id": str(job.id),
            "sync_type": job.sync_type,
            "status": job.status,
            "started_at": job.started_at.isoformat() if job.started_at else None,
            "completed_at": job.completed_at.isoformat() if job.completed_at else None,
            "records_processed": job.records_processed,
            "records_created": job.records_created,
            "records_updated": job.records_updated,
            "error_message": job.error_message,
        }

    return {"user_id": user_id, "connectors": latest_by_resource}


@app.delete("/users/{user_id}/graph")
async def delete_user_graph(user_id: str):
    """Wipes everything this user's episodes/entities/edges/communities
    hold in Neo4j - called by wi_web_service's account-deletion endpoint,
    since wi_web_service has no direct GraphService/Neo4j access itself.
    """
    await get_graph_service().delete_user(uuid.UUID(user_id))
    return {"status": "deleted"}


class SeedSampleDataRequest(BaseModel):
    # Either identifies the user - user_id for callers that already know it
    # (e.g. wi_web_service's own signed-in-user flows, which may have no
    # reliable User.email to look up), email for admin/manual calls.
    email: Optional[str] = None
    user_id: Optional[str] = None


async def _resolve_user(session: AsyncSession, body: "SeedSampleDataRequest") -> User:
    if body.user_id:
        user = await session.get(User, uuid.UUID(body.user_id))
    elif body.email:
        result = await session.execute(select(User).where(User.email == body.email))
        user = result.scalars().first()
    else:
        raise HTTPException(status_code=400, detail="email or user_id is required")
    if user is None:
        raise HTTPException(status_code=404, detail=f"No user found for {body.user_id or body.email}")
    return user


# Each item's own real connector-type convention (see step05_push_to_graph.py:
# source_description=f"{connector_type} via Wi ingestion", and
# processors/calendar.py: title=f"Calendar Event: {title}") - a demo
# account's whole point is to "look and behave exactly like a real,
# isolated account" (see seed_sample_data's docstring), but until 2026-09
# every sample item shared one made-up "synthetic sample data" tag and the
# calendar item used its own "Calendar: " prefix instead of the real
# "Calendar Event: " one. Both were invisible in a quick look (the free-
# text pipeline can still find anything by rough semantic match), but they
# silently broke every structured (code-computed count/date/attendee)
# domain built later, which all key off these exact real conventions -
# confirmed 2026-09: "what are my upcoming meetings" and a near-identical
# rephrasing gave different, partly-wrong answers because neither
# recognized this demo data as calendar content at all, and both silently
# fell back to the less precise free-text path instead.
def _sample_episodes(now: datetime) -> List[Dict[str, Any]]:
    return [
        {
            "name": "Flight confirmation - SFO to JFK",
            "connector_type": "gmail",
            "body": (
                "Subject: Your flight confirmation - Delta DL1421\n"
                "From: noreply@delta.com\n\n"
                "Hi, this confirms your upcoming flight.\n"
                "Delta DL1421, San Francisco (SFO) to New York (JFK).\n"
                "Departure: Oct 14, 2026, 8:05 AM. Arrival: 4:32 PM.\n"
                "Confirmation code: WZQXRT. Seat 14C, Economy.\n"
            ),
            "reference_time": now - timedelta(days=2),
        },
        {
            "name": "Invoice from Acme Corp",
            "connector_type": "gmail",
            "body": (
                "Subject: Invoice #4471 from Acme Corp - $2,400 due\n"
                "From: billing@acmecorp.com\n\n"
                "Invoice #4471 for consulting services rendered in September.\n"
                "Amount due: $2,400.00. Due date: October 5, 2026.\n"
                "Please remit payment to the account on file.\n"
            ),
            "reference_time": now - timedelta(days=5),
        },
        {
            "name": "Team meeting notes - Q3 planning",
            "connector_type": "gmail",
            "body": (
                "Subject: Notes - Q3 planning sync\n"
                "From: priya.sharma@company.com\n\n"
                "Recap from today's Q3 planning meeting with the team.\n"
                "Priya Sharma will own the roadmap doc. Launch target moved to "
                "Nov 3. Budget approved for two additional engineers.\n"
                "Next sync: same time next week.\n"
            ),
            "reference_time": now - timedelta(days=1),
        },
        {
            "name": "Dentist appointment reminder",
            "connector_type": "gmail",
            "body": (
                "Subject: Appointment reminder - Dr. Chen's office\n"
                "From: reminders@brightsmiledental.com\n\n"
                "This is a reminder of your upcoming dental cleaning "
                "appointment with Dr. Chen on October 3, 2026 at 2:00 PM.\n"
                "Location: Bright Smile Dental, 220 Market St.\n"
            ),
            "reference_time": now - timedelta(hours=6),
        },
        {
            "name": "Rent payment reminder",
            "connector_type": "gmail",
            "body": (
                "Subject: Rent due October 1st\n"
                "From: management@parkviewapartments.com\n\n"
                "This is a reminder that your rent of $1,850.00 is due "
                "October 1, 2026. Please pay through the tenant portal to "
                "avoid a late fee.\n"
            ),
            "reference_time": now - timedelta(days=3),
        },
        {
            "name": "Calendar Event: 1:1 with manager",
            "connector_type": "calendar",
            "body": (
                "Meeting: 1:1 with manager\n"
                "Organizer: you\n"
                "Attendees: Sarah Kim <sarah.kim@company.com>\n"
                "Start: 2026-10-06T10:00:00+00:00\n"
                "End: 2026-10-06T10:30:00+00:00\n\n"
                "Weekly one-on-one sync. Agenda: Q3 planning follow-up, "
                "performance review timeline, project blockers.\n"
            ),
            "reference_time": now - timedelta(hours=12),
        },
    ]


_SAMPLE_DATA_CONNECTOR_TYPES = ("gmail", "calendar")


@app.post("/admin/seed-sample-data")
async def seed_sample_data(body: SeedSampleDataRequest):
    """Injects a handful of synthetic emails/calendar-style episodes for an
    existing user, straight into the graph - the same add_episode call the
    real pipeline's step05 makes, just skipping the Gmail/Calendar API and
    the Postgres source-row mirror entirely (the query pipeline only ever
    reads the graph - see wi_super_root/query/steps - so that's all a demo
    account needs). Not reachable from outside Railway's private network;
    see wi_web_service's admin-token-gated proxy for the public path.
    """
    async with db_manager.session() as session:
        user = await _resolve_user(session, body)

    graph = get_graph_service()
    await graph.initialize()
    now = datetime.now(timezone.utc)
    seeded = 0
    for episode in _sample_episodes(now):
        await graph.add_episode(
            user_id=user.id,
            name=episode["name"],
            episode_body=episode["body"],
            source_description=f"{episode['connector_type']} via Wi ingestion",
            reference_time=episode["reference_time"],
        )
        seeded += 1
    return {"status": "seeded", "user_id": str(user.id), "episodes": seeded}


@app.post("/admin/undo-seed-sample-data")
async def undo_seed_sample_data(body: SeedSampleDataRequest):
    """Removes exactly what POST /admin/seed-sample-data added for this
    user (matched by source_description) and nothing else - real episodes
    from an actual Gmail/Calendar sync are untouched, including any
    entities/edges they share with the removed synthetic episodes (only
    entities orphaned by the removal are cleaned up).
    """
    async with db_manager.session() as session:
        user = await _resolve_user(session, body)

    graph = get_graph_service()
    await graph.initialize()
    # One call per connector type used in _sample_episodes (see its own
    # source_description convention) - a demo account never has any other
    # episodes in its graph at all (no real sync is ever triggered for
    # one), so deleting by these two real, shared conventions can never
    # touch anything besides exactly what this endpoint's own seeding added.
    totals: Dict[str, int] = {}
    for connector_type in _SAMPLE_DATA_CONNECTOR_TYPES:
        result = await graph.delete_episodes_by_source_description(
            user.id, f"{connector_type} via Wi ingestion",
        )
        for key, value in result.items():
            totals[key] = totals.get(key, 0) + value
    return {"status": "undone", "user_id": str(user.id), **totals}


_CONTACTS_SCOPE = "https://www.googleapis.com/auth/contacts"


def _sample_gmail_raw_messages() -> List[Dict[str, str]]:
    """(from, subject, body) for each synthetic message - kept as plain
    MIMEText, inserted via messages.insert (not .send), which just adds a
    fully-formed message straight into the mailbox with no outbound
    delivery, no real recipient, and no sender-verification requirement -
    the standard approach for mail-migration-style tools.
    """
    return [
        {
            "from": "noreply@delta.com", "subject": "Your flight confirmation - Delta DL1421",
            "body": (
                "This confirms your upcoming flight.\n\n"
                "Delta DL1421, San Francisco (SFO) to New York (JFK).\n"
                "Departure: Oct 14, 2026, 8:05 AM. Arrival: 4:32 PM.\n"
                "Confirmation code: WZQXRT. Seat 14C, Economy."
            ),
        },
        {
            "from": "billing@acmecorp.com", "subject": "Invoice #4471 from Acme Corp - $2,400 due",
            "body": (
                "Invoice #4471 for consulting services rendered in September.\n"
                "Amount due: $2,400.00. Due date: October 5, 2026."
            ),
        },
        {
            "from": "priya.sharma@company.com", "subject": "Notes - Q3 planning sync",
            "body": (
                "Recap from today's Q3 planning meeting with the team.\n"
                "Priya Sharma will own the roadmap doc. Launch target moved to Nov 3.\n"
                "Budget approved for two additional engineers."
            ),
        },
        {
            "from": "reminders@brightsmiledental.com", "subject": "Appointment reminder - Dr. Chen's office",
            "body": (
                "Reminder of your upcoming dental cleaning appointment with "
                "Dr. Chen on October 3, 2026 at 2:00 PM.\n"
                "Location: Bright Smile Dental, 220 Market St."
            ),
        },
        {
            "from": "management@parkviewapartments.com", "subject": "Rent due October 1st",
            "body": (
                "Reminder that your rent of $1,850.00 is due October 1, 2026.\n"
                "Please pay through the tenant portal to avoid a late fee."
            ),
        },
    ]


def _sample_calendar_events(now: datetime) -> List[Dict[str, Any]]:
    def _event(summary: str, days_from_now: int, hour: int, minutes: int, location: str = "") -> Dict[str, Any]:
        start = (now + timedelta(days=days_from_now)).replace(hour=hour, minute=0, second=0, microsecond=0)
        return {
            "summary": summary,
            "location": location,
            "start": {"dateTime": start.isoformat(), "timeZone": "UTC"},
            "end": {"dateTime": (start + timedelta(minutes=minutes)).isoformat(), "timeZone": "UTC"},
        }

    return [
        _event("Dentist appointment - Dr. Chen", 11, 14, 60, "Bright Smile Dental, 220 Market St"),
        _event("1:1 with Sarah Kim", 14, 10, 30),
        _event("Q3 planning follow-up sync", 7, 15, 45),
    ]


def _sample_contacts() -> List[Dict[str, Any]]:
    def _contact(given: str, family: str, email: str, phone: str) -> Dict[str, Any]:
        return {
            "names": [{"givenName": given, "familyName": family}],
            "emailAddresses": [{"value": email}],
            "phoneNumbers": [{"value": phone}],
        }

    return [
        _contact("Priya", "Sharma", "priya.sharma@company.com", "+1-415-555-0148"),
        _contact("Sarah", "Kim", "sarah.kim@company.com", "+1-415-555-0172"),
        _contact("", "Dr. Chen", "reminders@brightsmiledental.com", "+1-415-555-0199"),
    ]


class SeedRealGoogleDataRequest(BaseModel):
    email: str


@app.post("/admin/seed-real-google-data")
async def seed_real_google_data(body: SeedRealGoogleDataRequest):
    """Writes real synthetic content into the user's actual connected
    Google account - real Gmail messages (via messages.insert, not send -
    no outbound delivery), real Calendar events, and real Contacts if the
    connection has been granted the contacts scope (added alongside this
    endpoint; an already-connected account needs to reconnect Google to
    pick it up - see AVAILABLE_SOURCES in wi_web_service/auth/oauth.py).
    Distinct from /admin/seed-sample-data, which writes straight into this
    app's own knowledge graph and touches nothing in Google.
    """
    async with db_manager.session() as session:
        result = await session.execute(select(User).where(User.email == body.email))
        user = result.scalars().first()
        if user is None:
            raise HTTPException(status_code=404, detail=f"No user found with email {body.email}")

        conn_result = await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.user_id == user.id,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
        )
        connection = conn_result.scalars().first()
    if connection is None:
        raise HTTPException(status_code=404, detail="No active Google connection for this user")

    oauth_manager = GoogleOAuthManager()
    token_data = await oauth_manager.refresh_access_token(
        connection.id, connection.encrypted_refresh_token, connection.granted_scopes,
    )
    if token_data is None:
        raise HTTPException(status_code=502, detail="Could not refresh this account's Google access token")
    access_token = token_data["access_token"]

    now = datetime.now(timezone.utc)
    gmail_written = 0
    calendar_written = 0
    contacts_written = 0
    contacts_skipped_reason = None

    gmail_service = oauth_manager.build_service(connection, access_token, "gmail", "v1")
    for item in _sample_gmail_raw_messages():
        mime = MIMEText(item["body"])
        mime["From"] = item["from"]
        mime["Subject"] = item["subject"]
        raw = base64.urlsafe_b64encode(mime.as_bytes()).decode("utf-8")
        gmail_service.users().messages().insert(
            userId="me", body={"raw": raw, "labelIds": ["INBOX", "UNREAD"]},
        ).execute()
        gmail_written += 1

    calendar_service = oauth_manager.build_service(connection, access_token, "calendar", "v3")
    for event in _sample_calendar_events(now):
        calendar_service.events().insert(calendarId="primary", body=event).execute()
        calendar_written += 1

    if _CONTACTS_SCOPE in connection.granted_scopes:
        people_service = oauth_manager.build_service(connection, access_token, "people", "v1")
        for contact in _sample_contacts():
            people_service.people().createContact(
                body=contact, personFields="names,emailAddresses,phoneNumbers",
            ).execute()
            contacts_written += 1
    else:
        contacts_skipped_reason = (
            "Contacts scope not granted on this connection - reconnect Google "
            "(disconnect then /connect/google again) to grant it, then retry."
        )

    return {
        "status": "seeded",
        "user_id": str(user.id),
        "gmail_messages": gmail_written,
        "calendar_events": calendar_written,
        "contacts": contacts_written,
        "contacts_skipped_reason": contacts_skipped_reason,
    }


@app.get("/graph/stats")
async def graph_stats(user_id: Optional[str] = None):
    group_id = group_id_for_user(uuid.UUID(user_id)) if user_id else None
    return await get_graph_service().get_graph_stats(group_id=group_id)


@app.get("/graph/ontology-gaps")
async def graph_ontology_gaps(limit: int = 20, user_id: Optional[str] = None):
    group_id = group_id_for_user(uuid.UUID(user_id)) if user_id else None
    gaps = await get_graph_service().get_ontology_gaps(limit=limit, group_id=group_id)
    gaps["known_entity_types"] = list(ENTITY_TYPES.keys())
    return gaps


class ReclassifyRequest(BaseModel):
    entity_uuids: List[str]
    new_type: str


@app.post("/graph/reclassify")
async def graph_reclassify(request: ReclassifyRequest):
    try:
        count = await get_graph_service().reclassify_entities(request.entity_uuids, request.new_type)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"reclassified": count}


_SUGGEST_PROMPT = (
    "These are facts extracted from a personal assistant's knowledge graph "
    "that did not match any of its known entity/edge types, so they were "
    "stored generically. Group them into candidate new type names if any "
    "clear, recurring pattern exists (e.g. several look like job "
    "applications, or gym memberships). For each group, give a short "
    "PascalCase type name, how many items fit it, and one example. If "
    "nothing forms a clear group, say so plainly. Be concise."
)


@app.post("/graph/ontology-gaps/suggest")
async def graph_ontology_gaps_suggest():
    gaps = await get_graph_service().get_ontology_gaps(limit=50)
    lines = [
        s["summary"] or s["name"] for s in gaps["untyped_entity_samples"] if s.get("summary") or s.get("name")
    ]
    lines += [s["fact"] for s in gaps["untyped_edge_samples"] if s.get("fact")]
    if not lines:
        return {"suggestion": "No untyped items to analyze."}
    cfg = get_data_access_settings().llm
    client = build_client(cfg.provider, cfg.model, cfg.api_key, cfg.base_url)
    suggestion = await asyncio.to_thread(client.complete, _SUGGEST_PROMPT, "\n".join(lines), 500)
    return {"suggestion": suggestion}


@app.get("/connectors")
async def list_connectors():
    """List available connector types."""
    return {
        "connectors": [
            {
                "type": "gmail",
                "name": "Gmail",
                "required_scopes": [
                    "https://www.googleapis.com/auth/gmail.readonly",
                ]
            },
            {
                "type": "calendar",
                "name": "Google Calendar",
                "required_scopes": [
                    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
                    "https://www.googleapis.com/auth/calendar.events.readonly"
                ]
            },
            {
                "type": "drive",
                "name": "Google Drive",
                "required_scopes": [
                    "https://www.googleapis.com/auth/drive.readonly"
                ]
            }
        ]
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "wi_ingestion.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=settings.app.env == "development",
    )