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
import uuid
from typing import Optional, Tuple

from sqlalchemy import select
from wi_data_access.auth import GoogleOAuthManager
from wi_data_access.models import GoogleConnection, GoogleConnectionStatus
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.whatsapp_signing import mint_token

from ..config import get_settings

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
        return None, connection
    service = manager.build_service(connection, token_data["access_token"], service_name, version)
    return service, connection


async def build_connect_link(user_id: uuid.UUID) -> str:
    """Mints a stateless, signed connect link (wi_data_access.utils.
    whatsapp_signing - no database write at all) and builds the real,
    clickable URL for it - the one place that knows the URL shape
    (wi_web_service's GET /connect/whatsapp/{token}). Shared by
    onboarding_graph.py's start_google_connect and not_connected_message
    below.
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
