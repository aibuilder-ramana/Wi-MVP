"""Ingestion Pipeline - Main entry point with API routes."""
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional
from datetime import datetime, timedelta, timezone
import uuid

from fastapi import BackgroundTasks, FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .config import get_settings
from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import Base
from wi_data_access.utils.database import db_manager, get_db
from wi_data_access.graphiti import get_graph_service
from sqlalchemy.ext.asyncio import AsyncSession

from .orchestration.pipeline import IngestionPipeline
from .connectors.base import ConnectorRegistry, ConnectorType
from .orchestration.scheduler import run_due_syncs

import logging

logging.basicConfig(level=logging.INFO)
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


class ProcessItemRequest(BaseModel):
    user_id: str
    connection_id: str
    connector_type: str
    item_data: dict


class SyncResponse(BaseModel):
    status: str
    results: Dict
    timestamp: datetime


# Dependency injection
def get_pipeline() -> IngestionPipeline:
    return IngestionPipeline()


# Health check
@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "ingestion-pipeline"}


@app.post("/scheduler/run-due-syncs")
async def trigger_run_due_syncs():
    """For an external scheduler (Railway Cron, k8s CronJob) to call every
    few hours - runs an incremental sync directly, one connection at a
    time, for every active connection. See scheduler.py; this process does
    not schedule itself. Blocks until every connection is done, so the
    scheduler invoking this should expect a long-running request (minutes,
    not seconds) rather than an instant response."""
    return await run_due_syncs()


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


@app.post("/process/gmail", response_model=Dict)
async def process_gmail_message(
    request: ProcessItemRequest,
    pipeline: IngestionPipeline = Depends(get_pipeline)
):
    """Process a single Gmail message."""
    result = await pipeline.process_single_item(
        user_id=uuid.UUID(request.user_id),
        connection_id=uuid.UUID(request.connection_id),
        connector_type="gmail",
        item_data=request.item_data
    )
    return result


@app.post("/process/calendar", response_model=Dict)
async def process_calendar_event(
    request: ProcessItemRequest,
    pipeline: IngestionPipeline = Depends(get_pipeline)
):
    """Process a single Calendar event."""
    result = await pipeline.process_single_item(
        user_id=uuid.UUID(request.user_id),
        connection_id=uuid.UUID(request.connection_id),
        connector_type="calendar",
        item_data=request.item_data
    )
    return result


@app.post("/process/drive", response_model=Dict)
async def process_drive_file(
    request: ProcessItemRequest,
    pipeline: IngestionPipeline = Depends(get_pipeline)
):
    """Process a single Drive file."""
    result = await pipeline.process_single_item(
        user_id=uuid.UUID(request.user_id),
        connection_id=uuid.UUID(request.connection_id),
        connector_type="drive",
        item_data=request.item_data
    )
    return result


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
                    "https://www.googleapis.com/auth/gmail.metadata"
                ]
            },
            {
                "type": "calendar",
                "name": "Google Calendar",
                "required_scopes": [
                    "https://www.googleapis.com/auth/calendar.readonly",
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