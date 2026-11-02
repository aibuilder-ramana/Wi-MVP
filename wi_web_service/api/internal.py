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
- Ingestion: wi_data_access.models.SyncJob, already written by
  wi_producer's SyncRunner on every sync attempt - status, duration,
  error_message, records_processed per resource type.
- WhatsApp queries: wi_data_access.models.QueryEvent, written by
  wi_super_root's _answer_and_reply on every question - status, duration,
  error_message.

No new always-on cost: everything here is either a table already being
written to for other reasons, or a request made only when a human opens
this page.
"""
import statistics
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from sqlalchemy import func, or_, select

from ..auth.session import get_signed_in_user_or_none
from wi_data_access.models import (
    GoogleConnection,
    IngestionItemEvent,
    QueryEvent,
    SyncJob,
    User,
)
from wi_data_access.utils.database import db_manager

from ..config import get_settings

router = APIRouter(prefix="/internal", tags=["internal"])


async def _require_admin(request: Request, token: Optional[str]) -> None:
    """Two ways in - see InternalDashboardConfig's docstring: a matching
    signed-in session (normal browser use - open the page while logged in,
    nothing to paste), or the shared token (this codebase's own automated
    admin calls, which have no session cookie to present). Neither
    configured means refused, not silently open.
    """
    admin = get_settings().admin
    if admin.phone_number:
        user = await get_signed_in_user_or_none(request)
        if user is not None and user.phone_number == admin.phone_number:
            return
    if admin.token and token == admin.token:
        return
    raise HTTPException(status_code=403, detail="Not authorized - sign in as the admin account, or provide a valid token")


async def _check_service(name: str, url: str) -> Dict[str, Any]:
    start = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{url}/health")
        latency_ms = int((time.monotonic() - start) * 1000)
        return {
            "name": name,
            "healthy": response.status_code == 200,
            "latency_ms": latency_ms,
            "detail": None if response.status_code == 200 else f"HTTP {response.status_code}",
        }
    except Exception as error:
        return {
            "name": name,
            "healthy": False,
            "latency_ms": None,
            "detail": f"{type(error).__name__}: {error}",
        }


async def _service_health() -> List[Dict[str, Any]]:
    # wi-web-service is skipped here - this code only runs because that
    # service is already up and serving the request, so a self-HTTP-call
    # would just add latency to confirm something already proven true.
    admin = get_settings().admin
    self_status = {"name": "wi-web-service", "healthy": True, "latency_ms": 0, "detail": None}
    others = [
        await _check_service("wi-producer", admin.ingestion_url),
        await _check_service("wi-super-root", admin.super_root_url),
        await _check_service("llm-gateway", admin.llm_gateway_url),
    ]
    return [self_status, *others]


def _duration_seconds(job: SyncJob) -> Optional[float]:
    if job.started_at is None or job.completed_at is None:
        return None
    return (job.completed_at - job.started_at).total_seconds()


STUCK_JOB_THRESHOLD_MINUTES = 30


async def _stuck_jobs(user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    now = datetime.now(timezone.utc)
    conditions = [SyncJob.status == "RUNNING"]
    if user_id:
        conditions.append(SyncJob.user_id == user_id)
    async with db_manager.session() as session:
        result = await session.execute(
            select(SyncJob).where(*conditions).order_by(SyncJob.started_at)
        )
        jobs = list(result.scalars().all())

    stuck = []
    for job in jobs:
        if job.started_at is None:
            continue
        started_at = job.started_at if job.started_at.tzinfo else job.started_at.replace(tzinfo=timezone.utc)
        minutes_running = (now - started_at).total_seconds() / 60
        if minutes_running >= STUCK_JOB_THRESHOLD_MINUTES:
            stuck.append({
                "resource_type": job.resource_type,
                "sync_type": job.sync_type,
                "user_id": str(job.user_id),
                "started_at": job.started_at.isoformat(),
                "minutes_running": round(minutes_running),
            })
    return stuck


async def _ingestion_summary(
    since: datetime, until: datetime, user_id: Optional[str] = None,
) -> Dict[str, Any]:
    conditions = [SyncJob.created_at >= since, SyncJob.created_at <= until]
    if user_id:
        conditions.append(SyncJob.user_id == user_id)
    async with db_manager.session() as session:
        result = await session.execute(
            select(SyncJob).where(*conditions).order_by(SyncJob.created_at.desc())
        )
        jobs = list(result.scalars().all())

    by_resource: Dict[str, List[SyncJob]] = {}
    for job in jobs:
        by_resource.setdefault(job.resource_type, []).append(job)

    by_resource_type = []
    for resource_type, resource_jobs in sorted(by_resource.items()):
        succeeded = sum(1 for j in resource_jobs if j.status == "COMPLETED")
        failed = sum(1 for j in resource_jobs if j.status == "FAILED")
        durations = [d for j in resource_jobs if (d := _duration_seconds(j)) is not None]
        records = [j.records_processed for j in resource_jobs if j.records_processed]
        avg_duration_s = round(statistics.mean(durations), 1) if durations else None
        avg_ms_per_record = (
            round((statistics.mean(durations) * 1000) / statistics.mean(records), 1)
            if durations and records
            else None
        )
        by_resource_type.append({
            "resource_type": resource_type,
            "total": len(resource_jobs),
            "succeeded": succeeded,
            "failed": failed,
            "avg_duration_s": avg_duration_s,
            "avg_ms_per_record": avg_ms_per_record,
        })

    recent_failures = [
        {
            "resource_type": j.resource_type,
            "created_at": j.created_at.isoformat(),
            "error_message": j.error_message,
            "user_id": str(j.user_id),
        }
        for j in jobs if j.status == "FAILED"
    ][:20]

    return {
        "total": len(jobs),
        "succeeded": sum(1 for j in jobs if j.status == "COMPLETED"),
        "failed": sum(1 for j in jobs if j.status == "FAILED"),
        "by_resource_type": by_resource_type,
        "recent_failures": recent_failures,
    }


async def _query_summary(since: datetime, until: datetime) -> Dict[str, Any]:
    async with db_manager.session() as session:
        result = await session.execute(
            select(QueryEvent)
            .where(QueryEvent.created_at >= since, QueryEvent.created_at <= until)
            .order_by(QueryEvent.created_at.desc())
        )
        events = list(result.scalars().all())

    success_durations = [e.duration_ms for e in events if e.status == "SUCCESS" and e.duration_ms is not None]
    avg_duration_ms = round(statistics.mean(success_durations)) if success_durations else None
    p95_duration_ms = (
        round(statistics.quantiles(success_durations, n=20)[18])
        if len(success_durations) >= 5
        else None
    )

    recent_failures = [
        {
            "created_at": e.created_at.isoformat(),
            "phone_number": e.phone_number,
            "question_preview": e.question_preview,
            "error_message": e.error_message,
        }
        for e in events if e.status == "FAILED"
    ][:20]

    full_log = [
        {
            "created_at": e.created_at.isoformat(),
            "phone_number": e.phone_number,
            "question_preview": e.question_preview,
            "status": e.status,
            "duration_ms": e.duration_ms,
            "error_message": e.error_message,
        }
        for e in events
    ][:50]

    return {
        "total": len(events),
        "success": sum(1 for e in events if e.status == "SUCCESS"),
        "not_linked": sum(1 for e in events if e.status == "NOT_LINKED"),
        "failed": sum(1 for e in events if e.status == "FAILED"),
        "avg_duration_ms": avg_duration_ms,
        "p95_duration_ms": p95_duration_ms,
        "recent_failures": recent_failures,
        "full_log": full_log,
    }


async def _ontology_gaps(user_id: Optional[str] = None) -> Dict[str, Any]:
    admin = get_settings().admin
    params: Dict[str, Any] = {"limit": 20}
    if user_id:
        params["user_id"] = user_id
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(f"{admin.ingestion_url}/graph/ontology-gaps", params=params)
        response.raise_for_status()
        return response.json()
    except Exception as error:
        return {"error": f"{type(error).__name__}: {error}"}


async def _graph_stats(user_id: Optional[str] = None) -> Dict[str, Any]:
    admin = get_settings().admin
    params: Dict[str, Any] = {"user_id": user_id} if user_id else {}
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(f"{admin.ingestion_url}/graph/stats", params=params)
        response.raise_for_status()
        return response.json()
    except Exception as error:
        return {"error": f"{type(error).__name__}: {error}"}


# The operator's own account, connected for manual testing rather than as
# a real user - excluded from the ops dashboard so it doesn't read as a
# customer to monitor.
_DASHBOARD_EXCLUDED_EMAILS = {"avantoaiplus@gmail.com"}


async def _connected_users() -> List[Dict[str, Any]]:
    """Every Google connection - not just ACTIVE ones - so a disconnected
    account is still visible/manageable here (trigger/stop a sync, see
    whether one's still running from before the disconnect).
    """
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection, User)
            .join(User, User.id == GoogleConnection.user_id)
            # SQL's NULL NOT IN (...) evaluates to NULL, not true, so a
            # plain .not_in() here would silently drop every user with no
            # User.email - which includes any account that cloned the old
            # demo Google connection (the cloning mechanism itself was
            # removed 2026-11-02, but historical rows with a NULL email
            # from it can still exist).
            .where(or_(User.email.is_(None), User.email.not_in(_DASHBOARD_EXCLUDED_EMAILS)))
            .order_by(GoogleConnection.connected_at.desc())
        )
        rows = result.all()

        # A RUNNING row can be stale (killed by a redeploy mid-sync, never
        # marked failed - see STUCK_JOB_THRESHOLD_MINUTES) rather than truly
        # in progress, so only treat it as "syncing" if it started recently.
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=STUCK_JOB_THRESHOLD_MINUTES)
        user_ids = [user.id for _, user in rows]
        syncing_user_ids = set()
        if user_ids:
            running_result = await session.execute(
                select(SyncJob.user_id).where(
                    SyncJob.user_id.in_(user_ids),
                    SyncJob.status == "RUNNING",
                    SyncJob.started_at >= cutoff,
                ).distinct()
            )
            syncing_user_ids = {row[0] for row in running_result.all()}

    return [
        {
            "user_id": str(user.id),
            "email": user.email,
            "phone_number": user.phone_number,
            "google_email": connection.google_email,
            "status": connection.status.value if hasattr(connection.status, "value") else connection.status,
            "connected_at": connection.connected_at.isoformat() if connection.connected_at else None,
            "disconnected_at": connection.disconnected_at.isoformat() if connection.disconnected_at else None,
            "syncing": user.id in syncing_user_ids,
        }
        for connection, user in rows
    ]


async def _trigger_sync(user_id: str, connector_types: Optional[List[str]] = None) -> Dict[str, Any]:
    admin = get_settings().admin
    body: Dict[str, Any] = {"user_id": user_id}
    if connector_types is not None:
        body["connector_types"] = connector_types
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(f"{admin.ingestion_url}/sync/trigger", json=body)
    response.raise_for_status()
    return response.json()


async def _register_gmail_watch(user_id: str) -> None:
    """Tells wi_producer to register a Gmail push-notification watch for
    this user - called right after a successful Google connect
    (main.py's /auth/callback) so real-time push is live from the first
    connection, not something that has to be triggered by hand. Safe to
    call on every connect/reconnect, not just a brand-new one: watch()
    is idempotent, and a reconnect after REAUTH_REQUIRED means whatever
    watch existed before is stale anyway. Runs as a background task, so
    a failure here (logged, not raised) just means this connection falls
    back to the next daily renewal sweep (scheduler.py's
    renew_gmail_watches) instead of being push-enabled immediately.
    """
    admin = get_settings().admin
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(f"{admin.ingestion_url}/push/gmail/watch/{user_id}")
        response.raise_for_status()
    except httpx.HTTPError:
        logger.exception("failed to register gmail watch for user=%s", user_id)


async def _cancel_sync(user_id: str, connector_types: Optional[List[str]] = None) -> Dict[str, Any]:
    admin = get_settings().admin
    body: Dict[str, Any] = {}
    if connector_types is not None:
        body["connector_types"] = connector_types
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.post(f"{admin.ingestion_url}/sync/cancel/{user_id}", json=body)
    response.raise_for_status()
    return response.json()


async def _notify_google_connected(user_id: str) -> None:
    """Fire-and-forget call into wi-super-root right after a Google
    connection goes ACTIVE (see main.py's /auth/callback) - lets it send
    a "you're connected" WhatsApp message and replay whatever question
    originally triggered the connect link, so a WhatsApp-first user
    never has to manually switch back to WhatsApp and re-ask. No-ops
    server-side for an account with no phone number (a pure website
    signup) - safe to call unconditionally. A generous timeout since the
    replay runs a real agent turn (LLM + possibly a live Gmail/Calendar
    call), but this already runs as a background task, so nothing
    user-facing waits on it either way.
    """
    admin = get_settings().admin
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(f"{admin.super_root_url}/internal/google-connected", json={"user_id": user_id})
        response.raise_for_status()
    except httpx.HTTPError:
        logger.exception("failed to notify wi-super-root of google connection for user=%s", user_id)


async def _user_ingestion_items(
    user_id: str, since: datetime, until: datetime, connector_type: Optional[str],
) -> List[Dict[str, Any]]:
    conditions = [
        IngestionItemEvent.user_id == user_id,
        IngestionItemEvent.created_at >= since,
        IngestionItemEvent.created_at <= until,
    ]
    if connector_type:
        # IngestionItemEvent.connector_type is stored lowercase (it's
        # ConnectorRegistry's own key, e.g. "gmail" - see runner.py's
        # _record_item_event), unlike SyncJob.resource_type (uppercase,
        # what drives which tabs even show up) - comparing lowercase on
        # both sides here regardless of how the caller cased it.
        conditions.append(func.lower(IngestionItemEvent.connector_type) == connector_type.lower())

    async with db_manager.session() as session:
        result = await session.execute(
            select(IngestionItemEvent)
            .where(*conditions)
            .order_by(IngestionItemEvent.created_at.desc())
            .limit(500)
        )
        items = list(result.scalars().all())

    return [
        {
            "created_at": i.created_at.isoformat(),
            "connector_type": i.connector_type,
            "item_title": i.item_title,
            "status": i.status,
            "duration_ms": i.duration_ms,
            "error_message": i.error_message,
        }
        for i in items
    ]


_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Wi - System Health</title>
<style>
  :root {
    color-scheme: light dark;
    --bg: #f4f5f3; --card: #fff; --border: rgba(15,36,54,.12); --text: #0f2436;
    --muted: #6b7280; --ok: #1f8a4c; --ok-bg: #eaf7ee; --bad: #c9372c; --bad-bg: #fdecea;
    --warn: #a86a00; --warn-bg: #fff6e0; --accent: #0f2436;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--bg); color: var(--text); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    padding: 24px; padding-block: 24px;
  }
  .wrap { max-width: 1080px; margin: 0 auto; }
  header { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; margin-bottom: 22px; }
  h1 { font-size: 20px; margin: 0; flex: 1; min-width: 200px; }
  select, button {
    font-family: inherit; font-size: 13.5px; padding: 8px 12px; border-radius: 8px;
    border: 1px solid var(--border); background: var(--card); color: var(--text); cursor: pointer;
  }
  button.primary { background: var(--accent); color: #fff; border-color: var(--accent); font-weight: 600; }
  #updatedAt { font-size: 12px; color: var(--muted); width: 100%; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; margin-bottom: 22px; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 16px; }
  .card h2 { font-size: 13px; margin: 0 0 12px; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; }
  .svc-name { font-weight: 700; font-size: 14px; }
  .pill { display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 700; }
  .pill.ok { background: var(--ok-bg); color: var(--ok); }
  .pill.bad { background: var(--bad-bg); color: var(--bad); }
  .svc-row { display: flex; align-items: center; justify-content: space-between; padding: 10px 0; border-top: 1px solid var(--border); }
  .svc-row:first-child { border-top: none; padding-top: 0; }
  .svc-detail { font-size: 12px; color: var(--muted); margin-top: 2px; }
  .stat-row { display: flex; gap: 18px; flex-wrap: wrap; margin-bottom: 14px; }
  .stat { min-width: 90px; }
  .stat .num { font-size: 22px; font-weight: 700; font-variant-numeric: tabular-nums; }
  .stat .label { font-size: 11.5px; color: var(--muted); text-transform: uppercase; letter-spacing: .03em; }
  .stat.bad .num { color: var(--bad); }
  .stat.ok .num { color: var(--ok); }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { text-align: left; padding: 7px 8px; border-bottom: 1px solid var(--border); font-variant-numeric: tabular-nums; }
  th { color: var(--muted); font-weight: 600; font-size: 11.5px; text-transform: uppercase; letter-spacing: .03em; }
  .section { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 18px; margin-bottom: 18px; overflow-x: auto; }
  .section h2 { font-size: 15px; margin: 0 0 14px; }
  .failure { border-left: 3px solid var(--bad); background: var(--bad-bg); border-radius: 0 8px 8px 0; padding: 8px 12px; margin-bottom: 8px; font-size: 12.5px; }
  .failure .meta { color: var(--muted); font-size: 11.5px; margin-bottom: 3px; }
  .empty { color: var(--muted); font-size: 13px; padding: 8px 0; }
  .loading { text-align: center; color: var(--muted); padding: 40px; }
  .range-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  input[type=datetime-local] {
    font-family: inherit; font-size: 13px; padding: 7px 10px; border-radius: 8px;
    border: 1px solid var(--border); background: var(--card); color: var(--text);
  }
  .range-row.custom-hidden { display: none; }
  label.toggle { font-size: 12.5px; color: var(--muted); display: flex; align-items: center; gap: 5px; cursor: pointer; }
  .tabs { display: flex; gap: 6px; margin-bottom: 18px; }
  .tab { background: none; border: none; padding: 8px 4px; font-size: 13.5px; font-weight: 600; color: var(--muted); cursor: pointer; border-bottom: 2px solid transparent; border-radius: 0; }
  .tab.active { color: var(--text); border-bottom-color: var(--accent); }
  tr.clickable { cursor: pointer; }
  tr.clickable:hover { background: rgba(15,36,54,.04); }
  .clickable { cursor: pointer; }
  .clickable:hover { background: rgba(15,36,54,.04); }
  .back-link { background: none; border: none; color: var(--muted); font-size: 13px; cursor: pointer; padding: 0 0 14px; display: block; }
  .back-link:hover { color: var(--text); }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>Wi &mdash; System Health</h1>
    <select id="daysSelect" onchange="onQuickRangeChange()">
      <option value="1">Last 1 day</option>
      <option value="3">Last 3 days</option>
      <option value="7" selected>Last 7 days</option>
      <option value="14">Last 14 days</option>
      <option value="30">Last 30 days</option>
    </select>
    <label class="toggle"><input type="checkbox" id="customRangeToggle" onchange="onCustomToggle()"> Custom range</label>
    <label class="toggle"><input type="checkbox" id="autoRefreshToggle" onchange="onAutoRefreshToggle()"> Auto-refresh current tab (10s)</label>
    <div class="range-row custom-hidden" id="customRangeRow">
      <label>From <input type="datetime-local" id="fromInput"></label>
      <label>To <input type="datetime-local" id="toInput"></label>
    </div>
  </header>
  <div class="tabs">
    <button class="tab active" id="tabSummary" onclick="showView('summary')">Summary</button>
    <button class="tab" id="tabIngestion" onclick="showView('ingestion')">Ingestion</button>
  </div>
  <div id="summaryView">
    <div class="range-row" style="margin-bottom:14px;">
      <button onclick="loadSummary()">Refresh</button>
      <span id="summaryUpdatedAt" class="svc-detail"></span>
    </div>
    <div id="summaryContent"><div class="loading">Loading&hellip;</div></div>
  </div>
  <div id="ingestionView" hidden>
    <div class="range-row" style="margin-bottom:14px;">
      <button onclick="loadUsers()">Refresh connected accounts</button>
      <span id="usersUpdatedAt" class="svc-detail"></span>
    </div>
    <div id="usersContent"><div class="loading">Loading&hellip;</div></div>
  </div>
</div>
<script>
const token = new URLSearchParams(location.search).get('token') || '';

function fmtMs(ms) {
  if (ms === null || ms === undefined) return '—';
  if (ms < 1000) return ms + 'ms';
  return (ms / 1000).toFixed(1) + 's';
}
function esc(s) {
  const d = document.createElement('div'); d.innerText = s || ''; return d.innerHTML;
}

function serviceCard(s) {
  return `
    <div class="svc-row">
      <div>
        <div class="svc-name">${esc(s.name)}</div>
        ${s.detail ? `<div class="svc-detail">${esc(s.detail)}</div>` : ''}
      </div>
      <span class="pill ${s.healthy ? 'ok' : 'bad'}">${s.healthy ? 'Healthy' : 'Down'}${s.latency_ms !== null && s.healthy ? ' &middot; ' + s.latency_ms + 'ms' : ''}</span>
    </div>`;
}

function ingestionTable(ing) {
  if (!ing.by_resource_type.length) return '<p class="empty">No ingestion runs in this window.</p>';
  const rows = ing.by_resource_type.map(r => `
    <tr>
      <td>${esc(r.resource_type)}</td>
      <td>${r.total}</td>
      <td>${r.succeeded}</td>
      <td>${r.failed}</td>
      <td>${r.avg_duration_s !== null ? r.avg_duration_s + 's' : '—'}</td>
      <td>${r.avg_ms_per_record !== null ? r.avg_ms_per_record + 'ms' : '—'}</td>
    </tr>`).join('');
  return `
    <table>
      <thead><tr><th>Connector</th><th>Runs</th><th>OK</th><th>Failed</th><th>Avg time</th><th>Avg / item</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

function connectorStatCard(ing, connectorType) {
  const row = connectorType
    ? ing.by_resource_type.find(r => r.resource_type.toLowerCase() === connectorType)
    : null;
  const succeeded = row ? row.succeeded : ing.succeeded;
  const failed = row ? row.failed : ing.failed;
  const total = row ? row.total : ing.total;
  return `
    <div class="card">
      <h2>${connectorType ? connectorLabel(connectorType) : 'Ingestion'}</h2>
      <div class="stat-row">
        <div class="stat ok"><div class="num">${succeeded}</div><div class="label">Succeeded</div></div>
        <div class="stat bad"><div class="num">${failed}</div><div class="label">Failed</div></div>
        <div class="stat"><div class="num">${total}</div><div class="label">Total runs</div></div>
      </div>
    </div>`;
}

function stuckJobsBanner(stuckJobs) {
  if (!stuckJobs.length) return '';
  const rows = stuckJobs.map(j => `
    <div class="failure">
      <div class="meta">${esc(j.resource_type)} &middot; ${esc(j.sync_type)} &middot; user ${esc(j.user_id)} &middot; running ${j.minutes_running}m</div>
      Started ${new Date(j.started_at).toLocaleString()} - likely killed by a redeploy mid-sync and never marked failed. Safe to ignore once the next sync attempt succeeds.
    </div>`).join('');
  return `<div class="section"><h2>⚠ Possibly stuck sync jobs (running &gt; ${30}m)</h2>${rows}</div>`;
}

function graphStatsCard(stats) {
  if (stats.error) return `<div class="card"><h2>Knowledge graph</h2><p class="empty">Could not reach wi-producer: ${esc(stats.error)}</p></div>`;
  const dimWarning = !stats.embedding_dims_consistent ? `
    <p class="svc-detail" style="color:var(--bad)">⚠ Mixed embedding dimensions found (${stats.node_embedding_dims.concat(stats.edge_embedding_dims).join(', ')}) - search will be unreliable until re-ingested.</p>` : '';
  return `
    <div class="card">
      <h2>Knowledge graph</h2>
      <div class="stat-row">
        <div class="stat"><div class="num">${stats.total_nodes}</div><div class="label">Nodes</div></div>
        <div class="stat"><div class="num">${stats.total_edges}</div><div class="label">Edges</div></div>
        <div class="stat"><div class="num">${stats.total_episodes}</div><div class="label">Episodes</div></div>
        <div class="stat"><div class="num">${stats.total_communities}</div><div class="label">Communities</div></div>
      </div>
      ${dimWarning}
    </div>`;
}

function entityTypeTable(stats) {
  if (stats.error) return '';
  if (!stats.entity_type_counts.length) return '<p class="empty">No typed entities yet.</p>';
  const rows = stats.entity_type_counts.map(r => `<tr><td>${esc(r.entity_type)}</td><td>${r.count}</td></tr>`).join('');
  return `<table><thead><tr><th>Entity type</th><th>Count</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function renderSummary(data) {
  const el = document.getElementById('summaryContent');
  const q = data.queries;
  el.innerHTML = `
    <div class="grid">
      <div class="card">
        <h2>Services</h2>
        ${data.services.map(serviceCard).join('')}
      </div>
      <div class="card">
        <h2>WhatsApp queries</h2>
        <div class="stat-row">
          <div class="stat ok"><div class="num">${q.success}</div><div class="label">Answered</div></div>
          <div class="stat"><div class="num">${q.not_linked}</div><div class="label">Not linked</div></div>
          <div class="stat bad"><div class="num">${q.failed}</div><div class="label">Failed</div></div>
        </div>
        <div class="stat-row">
          <div class="stat"><div class="num">${fmtMs(q.avg_duration_ms)}</div><div class="label">Avg time</div></div>
          <div class="stat"><div class="num">${fmtMs(q.p95_duration_ms)}</div><div class="label">P95 time</div></div>
        </div>
      </div>
    </div>

    <div class="section">
      <h2>WhatsApp query log</h2>
      ${queryLogTable(q.full_log)}
    </div>
  `;
}

function queryLogTable(log) {
  if (!log.length) return '<p class="empty">No queries in this window.</p>';
  const statusPill = s => s === 'SUCCESS' ? 'ok' : (s === 'NOT_LINKED' ? '' : 'bad');
  const rows = log.map(e => `
    <tr>
      <td>${new Date(e.created_at).toLocaleString()}</td>
      <td>${esc(e.phone_number)}</td>
      <td>${esc(e.question_preview)}</td>
      <td><span class="pill ${statusPill(e.status)}">${esc(e.status)}</span></td>
      <td>${fmtMs(e.duration_ms)}</td>
      <td>${esc(e.error_message || '')}</td>
    </tr>`).join('');
  return `
    <table>
      <thead><tr><th>When</th><th>From</th><th>Question</th><th>Status</th><th>Duration</th><th>Error</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

const CONNECTOR_LABELS = { gmail: 'Email', calendar: 'Calendar' };

function connectorLabel(c) {
  return CONNECTOR_LABELS[c] || esc(c);
}

// One tab per connector this user actually has runs for (from ing.by_resource_type,
// which is never itself connector-filtered) plus "All" - not a fixed source list,
// since only gmail/calendar exist as real connectors today.
function sourceTabs(ing, userId, label, connectorType) {
  const sources = [...new Set(ing.by_resource_type.map(r => r.resource_type.toLowerCase()))];
  const buttons = sources.map(c => `
    <button class="tab ${c === connectorType ? 'active' : ''}" onclick="loadUserDetail('${userId}', '${label.replace(/'/g, "\\'")}', '${c}')">${connectorLabel(c)}</button>
  `).join('');
  return `
    <div class="tabs" style="margin-bottom:14px;">
      <button class="tab ${!connectorType ? 'active' : ''}" onclick="loadUserDetail('${userId}', '${label.replace(/'/g, "\\'")}')">All</button>
      ${buttons}
    </div>`;
}

function itemsTable(items, connectorType) {
  const rows = items.length ? items.map(i => `
    <tr>
      <td>${new Date(i.created_at).toLocaleString()}</td>
      <td>${esc(i.connector_type)}</td>
      <td>${esc(i.item_title || '—')}</td>
      <td><span class="pill ${i.status === 'SUCCESS' ? 'ok' : 'bad'}">${esc(i.status)}</span></td>
      <td>${i.duration_ms !== null ? i.duration_ms + 'ms' : '—'}</td>
      <td>${esc(i.error_message || '')}</td>
    </tr>`).join('') : `<tr><td colspan="6"><p class="empty">No individual item events recorded in this window${connectorType ? ' for ' + esc(connectorLabel(connectorType)) : ''}.</p></td></tr>`;
  return `
    <table>
      <thead><tr><th>When</th><th>Connector</th><th>Item</th><th>Status</th><th>Duration</th><th>Error</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
}

function renderUserDetail(userId, label, connectorType, data) {
  const ing = data.ingestion;
  return `
    <button class="back-link" onclick="loadUsers()">&larr; Back to users</button>
    <h2 style="margin:4px 0 14px;">${esc(label)}</h2>
    ${stuckJobsBanner(data.stuck_jobs)}
    <div class="tabs" style="margin-bottom:14px;">
      <button class="tab active" id="udTabIngestion" onclick="showUserDetailTab('ingestion')">Ingestion</button>
      <button class="tab" id="udTabOntology" onclick="showUserDetailTab('ontology')">Ontology &amp; knowledge graph</button>
    </div>

    <div id="udIngestion">
      ${sourceTabs(ing, userId, label, connectorType)}

      <div class="grid">
        ${connectorStatCard(ing, connectorType)}
      </div>

      ${!connectorType ? `
      <div class="section">
        <h2>Ingestion by connector</h2>
        ${ingestionTable(ing)}
      </div>` : ''}

      <div class="section">
        <h2>${connectorType ? connectorLabel(connectorType) + ' items' : 'Ingestion items'}</h2>
        ${itemsTable(data.items, connectorType)}
      </div>
    </div>

    <div id="udOntology" hidden>
      <div class="grid">
        ${graphStatsCard(data.graph_stats)}
        <div class="card">
          <h2>Ontology gaps</h2>
          ${data.ontology_gaps.error ? `<p class="empty">${esc(data.ontology_gaps.error)}</p>` : `
          <div class="stat-row">
            <div class="stat"><div class="num">${data.ontology_gaps.untyped_entity_count}</div><div class="label">Untyped entities</div></div>
            <div class="stat"><div class="num">${data.ontology_gaps.untyped_edge_count}</div><div class="label">Untyped edges</div></div>
          </div>`}
        </div>
      </div>

      <div class="section">
        <h2>Ontology gaps &mdash; sample untyped items</h2>
        ${renderOntologyGaps(data.ontology_gaps)}
      </div>

      <div class="section">
        <h2>Entities by type</h2>
        ${entityTypeTable(data.graph_stats)}
      </div>
    </div>
  `;
}

function showUserDetailTab(tab) {
  document.getElementById('udIngestion').hidden = tab !== 'ingestion';
  document.getElementById('udOntology').hidden = tab !== 'ontology';
  document.getElementById('udTabIngestion').classList.toggle('active', tab === 'ingestion');
  document.getElementById('udTabOntology').classList.toggle('active', tab === 'ontology');
}

function renderOntologyGaps(gaps) {
  if (gaps.error) return `<p class="empty">Could not reach wi-producer: ${esc(gaps.error)}</p>`;
  const typeOptions = gaps.known_entity_types.map(t => `<option value="${esc(t)}">${esc(t)}</option>`).join('');
  const entityRows = gaps.untyped_entity_samples.length ? gaps.untyped_entity_samples.map(s => `
    <tr>
      <td><input type="checkbox" class="gap-check" value="${esc(s.uuid)}"></td>
      <td>${esc(s.name || '—')}</td>
      <td>${esc(s.summary || '—')}</td>
    </tr>`).join('') : `<tr><td colspan="3"><p class="empty">No untyped entities.</p></td></tr>`;
  const edgeRows = gaps.untyped_edge_samples.length ? gaps.untyped_edge_samples.map(s => `
    <tr><td>${esc(s.fact || '—')}</td></tr>`).join('') : `<tr><td><p class="empty">No untyped edges.</p></td></tr>`;
  return `
    <p class="svc-detail">Entities/edges that didn't match any of the 16 known types - see if a pattern is worth its own category.</p>
    <table>
      <thead><tr><th></th><th>Name</th><th>Summary</th></tr></thead>
      <tbody>${entityRows}</tbody>
    </table>
    <div class="range-row" style="margin-top:10px;">
      <button onclick="suggestCategories()">Suggest categories</button>
      <select id="reclassifyType">${typeOptions}</select>
      <button class="primary" onclick="reclassifySelected()">Reclassify selected</button>
    </div>
    <div id="suggestResult" class="svc-detail" style="margin-top:8px; white-space: pre-wrap;"></div>
    <h2 style="margin-top:18px;">Untyped edges (facts)</h2>
    <table><tbody>${edgeRows}</tbody></table>
  `;
}

async function suggestCategories() {
  const el = document.getElementById('suggestResult');
  el.textContent = 'Thinking…';
  try {
    const res = await fetch(`/internal/dashboard/ontology-gaps/suggest?token=${encodeURIComponent(token)}`, { method: 'POST' });
    const data = await res.json();
    el.textContent = data.suggestion || data.detail || 'No suggestion returned.';
  } catch (e) {
    el.textContent = 'Could not reach the server.';
  }
}

async function reclassifySelected() {
  const uuids = [...document.querySelectorAll('.gap-check:checked')].map(c => c.value);
  if (!uuids.length) { alert('Select at least one item first.'); return; }
  const newType = document.getElementById('reclassifyType').value;
  try {
    const res = await fetch(`/internal/dashboard/ontology-gaps/reclassify?token=${encodeURIComponent(token)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ entity_uuids: uuids, new_type: newType }),
    });
    const data = await res.json();
    alert(`Reclassified ${data.reclassified ?? 0} item(s) as ${newType}.`);
    if (currentDetailUserId) loadUserDetail(currentDetailUserId, currentDetailLabel, currentDetailConnectorType);
  } catch (e) {
    alert('Could not reach the server.');
  }
}

function onQuickRangeChange() {
  document.getElementById('customRangeToggle').checked = false;
  onCustomToggle();
  refreshCurrent();
}

function onCustomToggle() {
  const custom = document.getElementById('customRangeToggle').checked;
  document.getElementById('customRangeRow').classList.toggle('custom-hidden', !custom);
  if (custom && !document.getElementById('fromInput').value) {
    const now = new Date();
    const from = new Date(now.getTime() - 7 * 24 * 3600 * 1000);
    document.getElementById('toInput').value = now.toISOString().slice(0, 16);
    document.getElementById('fromInput').value = from.toISOString().slice(0, 16);
  }
}

function buildQuery() {
  const custom = document.getElementById('customRangeToggle').checked;
  const params = new URLSearchParams({token});
  if (custom) {
    const from = document.getElementById('fromInput').value;
    const to = document.getElementById('toInput').value;
    if (from) params.set('since', new Date(from).toISOString());
    if (to) params.set('until', new Date(to).toISOString());
  } else {
    params.set('days', document.getElementById('daysSelect').value);
  }
  return params.toString();
}

async function loadSummary() {
  const el = document.getElementById('summaryContent');
  el.innerHTML = '<div class="loading">Loading&hellip;</div>';
  try {
    const res = await fetch(`/internal/dashboard/summary?${buildQuery()}`);
    if (!res.ok) { el.innerHTML = `<div class="loading">Could not load (HTTP ${res.status}).</div>`; return; }
    const data = await res.json();
    renderSummary(data);
    document.getElementById('summaryUpdatedAt').textContent = 'Updated ' + new Date(data.generated_at).toLocaleString();
    summaryLoaded = true;
  } catch (e) {
    el.innerHTML = '<div class="loading">Could not reach the server.</div>';
  }
}

let currentView = 'summary';
let autoRefreshTimer = null;
let summaryLoaded = false, usersLoaded = false;
let currentDetailUserId = null, currentDetailLabel = null, currentDetailConnectorType = null;

function refreshCurrent() {
  if (currentView === 'summary') loadSummary();
  else if (currentView === 'ingestion') loadUsers();
}

function onAutoRefreshToggle() {
  const on = document.getElementById('autoRefreshToggle').checked;
  if (autoRefreshTimer) { clearInterval(autoRefreshTimer); autoRefreshTimer = null; }
  if (on) autoRefreshTimer = setInterval(refreshCurrent, 10000);
}

function showView(view) {
  currentView = view;
  document.getElementById('summaryView').hidden = view !== 'summary';
  document.getElementById('ingestionView').hidden = view !== 'ingestion';
  document.getElementById('tabSummary').classList.toggle('active', view === 'summary');
  document.getElementById('tabIngestion').classList.toggle('active', view === 'ingestion');
  // Lazy: each tab fetches its own data only the first time it's opened,
  // not both up front - use the tab's own Refresh button afterward.
  if (view === 'summary' && !summaryLoaded) loadSummary();
  if (view === 'ingestion' && !usersLoaded) loadUsers();
}

function userLabel(u) {
  return u.email || u.phone_number || u.user_id;
}

async function triggerSync(userId, btn) {
  btn.disabled = true;
  btn.textContent = 'Starting…';
  try {
    const res = await fetch(`/internal/dashboard/users/${userId}/trigger-sync?token=${encodeURIComponent(token)}`, { method: 'POST' });
    if (res.ok) { btn.textContent = 'Started ✓'; }
    else { btn.textContent = 'Failed'; btn.disabled = false; }
  } catch (e) {
    btn.textContent = 'Failed'; btn.disabled = false;
  }
}

async function stopSync(userId, btn) {
  btn.disabled = true;
  btn.textContent = 'Stopping…';
  try {
    const res = await fetch(`/internal/dashboard/users/${userId}/cancel-sync?token=${encodeURIComponent(token)}`, { method: 'POST' });
    if (res.ok) { btn.textContent = 'Stop requested ✓'; }
    else { btn.textContent = 'Failed'; btn.disabled = false; }
  } catch (e) {
    btn.textContent = 'Failed'; btn.disabled = false;
  }
}

async function loadUsers() {
  currentDetailUserId = null; currentDetailLabel = null; currentDetailConnectorType = null;
  const el = document.getElementById('usersContent');
  el.innerHTML = '<div class="loading">Loading&hellip;</div>';
  try {
    const res = await fetch(`/internal/dashboard/connected-users?token=${encodeURIComponent(token)}`);
    if (!res.ok) { el.innerHTML = `<div class="loading">Could not load (HTTP ${res.status}).</div>`; return; }
    const connected = (await res.json()).users;
    const connectedRows = connected.length ? connected.map(u => `
      <tr class="clickable" onclick="loadUserDetail('${u.user_id}', '${esc(userLabel(u)).replace(/'/g, "\\'")}')">
        <td>${esc(userLabel(u))}</td>
        <td>${esc(u.google_email || '—')}</td>
        <td>${u.connected_at ? new Date(u.connected_at).toLocaleString() : '—'}</td>
        <td>${u.status === 'ACTIVE' ? '<span class="pill ok">Active</span>' : `<span class="pill">${esc(u.status || 'Disconnected')}</span>`}</td>
        <td>${u.syncing ? '<span class="pill ok">Syncing&hellip;</span>' : '<span class="pill">Idle</span>'}</td>
        <td>
          <button onclick="event.stopPropagation(); triggerSync('${u.user_id}', this)" ${u.syncing ? 'disabled' : ''}>${u.syncing ? 'Syncing…' : 'Trigger sync'}</button>
          <button onclick="event.stopPropagation(); stopSync('${u.user_id}', this)" ${u.syncing ? '' : 'disabled'}>Stop sync</button>
        </td>
      </tr>`).join('') : `<tr><td colspan="6"><p class="empty">No Google accounts.</p></td></tr>`;
    el.innerHTML = `
      <div class="section">
        <h2>Connected accounts</h2>
        <table>
          <thead><tr><th>User</th><th>Google account</th><th>Connected</th><th>Connection</th><th>Sync</th><th></th></tr></thead>
          <tbody>${connectedRows}</tbody>
        </table>
      </div>`;
    document.getElementById('usersUpdatedAt').textContent = 'Updated ' + new Date().toLocaleString();
    usersLoaded = true;
  } catch (e) {
    el.innerHTML = '<div class="loading">Could not reach the server.</div>';
  }
}

async function loadUserDetail(userId, label, connectorType) {
  currentDetailUserId = userId; currentDetailLabel = label; currentDetailConnectorType = connectorType || null;
  const el = document.getElementById('usersContent');
  el.innerHTML = '<div class="loading">Loading&hellip;</div>';
  try {
    const params = new URLSearchParams(buildQuery());
    if (connectorType) params.set('connector_type', connectorType);
    const res = await fetch(`/internal/dashboard/users/${userId}/detail?${params.toString()}`);
    if (!res.ok) { el.innerHTML = `<div class="loading">Could not load (HTTP ${res.status}).</div>`; return; }
    const data = await res.json();
    el.innerHTML = renderUserDetail(userId, label, connectorType, data);
  } catch (e) {
    el.innerHTML = '<div class="loading">Could not reach the server.</div>';
  }
}

loadSummary();
</script>
</body>
</html>"""


def _resolve_range(
    days: Optional[int], since: Optional[datetime], until: Optional[datetime],
) -> tuple[datetime, datetime]:
    """Shared by every /internal/dashboard/* data route - since/until (from
    the dashboard's date/time pickers) win when both are given; days (the
    quick-select) is the fallback, including when neither was passed.
    """
    now = datetime.now(timezone.utc)
    if since is None or until is None:
        since = now - timedelta(days=days or 7)
        until = now
    if since.tzinfo is None:
        since = since.replace(tzinfo=timezone.utc)
    if until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    return since, until


@router.get("/dashboard")
async def dashboard_page(request: Request, token: Optional[str] = Query(default=None)):
    await _require_admin(request, token)
    return HTMLResponse(_PAGE)


@router.get("/dashboard/summary")
async def dashboard_summary(
    request: Request,
    token: Optional[str] = Query(default=None),
    days: Optional[int] = Query(default=None, ge=1, le=90),
    since: Optional[datetime] = Query(default=None),
    until: Optional[datetime] = Query(default=None),
):
    await _require_admin(request, token)
    since, until = _resolve_range(days, since, until)
    services = await _service_health()
    queries = await _query_summary(since, until)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "services": services,
        "queries": queries,
    }


class ReclassifyBody(BaseModel):
    entity_uuids: List[str]
    new_type: str


@router.post("/dashboard/ontology-gaps/reclassify")
async def dashboard_reclassify(body: ReclassifyBody, request: Request, token: Optional[str] = Query(default=None)):
    await _require_admin(request, token)
    admin = get_settings().admin
    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.post(f"{admin.ingestion_url}/graph/reclassify", json=body.model_dump())
    return response.json()


@router.post("/dashboard/ontology-gaps/suggest")
async def dashboard_suggest(request: Request, token: Optional[str] = Query(default=None)):
    await _require_admin(request, token)
    admin = get_settings().admin
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(f"{admin.ingestion_url}/graph/ontology-gaps/suggest")
    return response.json()


@router.get("/dashboard/connected-users")
async def dashboard_connected_users(request: Request, token: Optional[str] = Query(default=None)):
    await _require_admin(request, token)
    return {"users": await _connected_users()}


@router.post("/dashboard/users/{user_id}/trigger-sync")
async def dashboard_trigger_sync(user_id: str, request: Request, token: Optional[str] = Query(default=None)):
    await _require_admin(request, token)
    try:
        return await _trigger_sync(user_id)
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail=f"Could not reach wi-producer: {error}") from error


@router.post("/dashboard/users/{user_id}/cancel-sync")
async def dashboard_cancel_sync(user_id: str, request: Request, token: Optional[str] = Query(default=None)):
    await _require_admin(request, token)
    try:
        return await _cancel_sync(user_id)
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail=f"Could not reach wi-producer: {error}") from error


class SeedSampleDataRequest(BaseModel):
    email: str


async def _proxy_to_ingestion(path: str, body: SeedSampleDataRequest, timeout: float = 120.0) -> Dict[str, Any]:
    admin = get_settings().admin
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(f"{admin.ingestion_url}{path}", json=body.model_dump())
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as error:
        raise HTTPException(status_code=error.response.status_code, detail=error.response.text) from error
    except httpx.HTTPError as error:
        raise HTTPException(status_code=502, detail=f"Could not reach wi-producer: {error}") from error


@router.post("/dashboard/seed-sample-data")
async def dashboard_seed_sample_data(body: SeedSampleDataRequest, request: Request, token: Optional[str] = Query(default=None)):
    """Thin proxy to wi_producer's POST /admin/seed-sample-data - only
    wi_web_service has a public domain, wi_producer doesn't (Railway
    private networking only), same reason _trigger_sync exists.
    """
    await _require_admin(request, token)
    return await _proxy_to_ingestion("/admin/seed-sample-data", body)


@router.post("/dashboard/undo-seed-sample-data")
async def dashboard_undo_seed_sample_data(body: SeedSampleDataRequest, request: Request, token: Optional[str] = Query(default=None)):
    await _require_admin(request, token)
    return await _proxy_to_ingestion("/admin/undo-seed-sample-data", body)


@router.post("/dashboard/seed-real-google-data")
async def dashboard_seed_real_google_data(body: SeedSampleDataRequest, request: Request, token: Optional[str] = Query(default=None)):
    """Proxies to wi_producer's POST /admin/seed-real-google-data - writes
    real Gmail messages/Calendar events/Contacts into the user's actual
    connected Google account, not this app's own graph.
    """
    await _require_admin(request, token)
    return await _proxy_to_ingestion("/admin/seed-real-google-data", body, timeout=60.0)


@router.get("/dashboard/users/{user_id}/items")
async def dashboard_user_items(
    user_id: str,
    request: Request,
    token: Optional[str] = Query(default=None),
    connector_type: Optional[str] = Query(default=None),
    days: Optional[int] = Query(default=None, ge=1, le=90),
    since: Optional[datetime] = Query(default=None),
    until: Optional[datetime] = Query(default=None),
):
    await _require_admin(request, token)
    since, until = _resolve_range(days, since, until)
    return {"items": await _user_ingestion_items(user_id, since, until, connector_type)}


@router.get("/dashboard/users/{user_id}/detail")
async def dashboard_user_detail(
    user_id: str,
    request: Request,
    token: Optional[str] = Query(default=None),
    connector_type: Optional[str] = Query(default=None),
    days: Optional[int] = Query(default=None, ge=1, le=90),
    since: Optional[datetime] = Query(default=None),
    until: Optional[datetime] = Query(default=None),
):
    """Everything ingestion-related for one user, scoped to just their own
    data - the dashboard's per-user detail page, replacing the old
    all-users-mixed-together ingestion overview section.
    """
    await _require_admin(request, token)
    since, until = _resolve_range(days, since, until)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "ingestion": await _ingestion_summary(since, until, user_id=user_id),
        "ontology_gaps": await _ontology_gaps(user_id=user_id),
        "graph_stats": await _graph_stats(user_id=user_id),
        "stuck_jobs": await _stuck_jobs(user_id=user_id),
        "items": await _user_ingestion_items(user_id, since, until, connector_type),
    }
