"""Internal helper shared by swiggy_tool.py's tools - not a tool itself,
just the OAuth/token-cache/MCP-call boilerplate. Mirrors
user/connections/google.py's authed_service/not_connected_message shape, with
one real difference: Swiggy's access token is cached WITH an expiry
(refreshed ahead of time, not live on every call) because its refresh
token rotates on every use - see SwiggyConnection's own docstring.
"""
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Awaitable, Callable, Optional

from sqlalchemy import select

from wi_common.db.models import SwiggyConnection, SwiggyConnectionStatus, User
from wi_common.db.session import db_manager
from wi_common.security.encryption import TokenEncryption
from wi_common.security.whatsapp_signing import mint_token
from wi_common.swiggy import SwiggyOAuthManager
from wi_common.swiggy.client import call_tool as _mcp_call_tool
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.tools.user.connections.swiggy")

_CONNECT_LINK_PURPOSE = "connect_swiggy"
# Refresh slightly before the stored expiry, not exactly at it, so a
# token that's about to be used for a real call never gets rejected
# mid-flight by the server's own clock.
_REFRESH_BUFFER = timedelta(minutes=5)

encryption = TokenEncryption()
oauth_manager = SwiggyOAuthManager()

SwiggyCaller = Callable[..., Awaitable[Any]]


async def _load_active_connection(user_id: uuid.UUID) -> SwiggyConnection | None:
    async with db_manager.session() as session:
        result = await session.execute(
            select(SwiggyConnection).where(
                SwiggyConnection.user_id == user_id,
                SwiggyConnection.status == SwiggyConnectionStatus.ACTIVE,
            )
        )
        return result.scalars().first()


async def _record_refresh_failure(connection_id: uuid.UUID) -> None:
    async with db_manager.session() as session:
        connection = await session.get(SwiggyConnection, connection_id)
        if connection is None or connection.status == SwiggyConnectionStatus.REAUTH_REQUIRED:
            return
        connection.status = SwiggyConnectionStatus.REAUTH_REQUIRED
        await session.commit()
    logger.warning("swiggy connection %s flipped to REAUTH_REQUIRED after a live refresh failure", connection_id)


async def _ensure_fresh_access_token(connection: SwiggyConnection) -> str | None:
    if connection.access_token_expires_at - _REFRESH_BUFFER > datetime.now(UTC):
        access_token: str = encryption.decrypt(connection.encrypted_access_token)["access_token"]
        return access_token

    refresh_token = encryption.decrypt(connection.encrypted_refresh_token)["refresh_token"]
    tokens = await oauth_manager.refresh_access_token(refresh_token)
    if tokens is None:
        await _record_refresh_failure(connection.id)
        return None

    async with db_manager.session() as session:
        row = await session.get(SwiggyConnection, connection.id)
        if row is not None:
            row.encrypted_access_token = encryption.encrypt({"access_token": tokens.access_token})
            row.encrypted_refresh_token = encryption.encrypt({"refresh_token": tokens.refresh_token})
            row.access_token_expires_at = tokens.expires_at
            row.last_token_refresh_at = datetime.now(UTC)
            await session.commit()
    return tokens.access_token


async def authed_swiggy(user_id: uuid.UUID) -> tuple[SwiggyCaller | None, SwiggyConnection | None]:
    """Returns (call_tool, connection), or (None, None)/(None, connection)
    if no active connection exists or the token refresh failed -
    callers check for None rather than catching an exception, same
    convention as _google_connection.authed_service.

    `call_tool(server, tool_name, arguments, retryable=True)` is a
    closure over the live access token - see wi_common/swiggy/client.py.
    """
    connection = await _load_active_connection(user_id)
    if connection is None:
        return None, None
    access_token = await _ensure_fresh_access_token(connection)
    if access_token is None:
        return None, connection

    async def call_tool(server: str, tool_name: str, arguments: dict[str, Any], retryable: bool = True) -> Any:
        return await _mcp_call_tool(server, tool_name, arguments, access_token, retryable=retryable)

    return call_tool, connection


def _mint_connect_token(user_id: uuid.UUID) -> str:
    return mint_token(_CONNECT_LINK_PURPOSE, user_id)


async def build_connect_link(user_id: uuid.UUID) -> str:
    token = _mint_connect_token(user_id)
    base_url = get_settings().app.web_service_url.rstrip("/")
    return f"{base_url}/connect/swiggy#{token}"   # #fragment: never sent to a server (CASA 2.1.1)


async def not_connected_message(user_id: uuid.UUID, connection: SwiggyConnection | None) -> str:
    """Plain-text connect/reconnect link - unlike Google, there's no
    approved WhatsApp template for this yet (that's a separate Meta
    submission), so this always falls back to the link form of
    _google_connection.not_connected_message rather than attempting a
    template send.
    """
    link = await build_connect_link(user_id)
    if connection is None:
        return f"You haven't connected your Swiggy account yet - connect here: {link}"
    return f"Your Swiggy connection needs to be refreshed - reconnect here: {link}"
