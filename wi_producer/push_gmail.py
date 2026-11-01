"""Registers a Gmail users.watch() push-notification subscription for one
user's Gmail connection - the call that makes Google start publishing
change notifications to the Pub/Sub topic /webhooks/gmail-pubsub listens
on (main.py). Without this ever being called for a connection, that
webhook never fires for it no matter how correctly the topic/subscription
are wired up on the Google Cloud side.

Gmail's watch (unlike Calendar's channel-based push) has no channel id/
resourceId to track - just a historyId and an expiration (max 7 days,
Google's own docs recommend renewing daily). Renewal is just calling
register_watch again; Gmail's watch() is idempotent per account, so there
is no separate "renew" vs. "register" call.
"""
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict

from wi_data_access.auth import GoogleOAuthManager

from . import persistence
from .config import get_settings
from .sync.connections import connector_types_for_connection

logger = logging.getLogger("wi_producer.push_gmail")


async def register_watch(user_id: uuid.UUID) -> Dict[str, Any]:
    topic_name = get_settings().app.gmail_pubsub_topic
    if not topic_name:
        raise RuntimeError("GMAIL_PUBSUB_TOPIC is not configured")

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
    response = service.users().watch(
        userId="me",
        body={"topicName": topic_name, "labelFilterBehavior": "include"},
    ).execute()

    expiration_at = datetime.fromtimestamp(int(response["expiration"]) / 1000, tz=timezone.utc)
    await persistence.save_watch_channel(connection.id, "gmail", expiration_at=expiration_at)

    # Seed the incremental checkpoint if this connection has never run one
    # before - otherwise the very first push notification would fall back
    # to GmailConnector's no-checkpoint catch-up fetch instead of a clean
    # history.list from here forward.
    existing = await persistence.load_sync_state(connection.id, "gmail")
    if not existing or not existing.get("last_sync_token"):
        await persistence.save_sync_state(
            connection.id, "gmail",
            {"last_sync_token": response["historyId"], "sync_status": "ACTIVE"},
        )

    logger.info(
        "registered gmail watch user=%s connection=%s expires=%s",
        user_id, connection.id, expiration_at.isoformat(),
    )
    return {
        "status": "watching",
        "connection_id": str(connection.id),
        "history_id": response["historyId"],
        "expiration": expiration_at.isoformat(),
    }
