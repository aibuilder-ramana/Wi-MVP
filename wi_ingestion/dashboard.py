"""Knowledge-graph endpoints that exist only to feed wi_web_service's
internal ops dashboard (/internal/dashboard - see its own
api/internal.py: _graph_stats, _ontology_gaps, and the
/dashboard/ontology-gaps/suggest + /dashboard/ontology-gaps/reclassify
proxy routes) - nothing else in the codebase calls these. Split out of
main.py so the real ingestion/sync API surface isn't mixed in with
dashboard-only plumbing.
"""
import asyncio
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException

from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.ontology import ENTITY_TYPES
from wi_data_access.graphiti.service import group_id_for_user
from llm_gateway.clients import build_client

from .schemas import ReclassifyRequest

router = APIRouter()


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
