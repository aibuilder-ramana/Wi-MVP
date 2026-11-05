"""Internal helper shared by email_tool.py and calendar_tool.py - not a
tool itself, just the OAuth/service-building boilerplate both need.

Deliberately a new, lightweight module rather than reusing
GmailConnector/CalendarConnector (wi_producer/connectors/) - those are
built around ConnectorConfig/SyncWindow and a scheduled SyncJob lifecycle
(wi_producer/sync/connections.py), the wrong shape for a one-off live
call, and reusing them would add a wi_super_root -> wi_producer
dependency that doesn't exist today. This uses the same underlying
primitive those connectors use underneath (GoogleOAuthManager.build_service)
directly.
"""
import asyncio
import logging
import uuid
from typing import Optional, Tuple

from sqlalchemy import select
from wi_data_access.auth import GoogleOAuthManager
from wi_data_access.models import GoogleConnection, GoogleConnectionStatus, User
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.whatsapp_signing import mint_token
from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig, Sent

from ..config import get_settings

logger = logging.getLogger("wi_super_root.agent.helpers._google_connection")

_whatsapp_client = MetaWhatsAppClient(MetaWhatsAppConfig())

# New connections request gmail.send (narrowed from gmail.modify
# 2026-10-29 - see google_oauth.py's SCOPES docstring for why). An
# account connected before that change may still only have
# GMAIL_MODIFY_SCOPE on file - its grant includes send capability even
# though the scope string differs, so confirm_send_email's gate checks
# for either, not just the new one.
GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
GMAIL_MODIFY_SCOPE = "https://www.googleapis.com/auth/gmail.modify"
_CONNECT_LINK_PURPOSE = "connect"

# Marks a ToolMessage whose text should be used verbatim-or-not-at-all
# (see graph.py's _VERBATIM_ARTIFACT_KINDS) - empty text means "already
# sent directly via the real wi_connect_google_v1 template, say nothing
# else." Without this, the model would narrate its own extra sentence on
# top of that template every time (confirmed live 2026-11-05, reported
# as an unwanted second message alongside the real connect button).
CONNECT_ARTIFACT_KIND = "connect_prompt"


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
    REAUTH_REQUIRED), same reasoning as wi_producer/sync/connections.py's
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


def _mint_connect_token(user_id: uuid.UUID) -> str:
    return mint_token(_CONNECT_LINK_PURPOSE, user_id)


async def build_connect_link(user_id: uuid.UUID) -> str:
    """Mints a stateless, signed connect link (wi_data_access.utils.
    whatsapp_signing - no database write at all) and builds the real,
    clickable URL for it - the one place that knows the URL shape
    (wi_web_service's GET /connect/whatsapp/{token}). Used for the
    plain-text fallback below and by connector_tool.py's connect_account.
    """
    token = _mint_connect_token(user_id)
    base_url = get_settings().app.web_service_url.rstrip("/")
    return f"{base_url}/connect/whatsapp/{token}"


async def send_connect_prompt(user_id: uuid.UUID) -> Optional[str]:
    """Sends the real wi_connect_google_v1 template (a native URL button
    - richer than a plain pasted link) directly as its own WhatsApp
    message. Returns a short confirmation string on success, or None if
    the send itself failed - callers fall back to a plain-text link in
    that case, so the link is never lost.

    wi_connect_google_v1 is currently MARKETING category, not UTILITY -
    Meta's classifier re-assigned it even after a 2026-10-31 rewrite to
    plain account-status language (the only override path, forcing a
    category via the edit API, was removed by Meta ~April 2025). A
    MARKETING send can be rejected for a user who hasn't given marketing
    opt-in, which this function's None-on-failure return is specifically
    there to catch - not a bug, an accepted limitation of this template's
    current category.
    """
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
    if user is None or not user.phone_number:
        return None
    token = _mint_connect_token(user_id)
    to_number = user.phone_number.lstrip("+")
    result = await asyncio.to_thread(
        _whatsapp_client.send_url_button_template, to_number, "wi_connect_google_v1", "en", token,
    )
    if isinstance(result, Sent):
        return "I just sent you a button to connect your Google account - tap it to continue."
    logger.warning("wi_connect_google_v1 send failed for user %s: %r", user_id, result)
    return None


async def not_connected_message(user_id: uuid.UUID, connection: Optional[GoogleConnection]) -> Tuple[str, dict]:
    """Shared reply for every tool's `service is None` case - a real,
    clickable one-click connect/reconnect prompt (same mechanism as
    WhatsApp-first onboarding's connect step), not a dead sentence.
    Deliberately NOT gated at the pipeline level anymore (see
    pipeline.py's module docstring) - a not-yet-connected user still
    reaches the real agent for anything that doesn't need Google at all
    (general knowledge, web search); this is what fires only when a tool
    that actually needs Google gets called and finds nothing to work
    with, so the prompt is specific to the question that triggered it.

    Returns (content, artifact) - callers must be declared with
    @tool(response_format="content_and_artifact") and relay this return
    value directly. When the real template send succeeds, artifact's
    text is empty: the template is already the whole reply, and without
    this the model would still add its own sentence on top of it.
    """
    sent = await send_connect_prompt(user_id)
    if sent is not None:
        return sent, {"kind": CONNECT_ARTIFACT_KIND, "text": ""}
    link = await build_connect_link(user_id)
    if connection is None:
        text = f"You haven't connected your Google account yet - connect here: {link}"
    else:
        text = f"Your Google connection needs to be refreshed - reconnect here: {link}"
    return text, {"kind": CONNECT_ARTIFACT_KIND, "text": text}
