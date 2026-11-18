"""Data for the internal admin dashboard (api/internal.py): service
health, ingestion and query summaries, stuck sync jobs, connected users and
their items, plus the Google-connected / Gmail-watch hooks main.py calls.
Moved out of internal.py, which keeps only the routes and admin auth.
"""
import logging
import statistics
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import func, or_, select

from wi_common.db.models import (
    GoogleConnection,
    IngestionItemEvent,
    QueryEvent,
    SyncJob,
    User,
)
from wi_common.db.session import db_manager
from wi_common.security.service_auth import service_headers

from ..config import get_settings

logger = logging.getLogger("wi_web_service.internal")


async def _check_service(name: str, url: str) -> dict[str, Any]:
    start = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=5.0, headers=service_headers()) as client:
            response = await client.get(f"{url}/health")
        latency_ms = int((time.monotonic() - start) * 1000)
        return {
            "name": name,
            "healthy": response.status_code == 200,
            "latency_ms": latency_ms,
            "detail": None if response.status_code == 200 else f"HTTP {response.status_code}",
        }
    except httpx.HTTPError as error:
        return {
            "name": name,
            "healthy": False,
            "latency_ms": None,
            "detail": f"{type(error).__name__}: {error}",
        }


async def _service_health() -> list[dict[str, Any]]:
    # wi-web-service is skipped here - this code only runs because that
    # service is already up and serving the request, so a self-HTTP-call
    # would just add latency to confirm something already proven true.
    admin = get_settings().admin
    self_status = {"name": "wi-web-service", "healthy": True, "latency_ms": 0, "detail": None}
    others = [
        await _check_service("wi-connectors", admin.ingestion_url),
        await _check_service("wi-super-root", admin.super_root_url),
        await _check_service("llm-gateway", admin.llm_gateway_url),
    ]
    return [self_status, *others]


def _duration_seconds(job: SyncJob) -> float | None:
    if job.started_at is None or job.completed_at is None:
        return None
    return (job.completed_at - job.started_at).total_seconds()


STUCK_JOB_THRESHOLD_MINUTES = 30


async def _stuck_jobs(user_id: str | None = None) -> list[dict[str, Any]]:
    now = datetime.now(UTC)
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
        started_at = job.started_at if job.started_at.tzinfo else job.started_at.replace(tzinfo=UTC)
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
    since: datetime, until: datetime, user_id: str | None = None,
) -> dict[str, Any]:
    conditions = [SyncJob.created_at >= since, SyncJob.created_at <= until]
    if user_id:
        conditions.append(SyncJob.user_id == user_id)
    async with db_manager.session() as session:
        result = await session.execute(
            select(SyncJob).where(*conditions).order_by(SyncJob.created_at.desc())
        )
        jobs = list(result.scalars().all())

    by_resource: dict[str, list[SyncJob]] = {}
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


async def _query_summary(since: datetime, until: datetime) -> dict[str, Any]:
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


async def _ontology_gaps(user_id: str | None = None) -> dict[str, Any]:
    admin = get_settings().admin
    params: dict[str, Any] = {"limit": 20}
    if user_id:
        params["user_id"] = user_id
    try:
        async with httpx.AsyncClient(timeout=10.0, headers=service_headers()) as client:
            response = await client.get(f"{admin.super_root_url}/internal/graph/ontology-gaps", params=params)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as error:      # unreachable, error status, or not JSON
        return {"error": f"{type(error).__name__}: {error}"}


async def _graph_stats(user_id: str | None = None) -> dict[str, Any]:
    admin = get_settings().admin
    params: dict[str, Any] = {"user_id": user_id} if user_id else {}
    try:
        async with httpx.AsyncClient(timeout=10.0, headers=service_headers()) as client:
            response = await client.get(f"{admin.super_root_url}/internal/graph/stats", params=params)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as error:      # unreachable, error status, or not JSON
        return {"error": f"{type(error).__name__}: {error}"}


# The operator's own account, connected for manual testing rather than as
# a real user - excluded from the ops dashboard so it doesn't read as a
# customer to monitor.
_DASHBOARD_EXCLUDED_EMAILS = {"avantoaiplus@gmail.com"}


async def _connected_users() -> list[dict[str, Any]]:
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
        cutoff = datetime.now(UTC) - timedelta(minutes=STUCK_JOB_THRESHOLD_MINUTES)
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


async def _register_gmail_watch(user_id: str) -> None:
    """Tells wi_connectors to register a Gmail push-notification watch for
    this user - called right after a successful Google connect
    (main.py's /auth/callback) so real-time push is live from the first
    connection, not something that has to be triggered by hand. Safe to
    call on every connect/reconnect, not just a brand-new one: watch()
    is idempotent, and a reconnect after REAUTH_REQUIRED means whatever
    watch existed before is stale anyway. Runs as a background task, so
    a failure here (logged, not raised) leaves the connection without a
    watch until the user reconnects - there is no cron to retry it.
    On a first connect, wi_connectors also queues the initial catch-up
    sync (last INGESTION_GMAIL_CATCHUP_DAYS of mail).
    """
    admin = get_settings().admin
    try:
        async with httpx.AsyncClient(timeout=15.0, headers=service_headers()) as client:
            response = await client.post(f"{admin.ingestion_url}/push/gmail/watch/{user_id}")
        response.raise_for_status()
    except httpx.HTTPError:
        logger.exception("failed to register gmail watch for user=%s", user_id)


async def _cancel_sync(user_id: str, connector_types: list[str] | None = None) -> dict[str, Any]:
    admin = get_settings().admin
    body: dict[str, Any] = {}
    if connector_types is not None:
        body["connector_types"] = connector_types
    async with httpx.AsyncClient(timeout=10.0, headers=service_headers()) as client:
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
        async with httpx.AsyncClient(timeout=30.0, headers=service_headers()) as client:
            response = await client.post(f"{admin.super_root_url}/internal/google-connected", json={"user_id": user_id})
        response.raise_for_status()
    except httpx.HTTPError:
        logger.exception("failed to notify wi-super-root of google connection for user=%s", user_id)


async def _user_ingestion_items(
    user_id: str, since: datetime, until: datetime, connector_type: str | None,
) -> list[dict[str, Any]]:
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
