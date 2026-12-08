"""Internal helper shared by email_tool.py and calendar_tool.py - not a
tool itself, just the OAuth/service-building boilerplate both need.

Deliberately a new, lightweight module rather than reusing
GmailConnector (wi_connectors/connectors/) - that is built around
ConnectorConfig and the push-triggered sync lifecycle
(wi_connectors/sync/connections.py), the wrong shape for a one-off live
call, and reusing them would add a wi_super_root -> wi_connectors
dependency that doesn't exist today. This uses the same underlying
primitive those connectors use underneath (GoogleOAuthManager.build_service)
directly.
"""
import asyncio
import logging
import uuid
from typing import Any, Optional, Tuple

from sqlalchemy import select

from wi_common.db.models import GoogleConnection, GoogleConnectionStatus, User
from wi_common.db.session import db_manager
from wi_common.google import GoogleOAuthManager
from wi_common.security.whatsapp_signing import mint_token
from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig
from wi_super_root.agent import channel as agent_channel
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.connections.google")

_whatsapp_client = MetaWhatsAppClient(MetaWhatsAppConfig())

# New connections request gmail.send (narrowed from gmail.modify
# 2026-10-29 - see google_oauth.py's SCOPES docstring for why). An
# account connected before that change may still only have
# GMAIL_MODIFY_SCOPE on file - its grant includes send capability even
# though the scope string differs, so the send gate checks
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
# The text of the connect button's message (the Wi app shows it too: web_chat.py).
CONNECT_BUTTON_BODY = "Connect your Google account so Wi can read your email and calendar."


async def _load_active_connection(user_id: uuid.UUID) -> GoogleConnection | None:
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
    REAUTH_REQUIRED), same reasoning as wi_connectors/sync/connections.py's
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
) -> tuple[Any | None, GoogleConnection | None]:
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
    """Mints a stateless, signed connect link (wi_common.utils.
    whatsapp_signing - no database write at all) and builds the real,
    clickable URL for it - the one place that knows the URL shape
    (wi_web_service's GET /connect/whatsapp, token in the #fragment). Used for the
    plain-text fallback below and by connector_tool.py's connect_account.
    """
    token = _mint_connect_token(user_id)
    base_url = get_settings().app.web_service_url.rstrip("/")
    # The token goes in the #fragment, never the path or query: browsers
    # don't send a fragment to any server, so it can't reach access logs,
    # proxies or a Referer header (CASA 2.1.1). The page reads it and POSTs it.
    return f"{base_url}/connect/whatsapp#{token}"


async def send_connect_prompt(user_id: uuid.UUID) -> str | None:
    """Sends the connect link as a WhatsApp button (an interactive cta_url
    message - richer than a plain pasted link) as its own message. Returns
    a short confirmation string on success, or None if the send failed -
    callers fall back to a plain-text link in that case, so the link is
    never lost.

    Not the old wi_connect_google_v1 template: a template's URL button can
    only append a path suffix to its approved base URL, which put the token
    in the path. This is always sent in reply to the user's own message, so
    it is inside the 24-hour window and needs no template.

    None on a turn from the Wi app (agent/channel.py): nothing goes to
    WhatsApp, and the caller's text fallback - the link in the reply - is
    what the app shows.
    """
    if agent_channel.is_web():
        return None
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
    if user is None or not user.phone_number:
        return None
    link = await build_connect_link(user_id)
    to_number = user.phone_number.lstrip("+")
    wamid = await asyncio.to_thread(
        _whatsapp_client.send_cta_url_button, to_number,
        CONNECT_BUTTON_BODY, "Connect Google", link,
    )
    if wamid:
        return "I just sent you a button to connect your Google account - tap it to continue."
    logger.warning("connect button send failed for user %s", user_id)
    return None


async def not_connected_message(user_id: uuid.UUID, connection: GoogleConnection | None) -> tuple[str, dict[str, Any]]:
    """Shared reply for every tool's `service is None` case - a real,
    clickable one-click connect/reconnect prompt (same mechanism as
    WhatsApp-first onboarding's connect step), not a dead sentence.
    Deliberately NOT gated at the pipeline level anymore (see
    whatsapp/turns.py's module docstring) - a not-yet-connected user still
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
