"""Connector-agnostic HTTP routes: health and sync cancellation. Each
connector's own routes live in its package (e.g. wi_google/api.py)."""
import uuid
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from llm_gateway.build_info import build_commit
from wi_common.security.service_auth import require_service_token
from wi_connectors.core import persistence, running

router = APIRouter()


class CancelSyncRequest(BaseModel):
    connector_types: list[str] | None = None


@router.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "healthy", "service": "wi-connectors", "commit": build_commit()}


@router.post("/sync/cancel/{user_id}", dependencies=[Depends(require_service_token)])
async def cancel_sync(user_id: str, request: CancelSyncRequest | None = None) -> dict[str, Any]:
    """Asks whichever sync(s) are running for this user (optionally only
    some connector types) to stop: core/sync.py checks between items and
    stops pulling new ones, letting in-flight items finish. Called on
    disconnect and account deletion."""
    connector_types = (request or CancelSyncRequest()).connector_types
    return {"user_id": user_id, "cancelled": running.request_cancel(uuid.UUID(user_id), connector_types)}


