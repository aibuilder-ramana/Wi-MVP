"""Knowledge-graph admin endpoints: the graph stats / ontology-gap tools
behind wi_web_service's internal ops dashboard (api/internal.py proxies
to these), and the per-user graph delete used by account deletion.

Moved here from wi_connectors (2026-11-06) so wi_connectors has nothing
to do with Graphiti - this service already runs GraphService for the
wi_rag consumer. Same no-auth, private-network convention as
internal_api.py.
"""
import asyncio
import uuid
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Depends
from wi_common.security.service_auth import require_service_token

from wi_common.config import get_settings as get_data_access_settings
from wi_rag.graph import get_graph_service
from wi_rag.graph.ontology import ENTITY_TYPES
from wi_rag.graph.service import group_id_for_user
from llm_gateway.clients import build_client

from pydantic import BaseModel

router = APIRouter(prefix="/internal", dependencies=[Depends(require_service_token)])


class ReclassifyRequest(BaseModel):
    entity_uuids: List[str]
    new_type: str


@router.delete("/users/{user_id}/graph")
async def delete_user_graph(user_id: str):
    """Wipes every episode/entity/edge/community this user has in Neo4j -
    called by wi_web_service's account deletion (wi_web_service has no
    Neo4j access of its own)."""
    await get_graph_service().delete_user(uuid.UUID(user_id))
    return {"status": "deleted"}


@router.get("/graph/stats")
async def graph_stats(user_id: Optional[str] = None):
    group_id = group_id_for_user(uuid.UUID(user_id)) if user_id else None
    return await get_graph_service().get_graph_stats(group_id=group_id)


@router.get("/graph/ontology-gaps")
async def graph_ontology_gaps(limit: int = 20, user_id: Optional[str] = None):
    group_id = group_id_for_user(uuid.UUID(user_id)) if user_id else None
    gaps = await get_graph_service().get_ontology_gaps(limit=limit, group_id=group_id)
    gaps["known_entity_types"] = list(ENTITY_TYPES.keys())
    return gaps


@router.post("/graph/reclassify")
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


@router.post("/graph/ontology-gaps/suggest")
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
