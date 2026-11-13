"""Connector-agnostic HTTP routes: health and sync-job control. Each
connector's own routes live in its package (e.g. wi_google/api.py)."""
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from wi_common.security.service_auth import require_service_token
from wi_connectors.core import persistence

router = APIRouter()


class CancelSyncRequest(BaseModel):
    connector_types: Optional[List[str]] = None


@router.get("/health")
async def health_check():
    return {"status": "healthy", "service": "wi-connectors"}


@router.post("/sync/cancel/{user_id}", dependencies=[Depends(require_service_token)])
async def cancel_sync(user_id: str, request: Optional[CancelSyncRequest] = None):
    """Asks whichever sync(s) are RUNNING for this user (optionally only
    some connector types) to stop. Sets cancel_requested on the sync_jobs
    row(s); core/runner.py checks it between items and stops pulling new
    ones, letting in-flight items finish. Called on disconnect."""
    connector_types = (request or CancelSyncRequest()).connector_types
    matched = await persistence.request_sync_cancellation(uuid.UUID(user_id), connector_types)
    return {
        "user_id": user_id,
        "cancelled_job_ids": [str(job_id) for job_id, _ in matched],
        "resource_types": [resource_type for _, resource_type in matched],
    }


@router.get("/sync/status/{user_id}", dependencies=[Depends(require_service_token)])
async def get_sync_status(user_id: str):
    """The most recent sync job per connector for this user (ops dashboard)."""
    jobs = await persistence.get_latest_sync_jobs(uuid.UUID(user_id))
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
