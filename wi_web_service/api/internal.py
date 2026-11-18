"""The internal ops dashboard - GET /internal/dashboard (the page), plus one
data endpoint per tab/section (/dashboard/summary, /dashboard/users/{id}/detail,
/dashboard/connected-users) so each loads and
refreshes independently instead of one monolithic fetch. Every
fetch is deliberately on-demand, not live/websocket, to avoid running a
constant polling cost: this is read-only monitoring for the team, not a
product feature, and it answers "is everything working, and if not, why"
from data the system already records rather than needing new always-on
infrastructure:

- Service health: a live GET /health against each of the other 3 services
  over Railway's private network, right when the dashboard loads.
- Ingestion: wi_common.db.models.SyncJob, already written by
  wi_connectors's SyncRunner on every sync attempt - status, duration,
  error_message, records_processed per resource type.
- WhatsApp queries: wi_common.db.models.QueryEvent, written by
  wi_super_root's _answer_and_reply on every question - status, duration,
  error_message.

No new always-on cost: everything here is either a table already being
written to for other reasons, or a request made only when a human opens
this page.
"""
import hmac
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from wi_common.security.service_auth import service_headers

from ..auth.session import get_signed_in_user_or_none
from ..config import get_settings
from .admin_data import (  # noqa: F401 - also re-exported for main.py
    _DASHBOARD_EXCLUDED_EMAILS,
    STUCK_JOB_THRESHOLD_MINUTES,
    _cancel_sync,
    _check_service,
    _connected_users,
    _duration_seconds,
    _graph_stats,
    _ingestion_summary,
    _notify_google_connected,
    _ontology_gaps,
    _query_summary,
    _register_gmail_watch,
    _service_health,
    _stuck_jobs,
    _user_ingestion_items,
)

ADMIN_TOKEN_HEADER = "X-Admin-Token"

logger = logging.getLogger("wi_web_service.internal")

router = APIRouter(prefix="/internal", tags=["internal"])


async def _require_admin(request: Request) -> None:
    """Two ways in - see InternalDashboardConfig's docstring: a matching
    signed-in session (normal browser use - the dashboard's own fetches
    carry the session cookie), or the shared token in the X-Admin-Token
    header (this codebase's own automated admin calls, which have no
    session). Never from the URL: a query string ends up in access logs
    and browser history. Compared in constant time. Neither configured
    means refused, not silently open.
    """
    admin = get_settings().admin
    if admin.phone_number:
        user = await get_signed_in_user_or_none(request)
        if user is not None and user.phone_number == admin.phone_number:
            return
    presented = request.headers.get(ADMIN_TOKEN_HEADER) or ""
    if admin.token and presented and hmac.compare_digest(presented.encode(), admin.token.encode()):
        return
    raise HTTPException(status_code=403, detail="Not authorized - sign in as the admin account, or send a valid X-Admin-Token header")




# The dashboard page (HTML, CSS and JS) lives in pages/admin_dashboard.html.
_PAGE = (Path(__file__).resolve().parent.parent / "pages" / "admin_dashboard.html").read_text(encoding="utf-8")


def _resolve_range(
    days: int | None, since: datetime | None, until: datetime | None,
) -> tuple[datetime, datetime]:
    """Shared by every /internal/dashboard/* data route - since/until (from
    the dashboard's date/time pickers) win when both are given; days (the
    quick-select) is the fallback, including when neither was passed.
    """
    now = datetime.now(UTC)
    if since is None or until is None:
        since = now - timedelta(days=days or 7)
        until = now
    if since.tzinfo is None:
        since = since.replace(tzinfo=UTC)
    if until.tzinfo is None:
        until = until.replace(tzinfo=UTC)
    return since, until


@router.get("/dashboard")
async def dashboard_page(request: Request):
    await _require_admin(request)
    return HTMLResponse(_PAGE)


@router.get("/dashboard/summary")
async def dashboard_summary(
    request: Request,
    days: int | None = Query(default=None, ge=1, le=90),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
):
    await _require_admin(request)
    since, until = _resolve_range(days, since, until)
    services = await _service_health()
    queries = await _query_summary(since, until)
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "services": services,
        "queries": queries,
    }


class ReclassifyBody(BaseModel):
    entity_uuids: list[str]
    new_type: str


@router.post("/dashboard/ontology-gaps/reclassify")
async def dashboard_reclassify(body: ReclassifyBody, request: Request):
    await _require_admin(request)
    admin = get_settings().admin
    async with httpx.AsyncClient(timeout=15.0, headers=service_headers()) as client:
        response = await client.post(f"{admin.super_root_url}/internal/graph/reclassify", json=body.model_dump())
    return response.json()


@router.post("/dashboard/ontology-gaps/suggest")
async def dashboard_suggest(request: Request):
    await _require_admin(request)
    admin = get_settings().admin
    async with httpx.AsyncClient(timeout=30.0, headers=service_headers()) as client:
        response = await client.post(f"{admin.super_root_url}/internal/graph/ontology-gaps/suggest")
    return response.json()


@router.get("/dashboard/connected-users")
async def dashboard_connected_users(request: Request):
    await _require_admin(request)
    return {"users": await _connected_users()}


@router.post("/dashboard/users/{user_id}/cancel-sync")
async def dashboard_cancel_sync(user_id: str, request: Request):
    await _require_admin(request)
    try:
        return await _cancel_sync(user_id)
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail=f"Could not reach wi-connectors: {error}") from error


class SeedSampleDataRequest(BaseModel):
    email: str


async def _proxy_to_super_root(path: str, body: SeedSampleDataRequest, timeout: float = 120.0) -> dict[str, Any]:
    admin = get_settings().admin
    try:
        async with httpx.AsyncClient(timeout=timeout, headers=service_headers()) as client:
            response = await client.post(f"{admin.super_root_url}/internal{path}", json=body.model_dump())
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as error:
        raise HTTPException(status_code=error.response.status_code, detail=error.response.text) from error
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail=f"Could not reach wi-super-root: {error}") from error


@router.post("/dashboard/seed-sample-data")
async def dashboard_seed_sample_data(body: SeedSampleDataRequest, request: Request):
    """Thin proxy to wi_super_root's POST /internal/admin/seed-sample-data - only
    wi_web_service is meant to be the public entry point (Railway private
    networking for the rest).
    """
    await _require_admin(request)
    return await _proxy_to_super_root("/admin/seed-sample-data", body)


@router.post("/dashboard/undo-seed-sample-data")
async def dashboard_undo_seed_sample_data(body: SeedSampleDataRequest, request: Request):
    await _require_admin(request)
    return await _proxy_to_super_root("/admin/undo-seed-sample-data", body)


@router.post("/dashboard/seed-real-google-data")
async def dashboard_seed_real_google_data(body: SeedSampleDataRequest, request: Request):
    """Proxies to wi_super_root's POST /internal/admin/seed-real-google-data - writes
    real Gmail messages/Calendar events/Contacts into the user's actual
    connected Google account, not this app's own graph.
    """
    await _require_admin(request)
    return await _proxy_to_super_root("/admin/seed-real-google-data", body, timeout=60.0)


@router.get("/dashboard/users/{user_id}/items")
async def dashboard_user_items(
    user_id: str,
    request: Request,
    connector_type: str | None = Query(default=None),
    days: int | None = Query(default=None, ge=1, le=90),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
):
    await _require_admin(request)
    since, until = _resolve_range(days, since, until)
    return {"items": await _user_ingestion_items(user_id, since, until, connector_type)}


@router.get("/dashboard/users/{user_id}/detail")
async def dashboard_user_detail(
    user_id: str,
    request: Request,
    connector_type: str | None = Query(default=None),
    days: int | None = Query(default=None, ge=1, le=90),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
):
    """Everything ingestion-related for one user, scoped to just their own
    data - the dashboard's per-user detail page, replacing the old
    all-users-mixed-together ingestion overview section.
    """
    await _require_admin(request)
    since, until = _resolve_range(days, since, until)
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "ingestion": await _ingestion_summary(since, until, user_id=user_id),
        "ontology_gaps": await _ontology_gaps(user_id=user_id),
        "graph_stats": await _graph_stats(user_id=user_id),
        "stuck_jobs": await _stuck_jobs(user_id=user_id),
        "items": await _user_ingestion_items(user_id, since, until, connector_type),
    }
