"""Internal helper shared by email_tool.py and calendar_tool.py - not a
tool itself, just the OAuth/service-building boilerplate both need.

Deliberately a new, lightweight module rather than reusing
GmailConnector/CalendarConnector (wi_ingestion/connectors/) - those are
built around ConnectorConfig/SyncWindow and a scheduled SyncJob lifecycle
(wi_ingestion/sync/connections.py), the wrong shape for a one-off live
call, and reusing them would add a wi_super_root -> wi_ingestion
dependency that doesn't exist today. This uses the same underlying
primitive those connectors use underneath (GoogleOAuthManager.build_service)
directly.
"""
import logging
import uuid
from typing import Optional, Tuple

from sqlalchemy import select
from wi_data_access.auth import GoogleOAuthManager
from wi_data_access.models import GoogleConnection, GoogleConnectionStatus, OAuthEvent, OAuthEventType
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.whatsapp_signing import mint_token

from ..config import get_settings

logger = logging.getLogger("wi_super_root.agent.tools._google_connection")

GMAIL_MODIFY_SCOPE = "https://www.googleapis.com/auth/gmail.modify"
_CONNECT_LINK_PURPOSE = "connect"


async def _load_active_connection(user_id: uuid.UUID) -> Optional[GoogleConnection]:
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.user_id == user_id,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
        )
        return result.scalars().first()


async def _record_refresh_failure(connection_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """A real refresh failure used to be a single log line
    (GoogleOAuthManager.refresh_access_token's own logger.exception) with
    nothing written to the database - lost the moment this service next
    redeploys, and OAuthEventType.TOKEN_REFRESH_FAILED/REAUTH_REQUIRED
    sat defined but never actually written anywhere in this codebase.
    Mirrors wi_ingestion/sync/connections.py's own
    _mark_reauth_required_once (transition-only, so a still-broken
    connection doesn't get re-recorded on every single message) - kept
    as a separate copy rather than a shared import, since reusing
    wi_ingestion's version would add a wi_super_root -> wi_ingestion
    dependency that doesn't exist today (same reasoning as this module's
    own docstring). Doesn't send its own notification the way
    wi_ingestion's version does - not_connected_message already tells
    the user inline, in the same reply, so a separate push would be
    redundant here.
    """
    async with db_manager.session() as session:
        connection = await session.get(GoogleConnection, connection_id)
        if connection is None or connection.status == GoogleConnectionStatus.REAUTH_REQUIRED:
            return
        connection.status = GoogleConnectionStatus.REAUTH_REQUIRED
        session.add(OAuthEvent(
            user_id=user_id, connection_id=connection_id,
            event_type=OAuthEventType.TOKEN_REFRESH_FAILED,
            reason="Live Google tool call failed to refresh the access token",
        ))
        await session.commit()
    logger.warning("connection %s flipped to REAUTH_REQUIRED after a live refresh failure", connection_id)


async def authed_service(
    user_id: uuid.UUID, service_name: str, version: str
) -> Tuple[Optional[object], Optional[GoogleConnection]]:
    """Returns (service, connection), or (None, None)/(None, connection) if
    no active connection exists or the token refresh failed - callers
    check for None rather than catching an exception, since "not
    connected" is routine, not exceptional, for this tool.
    """
    connection = await _load_active_connection(user_id)
    if connection is None:
        return None, None
    manager = GoogleOAuthManager()
    token_data = await manager.refresh_access_token(
        connection.id, connection.encrypted_refresh_token, connection.granted_scopes,
    )
    if token_data is None:
        await _record_refresh_failure(connection.id, user_id)
        return None, connection
    service = manager.build_service(connection, token_data["access_token"], service_name, version)
    return service, connection


async def build_connect_link(user_id: uuid.UUID) -> str:
    """Mints a stateless, signed connect link (wi_data_access.utils.
    whatsapp_signing - no database write at all) and builds the real,
    clickable URL for it - the one place that knows the URL shape
    (wi_web_service's GET /connect/whatsapp/{token}). Shared by
    connector_tool.py's connect_account and not_connected_message below.
    """
    token = mint_token(_CONNECT_LINK_PURPOSE, user_id)
    base_url = get_settings().app.web_service_url.rstrip("/")
    return f"{base_url}/connect/whatsapp/{token}"


async def not_connected_message(user_id: uuid.UUID, connection: Optional[GoogleConnection]) -> str:
    """Shared reply for every tool's `service is None` case - a real,
    clickable one-click connect/reconnect link (same mechanism as
    WhatsApp-first onboarding's connect step), not a dead sentence.
    Deliberately NOT gated at the pipeline level anymore (see
    pipeline.py's module docstring) - a not-yet-connected user still
    reaches the real agent for anything that doesn't need Google at all
    (general knowledge, web search); this is what fires only when a tool
    that actually needs Google gets called and finds nothing to work
    with, so the prompt is specific to the question that triggered it.
    """
    link = await build_connect_link(user_id)
    if connection is None:
        return f"You haven't connected your Google account yet - connect here: {link}"
    return f"Your Google connection needs to be refreshed - reconnect here: {link}"
