"""Turns a user's Google connections into authenticated, ready-to-use connectors.

Every connector needs a live access token (GoogleConnection only ever
persists the encrypted refresh token) and its last sync checkpoint before
it's usable - this is where both get resolved.
"""
from typing import Dict, List
import uuid

from sqlalchemy import select

from wi_data_access.auth import GoogleOAuthManager
from wi_data_access.config import get_settings
from wi_data_access.models import GoogleConnection, GoogleConnectionStatus
from wi_data_access.utils.database import db_manager

from ..config import get_settings as get_ingestion_settings
from ..connectors.base import BaseConnector, ConnectorConfig, ConnectorRegistry
from ..connectors.manager import ConnectorManager
from ..notifications import notify_reconnect_required
# Imported for their ConnectorRegistry.register(...) side effect at module
# load time - see connectors/gmail.py etc.
from ..connectors import gmail as _gmail_connector  # noqa: F401
from ..connectors import calendar as _calendar_connector  # noqa: F401
from . import state as sync_state


async def load_active_connections(user_id: uuid.UUID) -> List[GoogleConnection]:
    """Load the user's active Google connections, ready for initialize_connectors."""
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.user_id == user_id,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
        )
        return list(result.scalars().all())


def connector_types_for_connection(conn: GoogleConnection) -> List[str]:
    """Every registered connector type this connection's granted scopes cover.

    A single connection's OAuth grant commonly covers multiple scopes at
    once (the default consent screen asks for Gmail + Calendar together),
    so this returns a list, not one type - both initialize_connectors below
    and scheduler.py's enqueue_due_syncs need exactly this, and share it
    rather than each re-deriving it. Matched against each registered
    connector's own REQUIRED_SCOPES (via ConnectorRegistry) rather than a
    hardcoded list, so a new connector type needs no edit here to be
    picked up.
    """
    granted = set(conn.granted_scopes)
    return [
        connector_type
        for connector_type in ConnectorRegistry.list_registered()
        if granted & set(ConnectorRegistry.get_required_scopes(connector_type))
    ]


async def _mark_reauth_required_once(connection_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Flips the connection to REAUTH_REQUIRED and notifies the user, but
    only on the transition INTO that state - without the status check,
    every single sync pass that hits the same still-broken connection
    (the recurring cron sweep runs every few hours) would re-notify the
    user each time, for as long as the token stays broken.
    """
    async with db_manager.session() as session:
        conn = await session.get(GoogleConnection, connection_id)
        if conn is None or conn.status == GoogleConnectionStatus.REAUTH_REQUIRED:
            return
        conn.status = GoogleConnectionStatus.REAUTH_REQUIRED
        await session.commit()
    await notify_reconnect_required(user_id)


async def initialize_connectors(
    oauth_manager: GoogleOAuthManager,
    connector_manager: ConnectorManager,
    user_id: uuid.UUID,
    connections: List[GoogleConnection],
) -> Dict[str, BaseConnector]:
    """Authenticate one connector per connection and register it for sync."""
    connectors = {}

    for conn in connections:
        matched_types = connector_types_for_connection(conn)
        if not matched_types:
            continue

        # Resolve a live access token - GoogleConnection only ever persists
        # encrypted_refresh_token, never a plaintext access/refresh token.
        # One token covers every connector type for this connection, so
        # refresh it once and reuse it below.
        token_data = await oauth_manager.refresh_access_token(
            conn.id, conn.encrypted_refresh_token, conn.granted_scopes
        )
        if not token_data:
            await _mark_reauth_required_once(conn.id, user_id)
            continue

        for connector_type in matched_types:
            sync_state_dict = await sync_state.load_sync_state(conn.id, connector_type)
            sync_settings = get_ingestion_settings().sync

            config = ConnectorConfig(
                connector_type=connector_type,
                connection_id=conn.id,
                user_id=user_id,
                access_token=token_data['access_token'],
                refresh_token=token_data['refresh_token'],
                scopes=conn.granted_scopes,
                config={
                    'max_results_per_page': sync_settings.max_results_per_page,
                    # Only consulted by a connector's own incremental-sync
                    # fallback when there's no checkpoint yet (see
                    # BaseConnector.get_sync_window) - full syncs always
                    # get an explicit window from the job message instead.
                    'max_fetch_days': get_settings().ingestion.default_full_sync_days,
                    'batch_size': sync_settings.batch_size,
                    'rate_limit_per_minute': sync_settings.rate_limit_per_minute,
                    'max_retries': sync_settings.max_retries,
                    'retry_backoff_base': sync_settings.retry_backoff_base,
                    'retry_max_backoff': sync_settings.retry_max_backoff,
                    'exclude_categories': sync_settings.exclude_gmail_categories_list,
                }
            )

            connector = ConnectorRegistry.create(
                connector_type,
                config,
                sync_state_dict
            )

            if await connector.authenticate():
                connectors[connector_type] = connector
                connector_manager.register_connector(connector_type, connector)

    return connectors
