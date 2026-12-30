"""Registers a Gmail users.watch() push-notification subscription for one
user's Gmail connection - the call that makes Google start publishing
change notifications to the Pub/Sub topic /webhooks/gmail-pubsub listens
on (main.py). Without this ever being called for a connection, that
webhook never fires for it no matter how correctly the topic/subscription
are wired up on the Google Cloud side.

Gmail's watch has no channel id/resourceId to track - just a historyId
and an expiration (max 7 days). Renewal is just calling register_watch
again. Both the push consumer and the periodic recovery scan check expiry.
"""
import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from wi_common.google import GoogleOAuthManager
from wi_common.google.grants import mark_invalid_grant
from wi_common.google.oauth import InvalidGoogleGrant
from wi_connectors.config import get_settings
from wi_connectors.core import persistence, sources
from wi_connectors.core.connections import mark_reauth_required_once
from wi_connectors.core.kafka import publish

from . import GMAIL_PUSH_TOPIC

logger = logging.getLogger("wi_connectors.wi_google.watch")


async def register_watch(user_id: uuid.UUID) -> dict[str, Any]:
    topic_name = get_settings().app.gmail_pubsub_topic
    if not topic_name:
        return {"status": "not_configured"}

    connections = await persistence.get_active_connections_for_user(user_id)
    connection = next(
        (c for c in connections if "gmail" in sources.names_for_scopes(c.granted_scopes)), None,
    )
    if connection is None:
        return {"status": "no_gmail_connection"}

    oauth_manager = GoogleOAuthManager()
    try:
        token_data = await oauth_manager.refresh_access_token(
            connection.id, connection.encrypted_refresh_token, connection.granted_scopes, raise_on_invalid_grant=True,
        )
    except InvalidGoogleGrant:
        changed = await mark_reauth_required_once(connection.id, user_id, connection.encrypted_refresh_token)
        return {"status": "reauth_required" if changed else "retry_later"}
    if not token_data:
        return {"status": "retry_later"}

    service = oauth_manager.build_service(connection, token_data["access_token"], "gmail", "v1")
    # Excludes promotions/social at the subscription level itself - same
    # category list GmailConnector._wanted_labels() already filters
    # post-fetch (sync.exclude_gmail_categories), applied here so Gmail
    # never sends a Pub/Sub notification for that mail at all, instead of
    # us receiving and then discarding it downstream. Gmail's category
    # tabs are plain system labels (CATEGORY_PROMOTIONS, CATEGORY_SOCIAL,
    # ...) - labelFilterBehavior="exclude" means "notify on everything
    # except a change to one of these labels."
    exclude_labels = [
        f"CATEGORY_{category.upper()}"
        for category in get_settings().sync.exclude_gmail_categories_list
    ]
    request = service.users().watch(
        userId="me",
        body={
            "topicName": topic_name,
            "labelIds": exclude_labels,
            "labelFilterBehavior": "exclude",
        },
    )
    response = await asyncio.to_thread(request.execute)

    expiration_at = datetime.fromtimestamp(int(response["expiration"]) / 1000, tz=UTC)
    await persistence.save_watch_channel(connection.id, "gmail", expiration_at=expiration_at)

    # First connect (no checkpoint yet): queue one sync right away instead
    # of waiting for the first new email. That sync takes
    # GmailConnector's no-checkpoint path - fetch the last
    # INGESTION_GMAIL_CATCHUP_DAYS of mail, then checkpoint at the
    # mailbox's current historyId - and every push after it goes
    # incremental. Same Kafka topic the webhook publishes to, so it runs
    # through exactly the same consumer.
    existing = await persistence.load_sync_state(connection.id, "gmail")
    if not existing or not existing.get("last_sync_token"):
        await publish(
            GMAIL_PUSH_TOPIC,
            key=str(user_id),
            payload={
                "user_id": str(user_id),
                "history_id": None,
                "received_at": datetime.now(UTC).isoformat(),
                "reason": "initial_catch_up",
            },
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


_RENEW_WHEN_EXPIRING_WITHIN = timedelta(days=2)


async def renew_watch_if_expiring(user_id: uuid.UUID, connection_id: uuid.UUID) -> None:
    """Renew on push as well as during periodic recovery."""
    expires_at = await persistence.get_watch_expiration(connection_id, "gmail")
    if expires_at is not None and expires_at - datetime.now(UTC) > _RENEW_WHEN_EXPIRING_WITHIN:
        return
    await register_watch(user_id)


async def stop_watch(connection_id: uuid.UUID) -> dict[str, Any]:
    """Tells Gmail to stop pushing notifications for this connection
    (users.stop) - called on disconnect so Google isn't left trying to
    notify a connection that's no longer active for the rest of its
    7-day lifetime. Purely a courtesy: not calling this wouldn't break
    anything (main.py's webhook only looks up ACTIVE connections by
    email, so a stray notification for a disconnected one is already
    just ignored), it only stops the unnecessary traffic/API calls.

    Takes connection_id, not user_id - the caller (wi_web_service's
    disconnect_google) already flips the connection's status to
    DISCONNECTED in its own transaction before calling this, so looking
    it up by "the user's active connection" would always find nothing.
    """
    connection = await persistence.get_connection_by_id(connection_id)
    if connection is None:
        return {"status": "no_such_connection"}

    oauth_manager = GoogleOAuthManager()
    try:
        token_data = await oauth_manager.refresh_access_token(
            connection.id, connection.encrypted_refresh_token, connection.granted_scopes, raise_on_invalid_grant=True,
        )
    except InvalidGoogleGrant:
        changed = await mark_invalid_grant(connection.id, connection.encrypted_refresh_token)
        return {"status": "reauth_required" if changed else "retry_later"}
    if not token_data:
        return {"status": "retry_later"}

    service = oauth_manager.build_service(connection, token_data["access_token"], "gmail", "v1")
    await asyncio.to_thread(service.users().stop(userId="me").execute)

    logger.info("stopped gmail watch connection=%s", connection_id)
    return {"status": "stopped"}
