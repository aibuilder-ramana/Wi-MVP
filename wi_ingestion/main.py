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

from .config import get_settings
from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import Base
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