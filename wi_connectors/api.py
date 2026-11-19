"""Connector-agnostic HTTP routes: health and sync cancellation. Each
connector's own routes live in its package (e.g. wi_google/api.py)."""
import uuid
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from llm_gateway.build_info import build_commit
from wi_common.security.service_auth import require_service_token
from wi_connectors.core import persistence

router = APIRouter()


class CancelSyncRequest(BaseModel):
    connector_types: list[str] | None = None


@router.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "healthy", "service": "wi-connectors", "commit": build_commit()}


@router.post("/sync/cancel/{user_id}", dependencies=[Depends(require_service_token)])
async def cancel_sync(user_id: str, request: CancelSyncRequest | None = None) -> dict[str, Any]:
    """Asks whichever sync(s) are RUNNING for this user (optionally only
    some connector types) to stop. Sets cancel_requested on the sync_jobs
    row(s); core/sync.py checks it between items and stops pulling new
    ones, letting in-flight items finish. Called on disconnect."""
    connector_types = (request or CancelSyncRequest()).connector_types
    matched = await persistence.request_sync_cancellation(uuid.UUID(user_id), connector_types)
    return {
        "user_id": user_id,
        "cancelled_job_ids": [str(job_id) for job_id, _ in matched],
        "resource_types": [resource_type for _, resource_type in matched],
    }


