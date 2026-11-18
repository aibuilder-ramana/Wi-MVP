"""wi_google's HTTP routes: the Gmail Pub/Sub webhook and the Calendar
webhook Google calls, and the watch register/stop calls wi_web_service
makes on connect/disconnect (each covers Gmail and Calendar)."""
import base64
import hmac
import json
import logging
import uuid
from datetime import UTC, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request

from wi_common.db.session import db_manager
from wi_common.security.service_auth import require_service_token, verify_pubsub_push
from wi_common.utils.phone import find_user_by_phone
from wi_connectors.core import persistence
from wi_connectors.core.kafka import publish

from . import CALENDAR_PUSH_TOPIC, GMAIL_PUSH_TOPIC, calendar_watch, watch

logger = logging.getLogger("wi_connectors.wi_google.api")

router = APIRouter()


@router.post("/webhooks/gmail-pubsub")
async def gmail_pubsub_webhook(request: Request):
    """Pub/Sub push target for Gmail's users.watch() notifications. Decodes
    the notification, maps its emailAddress to a user, and queues it on
    Kafka for push_consumer.py - no Gmail API work happens here.

    Pub/Sub needs a fast 2xx (ack deadline ~10s), so every branch returns
    quickly; even a malformed or unknown-email payload is acked, since
    Pub/Sub would otherwise keep redelivering it. The one exception is the
    Kafka publish: if it fails this returns 500 and does NOT ack, so
    Pub/Sub redelivers later instead of the notification being lost.

    Every push must carry Google's signed OIDC token for our subscription
    (audience + service account, see verify_pubsub_push); anything else is
    refused with 401 before the body is even read.
    """
    if not verify_pubsub_push(request.headers.get("authorization")):
        raise HTTPException(status_code=401, detail="unauthorized")
    body = await request.json()
    message = body.get("message", {})
    data_b64 = message.get("data", "")
    try:
        decoded = json.loads(base64.b64decode(data_b64).decode("utf-8")) if data_b64 else {}
    except ValueError:      # bad base64, bad UTF-8 or bad JSON - all ValueError subclasses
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
        await publish(
            GMAIL_PUSH_TOPIC,
            key=str(connection.user_id),
            payload={
                "user_id": str(connection.user_id),
                "history_id": history_id,
                "received_at": datetime.now(UTC).isoformat(),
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


@router.post("/webhooks/google-calendar")
async def google_calendar_webhook(request: Request):
    """Calendar's events.watch() notifications. There is no body: the
    headers say which channel changed. A channel we don't know (an old one
    after renewal, or a disconnected connection) is acked and ignored; a
    known channel with the wrong token is refused with 401. The "sync"
    message Google sends when a channel is created is ignored too
    (register_watch queues the first sync itself).

    Like the Gmail webhook, this only queues the work and answers fast;
    if the Kafka publish fails it returns 500 so Google retries."""
    channel_id = request.headers.get("x-goog-channel-id", "")
    channel = await persistence.find_active_channel(channel_id, "calendar")
    if channel is None:
        return {"status": "ignored"}
    presented = request.headers.get("x-goog-channel-token", "")
    if not channel["token"] or not hmac.compare_digest(presented.encode(), channel["token"].encode()):
        logger.warning("calendar notification refused: bad token channel=%s", channel_id)
        raise HTTPException(status_code=401, detail="unauthorized")
    if request.headers.get("x-goog-resource-state") == "sync":
        return {"status": "ignored"}

    user_id = channel["user_id"]
    try:
        await publish(
            CALENDAR_PUSH_TOPIC,
            key=str(user_id),
            payload={"user_id": str(user_id), "received_at": datetime.now(UTC).isoformat()},
        )
    except Exception:
        logger.exception("failed to queue calendar notification for user=%s", user_id)
        raise HTTPException(status_code=500, detail="failed to durably queue notification")
    logger.info("calendar notification queued user=%s", user_id)
    return {"status": "accepted"}


async def _register_calendar(user_id: uuid.UUID) -> dict:
    """Calendar's channel next to Gmail's watch. Its failure never fails
    the Gmail registration: the next Gmail sync retries it."""
    try:
        return await calendar_watch.register_watch(user_id)
    except Exception:
        logger.exception("calendar channel registration failed user=%s", user_id)
        return {"status": "error"}


@router.post("/push/gmail/watch/{user_id}", dependencies=[Depends(require_service_token)])
async def register_gmail_watch(user_id: str):
    """Registers (or re-registers) a user's Gmail watch and Calendar
    channel - called by wi_web_service right after Google connects. On a
    first connect each also queues its initial catch-up sync."""
    result = await watch.register_watch(uuid.UUID(user_id))
    result["calendar"] = await _register_calendar(uuid.UUID(user_id))
    return result


@router.post("/push/gmail/watch-by-phone/{phone_number}", dependencies=[Depends(require_service_token)])
async def register_gmail_watch_by_phone(phone_number: str):
    """Same, keyed by WhatsApp phone number - for manual testing/ops."""
    async with db_manager.session() as session:
        user = await find_user_by_phone(session, phone_number)
        if user is None:
            return {"status": "no_such_user"}
        user_id = user.id
    result = await watch.register_watch(user_id)
    result["calendar"] = await _register_calendar(user_id)
    return result


@router.post("/push/gmail/stop/{connection_id}", dependencies=[Depends(require_service_token)])
async def stop_gmail_watch(connection_id: str):
    """Called by wi_web_service on disconnect and account deletion
    (best-effort), before the grant is revoked: stops the Calendar channel
    and the Gmail watch instead of leaving them to expire."""
    try:
        calendar = await calendar_watch.stop_watch(uuid.UUID(connection_id))
    except Exception:
        logger.exception("calendar channel stop failed connection=%s", connection_id)
        calendar = {"status": "error"}
    result = await watch.stop_watch(uuid.UUID(connection_id))
    result["calendar"] = calendar
    return result
