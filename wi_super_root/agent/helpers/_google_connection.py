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
from wi_data_access.models import GoogleConnection, GoogleConnectionStatus
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.whatsapp_signing import mint_token

from ..config import get_settings

logger = logging.getLogger("wi_super_root.agent.helpers._google_connection")

# New connections request gmail.send (narrowed from gmail.modify
# 2026-10-29 - see google_oauth.py's SCOPES docstring for why). An
# account connected before that change may still only have
# GMAIL_MODIFY_SCOPE on file - its grant includes send capability even
# though the scope string differs, so confirm_send_email's gate checks
# for either, not just the new one.
GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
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


async def _record_refresh_failure(connection_id: uuid.UUID) -> None:
    """A real refresh failure used to be a single log line
    (GoogleOAuthManager.refresh_access_token's own logger.exception) with
    nothing persisted - lost the moment this service next redeploys.
    Flipping status to REAUTH_REQUIRED here is itself the persisted
    record: it's what the next find-an-active-connection query actually
    acts on, and TimestampMixin's updated_at auto-bumps on this same
    write, so "did this fail, and roughly when" is answerable straight
    off the connection row - no separate event table needed for a
    single-column signal. Transition-only (skips the write if already
    REAUTH_REQUIRED), same reasoning as wi_ingestion/sync/connections.py's
    own _mark_reauth_required_once: don't touch the row again on every
    single message hitting the same still-broken connection.
    """
    async with db_manager.session() as session:
        connection = await session.get(GoogleConnection, connection_id)
        if connection is None or connection.status == GoogleConnectionStatus.REAUTH_REQUIRED:
            return
        connection.status = GoogleConnectionStatus.REAUTH_REQUIRED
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
        await _record_refresh_failure(connection.id)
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
