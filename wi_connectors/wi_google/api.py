"""wi_google's HTTP routes: the Pub/Sub webhook Google calls, and the
watch register/stop calls wi_web_service makes on connect/disconnect."""
import base64
import json
import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request

from wi_common.db.session import db_manager
from wi_common.security.service_auth import require_service_token, verify_pubsub_push
from wi_common.utils.phone import find_user_by_phone

from wi_connectors.core import persistence
from wi_connectors.core.kafka import publish

from . import GMAIL_PUSH_TOPIC
from . import watch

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
        await publish(
            GMAIL_PUSH_TOPIC,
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


@router.post("/push/gmail/watch/{user_id}", dependencies=[Depends(require_service_token)])
async def register_gmail_watch(user_id: str):
    """Registers (or re-registers) a user's Gmail watch - called by
    wi_web_service right after Google connects. On a first connect this
    also queues the initial catch-up sync (see watch.register_watch)."""
    return await watch.register_watch(uuid.UUID(user_id))


@router.post("/push/gmail/watch-by-phone/{phone_number}", dependencies=[Depends(require_service_token)])
async def register_gmail_watch_by_phone(phone_number: str):
    """Same, keyed by WhatsApp phone number - for manual testing/ops."""
    async with db_manager.session() as session:
        user = await find_user_by_phone(session, phone_number)
        if user is None:
            return {"status": "no_such_user"}
        user_id = user.id
    return await watch.register_watch(user_id)


@router.post("/push/gmail/stop/{connection_id}", dependencies=[Depends(require_service_token)])
async def stop_gmail_watch(connection_id: str):
    """Called by wi_web_service's disconnect_google (best-effort) so a
    disconnected connection's Gmail watch stops instead of running until
    its own 7-day expiry."""
    return await watch.stop_watch(uuid.UUID(connection_id))
