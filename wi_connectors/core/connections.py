"""A user's Google connections -> authenticated connectors, ready to sync.

GoogleConnection only stores the encrypted refresh token, so each sync
starts by getting a fresh access token. If Google refuses (the user revoked
access), the connection is marked REAUTH_REQUIRED and the user is told once.
"""
import uuid

from wi_common.config import get_settings
from wi_common.google import GoogleOAuthManager
from wi_common.google.grants import mark_invalid_grant
from wi_common.google.oauth import InvalidGoogleGrant, RefreshedGoogleToken
from wi_connectors.config import get_settings as get_ingestion_settings
from wi_connectors.core import persistence, sources
from wi_connectors.core.connector import BaseConnector, ConnectorConfig
from wi_connectors.core.notifications import notify_reconnect_required

# Importing wi_google registers the "gmail" and "calendar" sources.
from wi_connectors.wi_google import connector as _gmail_connector  # noqa: F401 - imported to register the sources


async def connect(user_id: uuid.UUID, source_names: list[str]) -> dict[str, BaseConnector]:
    """One authenticated connector per requested source, keyed by source name.
    A source the user hasn't granted, or whose token is revoked, is left out."""
    oauth = GoogleOAuthManager()
    connectors: dict[str, BaseConnector] = {}

    for connection in await persistence.get_active_connections_for_user(user_id):
        wanted = [name for name in sources.names_for_scopes(connection.granted_scopes) if name in source_names]
        if not wanted:
            continue

        # One access token covers every source on this connection.
        try:
            token = await oauth.refresh_access_token(
                connection.id, connection.encrypted_refresh_token, connection.granted_scopes,
                raise_on_invalid_grant=True,
            )
        except InvalidGoogleGrant:
            await mark_reauth_required_once(connection.id, user_id, connection.encrypted_refresh_token)
            continue
        if not token:
            continue

        for name in wanted:
            config = _connector_config(name, connection.id, user_id, token, connection.granted_scopes)
            checkpoint = await persistence.load_sync_state(connection.id, name)
            connector = sources.get(name).connector(config, checkpoint)
            if await connector.authenticate():
                connectors[name] = connector

    return connectors


def _connector_config(
    name: str, connection_id: uuid.UUID, user_id: uuid.UUID, token: RefreshedGoogleToken, scopes: list[str],
) -> ConnectorConfig:
    sync = get_ingestion_settings().sync
    return ConnectorConfig(
        connector_type=name,
        connection_id=connection_id,
        user_id=user_id,
        access_token=token["access_token"],
        refresh_token=token["refresh_token"],
        scopes=scopes,
        config={
            "max_results_per_page": sync.max_results_per_page,
            # Days fetched when there is no usable checkpoint (first connect,
            # or Gmail says the saved historyId is too old).
            "catchup_days": get_settings().ingestion.gmail_catchup_days,
            "batch_size": sync.batch_size,
            "rate_limit_per_minute": sync.rate_limit_per_minute,
            "max_retries": sync.max_retries,
            "retry_backoff_base": sync.retry_backoff_base,
            "retry_max_backoff": sync.retry_max_backoff,
            "exclude_categories": sync.exclude_gmail_categories_list,
        },
    )


async def mark_reauth_required_once(connection_id: uuid.UUID, user_id: uuid.UUID, failed_token: str) -> bool:
    """Notify only on the change INTO reauth-required, not on every later push."""
    if await mark_invalid_grant(connection_id, failed_token):
        await notify_reconnect_required(user_id)
        return True
    return False
