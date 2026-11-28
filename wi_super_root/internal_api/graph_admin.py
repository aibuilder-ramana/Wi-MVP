"""The per-user knowledge-graph delete, used by wi_web_service's account
deletion (wi_web_service has no Neo4j access of its own).

Moved here from wi_connectors (2026-11-06) so wi_connectors has nothing
to do with Graphiti - this service already runs GraphService for the
wi_rag consumer. Same no-auth, private-network convention as
internal_api.py.
"""
import uuid

from fastapi import APIRouter, Depends

from wi_common.security.service_auth import require_service_token
from wi_rag.graph import get_graph_service

router = APIRouter(prefix="/internal", dependencies=[Depends(require_service_token)])


@router.delete("/users/{user_id}/graph", response_model=None)
async def delete_user_graph(user_id: str) -> dict[str, str]:
    """Wipes every episode/entity/edge/community this user has in Neo4j -
    called by wi_web_service's account deletion (wi_web_service has no
    Neo4j access of its own)."""
    await get_graph_service().delete_user(uuid.UUID(user_id))
    return {"status": "deleted"}
