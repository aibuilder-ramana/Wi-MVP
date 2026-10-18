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

GMAIL_MODIFY_SCOPE = "https://www.googleapis.com/auth/gmail.modify"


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
