"""Ingestion Pipeline - Main entry point with API routes."""
import asyncio
import base64
import json
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional
from datetime import datetime, timedelta, timezone
import uuid

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import get_settings
from . import persistence
from . import push_gmail
from . import push_consumer
from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.event_log import log_task_exception, publish_json, run_outbox_relay_loop
from wi_data_access.utils.database import db_manager, get_db
from wi_data_access.utils.logging import configure_logging
from wi_data_access.graphiti import get_graph_service

from .admin_seed import router as admin_seed_router
from .dashboard import router as dashboard_router
from .schemas import CancelSyncRequest, SyncRequest, SyncResponse
from .sync.pipeline import IngestionPipeline
from .connectors.base import ConnectorRegistry

import logging

configure_logging("wi-producer")
logger = logging.getLogger("wi_producer")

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

    Also starts two Kafka background tasks (2026-11-01): the outbox relay
    (drains IngestionEvent rows into the ingestion-events topic - see
    wi_data_access/event_log.py's own docstring for why that table still
    exists at all) and the gmail-push-notifications consumer (push_consumer.py
    - the durable replacement for the old BackgroundTasks-triggered fetch).
    Both get log_task_exception's done-callback so a crash while serving
    requests is logged immediately instead of silently swallowed until
    shutdown.
    """
    # Startup
    await get_graph_service().initialize()
    stop_relay = asyncio.Event()
    stop_push_consumer = asyncio.Event()
    relay_task = asyncio.create_task(run_outbox_relay_loop(stop=stop_relay))
    relay_task.add_done_callback(log_task_exception("wi_producer_outbox_relay"))
    push_consumer_task = asyncio.create_task(push_consumer.run(stop=stop_push_consumer))
    push_consumer_task.add_done_callback(log_task_exception("wi_producer_gmail_push_consumer"))
    yield
    # Shutdown
    stop_relay.set()
    stop_push_consumer.set()
    await relay_task
    await push_consumer_task
    await get_graph_service().close()
    await db_manager.close()


app = FastAPI(
    title="Ingestion Pipeline",
    description="UserData ingestion into the Graphiti temporal knowledge graph",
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

app.include_router(admin_seed_router)
app.include_router(dashboard_router)


@app.exception_handler(Exception)
async def log_unhandled_exception(request: Request, exc: Exception):
    logger.error(
        "unhandled exception", exc_info=exc,
        extra={"path": request.url.path, "method": request.method},
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


# Health check
@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "ingestion-pipeline"}


async def _run_gmail_push_sync(user_id: uuid.UUID) -> None:
    """Called by push_consumer.py's Kafka consumer loop, decoupled from
    the webhook request that originally received the notification (see
    that module's own docstring). Deliberately calls run_incremental_sync(),
    not a sync built from the
    notification's own historyId: GmailConnector.fetch_new_items_since_
    checkpoint() always resumes from the connection's *stored* checkpoint
    (set by the previous run, or by push_gmail.register_watch's initial
    seed), not from whatever a given push notification happens to carry -
    this way an out-of-order or duplicate notification (Pub/Sub does not
    guarantee ordering or exactly-once delivery) just triggers a sync that
    correctly finds nothing new, rather than needing its own reconciliation.
    """
    try:
        pipeline = IngestionPipeline()
        connections = await pipeline.load_active_connections(user_id)
        await pipeline.initialize_connectors(user_id, connections)
        result = await pipeline.run_incremental_sync(user_id, connector_types=["gmail"])
        logger.info("push-triggered gmail sync finished user=%s result=%s", user_id, result)
    except Exception:
        logger.exception("push-triggered gmail sync crashed user=%s", user_id)


@app.post("/webhooks/gmail-pubsub")
async def gmail_pubsub_webhook(request: Request):
    """Pub/Sub push target for Gmail's users.watch() notifications
    (2026-11-01, real-time ingestion build). Decodes the notification,
    maps its emailAddress back to a user via persistence.
    get_connection_by_google_email, and durably publishes it to the
    gmail-push-notifications Kafka topic (push_consumer.py is what
    actually runs the sync, decoupled from this request) - replaces the
    old BackgroundTasks trigger, which silently dropped the notification
    on any crash/redeploy between acking Pub/Sub and the task finishing.

    Pub/Sub requires a fast 2xx response (ack deadline, default 10s), so
    every branch returns quickly and does no Gmail API work inline - even
    an "unknown email"/malformed payload is acked, not errored, since
    Pub/Sub would otherwise just keep redelivering it. The one exception
    is the Kafka publish itself: it's awaited (send_and_wait, inside
    publish_json) and the response is only sent once it's confirmed - if
    the publish fails, this returns a 500 and does NOT ack, so Pub/Sub
    redelivers the notification later instead of it being silently lost
    (no separate Postgres outbox needed for this path - Pub/Sub's own
    redelivery already covers it).

    No OIDC token verification yet - this endpoint is public and currently
    trusts any POST that looks like a Pub/Sub envelope. The blast radius
    of a spoofed call is bounded (it can only trigger a real sync for
    whatever emailAddress it claims, and that sync re-derives truth from
    Gmail's own API, not from the payload), but a malicious caller could
    still use this to hammer a specific user's sync. TODO before this is
    exposed long-term: either Pub/Sub's push OIDC auth (add
    `oidcToken.serviceAccountEmail` to the subscription, verify the
    bearer token here) or a shared-secret query param on the endpoint URL.
    """
    body = await request.json()
    message = body.get("message", {})
    data_b64 = message.get("data", "")
    try:
        decoded = json.loads(base64.b64decode(data_b64).decode("utf-8")) if data_b64 else {}
    except Exception:
        logger.warning("gmail pubsub payload not decodable", extra={"message_id": message.get("messageId")})
        return {"status": "ignored"}

    email_address = decoded.get("emailAddress")
    history_id = decoded.get("historyId")
    if not email_address:
        logger.warning("gmail pubsub notification missing emailAddress: %s", decoded)
        return {"status": "ignored"}

    connection = await persistence.get_connection_by_google_email(email_address)
    if connection is None:
        logger.warning("gmail pubsub notification for unknown/inactive email=%s", email_address)
        return {"status": "ignored"}

    try:
        await publish_json(
            push_consumer.TOPIC,
            key=str(connection.user_id),
            payload={
                "user_id": str(connection.user_id),
                "history_id": history_id,
                "received_at": datetime.now(timezone.utc).isoformat(),
            },
        )
    except Exception:
        logger.exception(
            "failed to publish gmail push notification for user=%s - not acking, Pub/Sub will redeliver",
            connection.user_id,
        )
        raise HTTPException(status_code=500, detail="failed to durably queue notification")

    logger.info(
        "gmail pubsub notification: email=%s history_id=%s user_id=%s",
        email_address, history_id, connection.user_id,
    )
    return {"status": "accepted"}


@app.post("/push/gmail/watch/{user_id}")
async def register_gmail_watch(user_id: str):
    """Manual trigger for push_gmail.register_watch - calling this is how
    a connection actually starts receiving Pub/Sub notifications at all;
    nothing calls it automatically yet (no hook on Google connect, no
    daily-renewal cron - both are follow-ups, not done here). Exists as
    its own endpoint so it can be tested/driven directly against a real
    user_id without needing either of those built first.
    """
    result = await push_gmail.register_watch(uuid.UUID(user_id))
    return result


@app.post("/push/gmail/watch-by-phone/{phone_number}")
async def register_gmail_watch_by_phone(phone_number: str):
    """Same as register_gmail_watch, keyed by WhatsApp phone number instead
    of user_id - exists purely so this can be driven from the outside
    (manual testing, ops) without a separate DB lookup to first resolve a
    phone number to a user_id.
    """
    from wi_data_access.utils.database import db_manager as _db_manager
    from wi_data_access.utils.phone import find_user_by_phone

    async with _db_manager.session() as session:
        user = await find_user_by_phone(session, phone_number)
        if user is None:
            return {"status": "no_such_user"}
        user_id = user.id

    return await push_gmail.register_watch(user_id)


@app.post("/push/gmail/send-test-payment/{phone_number}")
async def send_gmail_test_payment_email(phone_number: str):
    """TEMPORARY, test-only: sends a self-to-self email with an explicit
    payment amount, account reference, and a concrete due date (not a
    relative phrase) - shaped to pass wi_nudges/deadlines/detect.py's
    extraction rules, for the Nudges Phase 2.a live end-to-end test
    (2026-11-02). Remove this route once that test is done.
    """
    import base64
    import time
    from datetime import datetime, timedelta, timezone
    from email.mime.text import MIMEText

    from wi_data_access.auth import GoogleOAuthManager
    from wi_data_access.utils.phone import find_user_by_phone
    from .sync.connections import connector_types_for_connection

    async with db_manager.session() as session:
        user = await find_user_by_phone(session, phone_number)
        if user is None:
            return {"status": "no_such_user"}
        user_id = user.id

    connections = await persistence.get_active_connections_for_user(user_id)
    connection = next(
        (c for c in connections if "gmail" in connector_types_for_connection(c)), None,
    )
    if connection is None:
        return {"status": "no_gmail_connection"}

    oauth_manager = GoogleOAuthManager()
    token_data = await oauth_manager.refresh_access_token(
        connection.id, connection.encrypted_refresh_token, connection.granted_scopes,
    )
    if not token_data:
        return {"status": "reauth_required"}

    service = oauth_manager.build_service(connection, token_data["access_token"], "gmail", "v1")
    stamp = int(time.time())
    # "Due tomorrow" is the fast path in wi_nudges/deadlines/plan.py - it
    # schedules an evening reminder today instead of waiting until the
    # day before a further-out due date, so a live test doesn't need to
    # wait a day for the WhatsApp question to actually fire.
    due_date = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%d")
    body_text = (
        f"Your payment of $84.20 for account ending 4417 is due on {due_date}. "
        f"Please pay by this date to avoid a late fee. (test {stamp})"
    )
    msg = MIMEText(body_text)
    msg["to"] = connection.google_email
    msg["from"] = connection.google_email
    msg["subject"] = f"Payment due {due_date} - account ending 4417"
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
    sent = service.users().messages().send(userId="me", body={"raw": raw}).execute()

    return {
        "status": "sent", "message_id": sent["id"], "to": connection.google_email,
        "subject_stamp": stamp, "due_date": due_date,
    }


@app.post("/push/gmail/stop/{connection_id}")
async def stop_gmail_watch(connection_id: str):
    """Called by wi_web_service's disconnect_google (best-effort, same
    pattern as the existing /sync/cancel call it already makes there) so
    a disconnected connection's Gmail watch actually stops instead of
    silently running until its own 7-day expiry.
    """
    return await push_gmail.stop_watch(uuid.UUID(connection_id))


# Ingestion endpoints - run the sync directly, in-process, via
# BackgroundTasks: the HTTP request returns immediately (202-style
# "accepted"), the actual work happens after the response is sent. There is
# no queue behind this - a crash mid-sync means the caller (wi_web_service
# on connect, the scheduler, or the future agent) needs to notice via
# /sync/status and retry if it cares, rather than a message being
# automatically redelivered.
#
# There is no HTTP endpoint for an incremental sync - IngestionPipeline.
# run_incremental_sync() is real and used (by sync/scheduler.py's daily
# run_due_syncs(), in-process), but nothing has ever called it over HTTP;
# the one that used to exist here had zero callers and was removed
# 2026-10-21.
async def _run_triggered_sync(
    user_id: uuid.UUID, connector_types: List[str], from_date: datetime, to_date: datetime,
) -> None:
    try:
        pipeline = IngestionPipeline()
        connections = await pipeline.load_active_connections(user_id)
        await pipeline.initialize_connectors(user_id, connections)
        await pipeline.trigger_sync(
            user_id, from_date=from_date, to_date=to_date, connector_types=connector_types,
        )
        logger.info("triggered sync finished for user=%s connector_types=%s", user_id, connector_types)
    except Exception:
        logger.exception("triggered sync crashed for user=%s connector_types=%s", user_id, connector_types)
        return

    # Entity-resolution backfill (see wi_data_access/graphiti/
    # resolution_backfill.py) - cleans up any already-fragmented nodes
    # from this sync, piggybacking on this trigger's own existing daily
    # cadence rather than needing separate scheduling infra. Never allowed
    # to affect the sync's own success/failure - this is strictly
    # additive cleanup, same "never a hard dependency" principle as the
    # topic-extraction step.
    try:
        from wi_data_access.graphiti.resolution_backfill import run_backfill_all_labels
        backfill_results = await run_backfill_all_labels(user_id)
        logger.info("entity-resolution backfill finished for user=%s: %s", user_id, backfill_results)
    except Exception:
        logger.exception("entity-resolution backfill crashed for user=%s", user_id)


@app.post("/sync/trigger", response_model=SyncResponse)
async def trigger_sync(request: SyncRequest, background_tasks: BackgroundTasks):
    """Kick off a sync over the last max_days (or the configured default)
    for each requested connector type - the first-time connect backfill is
    just this, called with max_days=60/90 (or whatever's configured) and
    never awaited by the caller. Resolves max_days into an absolute
    (from_date, to_date) window here, at the API boundary - the pipeline
    itself only ever deals in absolute dates, never "now" or a day count.
    Returns immediately; check /sync/status/{user_id} for progress/result.
    """
    user_id = uuid.UUID(request.user_id)
    connector_types = request.connector_types or ConnectorRegistry.list_registered()

    max_days = request.max_days or get_data_access_settings().ingestion.default_full_sync_days
    to_date = datetime.now(timezone.utc)
    from_date = to_date - timedelta(days=max_days)

    background_tasks.add_task(_run_triggered_sync, user_id, connector_types, from_date, to_date)

    return SyncResponse(
        status="accepted",
        results={
            "message": "Sync triggered",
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
    user_uuid = uuid.UUID(user_id)
    connector_types = (request or CancelSyncRequest()).connector_types

    matched = await persistence.request_sync_cancellation(user_uuid, connector_types)

    return {
        "user_id": user_id,
        "cancelled_job_ids": [str(job_id) for job_id, _ in matched],
        "resource_types": [resource_type for _, resource_type in matched],
    }


@app.get("/sync/status/{user_id}")
async def get_sync_status(user_id: str):
    """Return the most recent sync job per resource type for this user."""
    user_uuid = uuid.UUID(user_id)
    jobs = await persistence.get_latest_sync_jobs(user_uuid)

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
            }
        ]
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "wi_producer.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=settings.app.env == "development",
    )