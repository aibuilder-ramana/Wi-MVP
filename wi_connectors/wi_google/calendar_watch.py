"""Calendar push channels: events.watch() on the user's primary calendar.

Calendar has no Pub/Sub. Google posts a bodiless notification straight to
CALENDAR_WEBHOOK_URL (/webhooks/google-calendar), carrying the channel id
and the secret token we chose when creating the channel; the webhook
checks both before queuing a sync.

Renewal runs during the periodic recovery scan and after each Calendar
and Gmail sync. A new channel is created before the old one is stopped, so
there is no gap. The same check also creates a first channel for users who
connected before Calendar push existed, on their next Gmail notification.
"""
import asyncio
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from wi_common.db.models import GoogleConnection
from wi_common.google import GoogleOAuthManager
from wi_common.google.oauth import InvalidGoogleGrant
from wi_connectors.config import get_settings
from wi_connectors.core import persistence, sources
from wi_connectors.core.connections import mark_reauth_required_once
from wi_connectors.core.kafka import publish

from . import CALENDAR_PUSH_TOPIC
from .calendar_connector import CALENDAR_ID

logger = logging.getLogger("wi_connectors.wi_google.calendar_watch")

CONNECTOR_TYPE = "calendar"
CHANNEL_TTL = timedelta(days=7)
_RENEW_WHEN_EXPIRING_WITHIN = timedelta(days=2)


async def _calendar_connection(user_id: uuid.UUID) -> GoogleConnection | None:
    connections = await persistence.get_active_connections_for_user(user_id)
    return next((c for c in connections if CONNECTOR_TYPE in sources.names_for_scopes(c.granted_scopes)), None)


async def _calendar_service(oauth_manager: GoogleOAuthManager, connection: GoogleConnection) -> Any:
    """The Calendar API client (an untyped googleapiclient Resource), or
    None when the grant can no longer be refreshed."""
    token_data = await oauth_manager.refresh_access_token(
        connection.id, connection.encrypted_refresh_token, connection.granted_scopes, raise_on_invalid_grant=True,
    )
    if not token_data:
        return None
    return oauth_manager.build_service(connection, token_data["access_token"], "calendar", "v3")


async def _stop_channel(service: Any, channel_id: str, resource_id: str | None) -> None:
    if not resource_id:
        return
    try:
        await asyncio.to_thread(
            service.channels().stop(body={"id": channel_id, "resourceId": resource_id}).execute
        )
    except Exception:
        # Best-effort: a channel we no longer track is ignored by the
        # webhook anyway, and it expires by itself.
        logger.warning("could not stop calendar channel=%s", channel_id, exc_info=True)


async def register_watch(user_id: uuid.UUID) -> dict[str, Any]:
    address = get_settings().app.calendar_webhook_url
    if not address:
        return {"status": "not_configured"}

    connection = await _calendar_connection(user_id)
    if connection is None:
        return {"status": "no_calendar_connection"}

    oauth_manager = GoogleOAuthManager()
    try:
        service = await _calendar_service(oauth_manager, connection)
    except InvalidGoogleGrant:
        changed = await mark_reauth_required_once(connection.id, user_id, connection.encrypted_refresh_token)
        return {"status": "reauth_required" if changed else "retry_later"}
    if service is None:
        return {"status": "retry_later"}

    previous = await persistence.get_watch_channel(connection.id, CONNECTOR_TYPE)
    channel_id = str(uuid.uuid4())
    channel_token = secrets.token_urlsafe(32)
    response = await asyncio.to_thread(
        service.events().watch(
            calendarId=CALENDAR_ID,
            body={
                "id": channel_id,
                "type": "web_hook",
                "address": address,
                "token": channel_token,
                "params": {"ttl": str(int(CHANNEL_TTL.total_seconds()))},
            },
        ).execute
    )
    expiration_at = datetime.fromtimestamp(int(response["expiration"]) / 1000, tz=UTC)
    await persistence.save_watch_channel(
        connection.id, CONNECTOR_TYPE, expiration_at=expiration_at, channel_id=channel_id,
        channel_resource_id=response.get("resourceId"), channel_token=channel_token,
    )
    if previous is not None:
        await _stop_channel(service, previous["channel_id"], previous["resource_id"])

    # First channel for this connection: queue the first sync now (it takes
    # the catch-up path) rather than waiting for the first calendar change.
    existing = await persistence.load_sync_state(connection.id, CONNECTOR_TYPE)
    if not existing or not existing.get("last_sync_token"):
        await publish(
            CALENDAR_PUSH_TOPIC,
            key=str(user_id),
            payload={
                "user_id": str(user_id),
                "received_at": datetime.now(UTC).isoformat(),
                "reason": "initial_catch_up",
            },
        )

    logger.info(
        "registered calendar channel user=%s connection=%s expires=%s",
        user_id, connection.id, expiration_at.isoformat(),
    )
    return {"status": "watching", "connection_id": str(connection.id), "expiration": expiration_at.isoformat()}


async def renew_if_expiring(user_id: uuid.UUID) -> None:
    """Creates the channel if there is none, or replaces it when it is
    within _RENEW_WHEN_EXPIRING_WITHIN of expiring. Cheap when nothing is
    due: two small DB reads."""
    if not get_settings().app.calendar_webhook_url:
        return
    connection = await _calendar_connection(user_id)
    if connection is None:
        return
    channel = await persistence.get_watch_channel(connection.id, CONNECTOR_TYPE)
    expires_at = channel["expiration_at"] if channel else None
    if expires_at is not None and expires_at - datetime.now(UTC) > _RENEW_WHEN_EXPIRING_WITHIN:
        return
    await register_watch(user_id)


async def stop_watch(connection_id: uuid.UUID) -> dict[str, Any]:
    """On disconnect or account deletion: stop the channel at Google and
    forget it. Called before the Google grant is revoked."""
    channel = await persistence.get_watch_channel(connection_id, CONNECTOR_TYPE)
    if channel is None:
        return {"status": "no_channel"}
    connection = await persistence.get_connection_by_id(connection_id)
    if connection is not None and connection.encrypted_refresh_token:
        try:
            service = await _calendar_service(GoogleOAuthManager(), connection)
        except InvalidGoogleGrant:
            service = None
        if service is not None:
            await _stop_channel(service, channel["channel_id"], channel["resource_id"])
    await persistence.save_watch_channel(connection_id, CONNECTOR_TYPE)
    logger.info("stopped calendar channel connection=%s", connection_id)
    return {"status": "stopped"}
