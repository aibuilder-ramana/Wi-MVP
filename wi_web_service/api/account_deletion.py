"""Ending a Google connection and deleting an account, in one place.

end_google_connection - used by disconnect and by account deletion:
  1. cancel any running sync and stop the Gmail watch (wi_connectors) -
     the watch stop needs a live token, so this happens first;
  2. revoke the grant at Google (oauth2.googleapis.com/revoke);
  3. forget the encrypted refresh token.

delete_account - DELETE /api/me: ends every Google connection, then asks
wi_super_root to delete everything else (LangGraph threads, the graph,
the user row and everything cascading from it). Raises if that last step
fails, so the user sees an error and can retry, instead of a half-deleted
account.
"""
import logging
import uuid

import httpx
from sqlalchemy import select

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import GoogleConnection, GoogleConnectionStatus
from wi_common.db.session import db_manager
from wi_common.google.oauth import revoke_google_access
from wi_common.security.service_auth import service_headers
from wi_web_service.config import get_settings

logger = logging.getLogger("wi_web_service.account_deletion")


class AccountDeletionFailed(Exception):
    pass


async def end_google_connection(connection_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    """Returns True if Google confirmed the revocation."""
    async with db_manager.session() as session:
        connection = await session.get(GoogleConnection, connection_id)
        if connection is None or connection.user_id != user_id:
            return False
        token = connection.encrypted_refresh_token
    pipeline_url = get_data_access_settings().ingestion.pipeline_url
    async with httpx.AsyncClient(timeout=10.0, headers=service_headers()) as client:
        for path in (f"/sync/cancel/{user_id}", f"/push/gmail/stop/{connection_id}"):
            try:
                await client.post(f"{pipeline_url}{path}")
            except httpx.HTTPError:
                logger.error("could not reach wi_connectors for %s", path.split("/")[1], exc_info=True)

    revoked = await revoke_google_access(token)
    if not revoked:
        logger.error("google revocation not confirmed for connection=%s", connection_id)

    async with db_manager.session() as session:
        connection = await session.get(GoogleConnection, connection_id, with_for_update=True)
        if connection is not None and connection.encrypted_refresh_token == token:
            connection.status = GoogleConnectionStatus.DISCONNECTED
            connection.encrypted_refresh_token = ""
    return revoked


async def delete_account(user_id: uuid.UUID) -> None:
    async with db_manager.session() as session:
        connection_ids = (await session.execute(
            select(GoogleConnection.id).where(
                GoogleConnection.user_id == user_id, GoogleConnection.encrypted_refresh_token != "",
            )
        )).scalars().all()
    for connection_id in connection_ids:
        await end_google_connection(connection_id, user_id)

    super_root_url = get_settings().admin.super_root_url
    try:
        async with httpx.AsyncClient(timeout=60.0, headers=service_headers()) as client:
            response = await client.delete(f"{super_root_url}/internal/users/{user_id}")
            response.raise_for_status()
    except httpx.HTTPError as error:
        raise AccountDeletionFailed(str(error)) from error
