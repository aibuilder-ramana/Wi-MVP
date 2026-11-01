"""Ingestion Pipeline - Main entry point with API routes."""
import base64
import json
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional
from datetime import datetime, timedelta, timezone
import uuid

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import get_settings
from . import persistence
from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.utils.database import db_manager, get_db
from wi_data_access.utils.logging import configure_logging
from wi_data_access.graphiti import get_graph_service

from .admin_seed import router as admin_seed_router
from .dashboard import router as dashboard_router
from .schemas import CancelSyncRequest, SyncRequest, SyncResponse
from .sync.pipeline import IngestionPipeline
from .connectors.base import ConnectorRegistry

import logging

configure_logging("wi-producer")
logger = logging.getLogger("wi_producer")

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
    description="UserData ingestion into the Graphiti temporal knowledge graph",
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

app.include_router(admin_seed_router)
app.include_router(dashboard_router)


@app.exception_handler(Exception)
async def log_unhandled_exception(request: Request, exc: Exception):
    logger.error(
        "unhandled exception", exc_info=exc,
        extra={"path": request.url.path, "method": request.method},
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


# Health check
@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "ingestion-pipeline"}


@app.post("/webhooks/gmail-pubsub")
async def gmail_pubsub_webhook(request: Request):
    """Pub/Sub push target for Gmail's users.watch() notifications
    (2026-11-01, real-time ingestion build - see docs/... once written).
    STUB: just decodes and logs the payload for now - the real
    notification-queue write (and users.history.list follow-up) is a
    separate, not-yet-built step. Exists now so the Pub/Sub push
    subscription has a real endpoint to register against instead of a
    placeholder.

    Pub/Sub requires a fast 2xx response (ack deadline, default 10s) -
    this does no Gmail API work inline, just acks. No OIDC token
    verification yet (Pub/Sub push can sign requests so we can confirm
    they're really from Pub/Sub, not spoofed) - TODO before this does
    anything real with the payload.
    """
    body = await request.json()
    message = body.get("message", {})
    data_b64 = message.get("data", "")
    try:
        decoded = json.loads(base64.b64decode(data_b64).decode("utf-8")) if data_b64 else {}
    except Exception:
        decoded = {"raw_b64": data_b64}
    logger.info(
        "gmail pubsub notification received (stub, not yet processed)",
        extra={"message_id": message.get("messageId"), "decoded": decoded},
    )
    return {"status": "received"}


# Ingestion endpoints - run the sync directly, in-process, via
# BackgroundTasks: the HTTP request returns immediately (202-style
# "accepted"), the actual work happens after the response is sent. There is
# no queue behind this - a crash mid-sync means the caller (wi_web_service
# on connect, the scheduler, or the future agent) needs to notice via
# /sync/status and retry if it cares, rather than a message being
# automatically redelivered.
#
# There is no HTTP endpoint for an incremental sync - IngestionPipeline.
# run_incremental_sync() is real and used (by sync/scheduler.py's daily
# run_due_syncs(), in-process), but nothing has ever called it over HTTP;
# the one that used to exist here had zero callers and was removed
# 2026-10-21.
async def _run_triggered_sync(
    user_id: uuid.UUID, connector_types: List[str], from_date: datetime, to_date: datetime,
) -> None:
    try:
        pipeline = IngestionPipeline()
        connections = await pipeline.load_active_connections(user_id)
        await pipeline.initialize_connectors(user_id, connections)
        await pipeline.trigger_sync(
            user_id, from_date=from_date, to_date=to_date, connector_types=connector_types,
        )
        logger.info("triggered sync finished for user=%s connector_types=%s", user_id, connector_types)
    except Exception:
        logger.exception("triggered sync crashed for user=%s connector_types=%s", user_id, connector_types)
        return

    # Entity-resolution backfill (see wi_data_access/graphiti/
    # resolution_backfill.py) - cleans up any already-fragmented nodes
    # from this sync, piggybacking on this trigger's own existing daily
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


@app.post("/sync/trigger", response_model=SyncResponse)
async def trigger_sync(request: SyncRequest, background_tasks: BackgroundTasks):
    """Kick off a sync over the last max_days (or the configured default)
    for each requested connector type - the first-time connect backfill is
    just this, called with max_days=60/90 (or whatever's configured) and
    never awaited by the caller. Resolves max_days into an absolute
    (from_date, to_date) window here, at the API boundary - the pipeline
    itself only ever deals in absolute dates, never "now" or a day count.
    Returns immediately; check /sync/status/{user_id} for progress/result.
    """
    user_id = uuid.UUID(request.user_id)
    connector_types = request.connector_types or ConnectorRegistry.list_registered()

    max_days = request.max_days or get_data_access_settings().ingestion.default_full_sync_days
    to_date = datetime.now(timezone.utc)
    from_date = to_date - timedelta(days=max_days)

    background_tasks.add_task(_run_triggered_sync, user_id, connector_types, from_date, to_date)

    return SyncResponse(
        status="accepted",
        results={
            "message": "Sync triggered",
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
    user_uuid = uuid.UUID(user_id)
    connector_types = (request or CancelSyncRequest()).connector_types

    matched = await persistence.request_sync_cancellation(user_uuid, connector_types)

    return {
        "user_id": user_id,
        "cancelled_job_ids": [str(job_id) for job_id, _ in matched],
        "resource_types": [resource_type for _, resource_type in matched],
    }


@app.get("/sync/status/{user_id}")
async def get_sync_status(user_id: str):
    """Return the most recent sync job per resource type for this user."""
    user_uuid = uuid.UUID(user_id)
    jobs = await persistence.get_latest_sync_jobs(user_uuid)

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
            }
        ]
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "wi_producer.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=settings.app.env == "development",
    )