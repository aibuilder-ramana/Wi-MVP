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
from enum import Enum
from typing import Any, Optional, Tuple

from sqlalchemy import select

from wi_common.db.models import GoogleConnection, GoogleConnectionStatus, User
from wi_common.db.session import db_manager
from wi_common.google import GoogleOAuthManager
from wi_common.google.oauth import InvalidGoogleGrant
from wi_common.security.whatsapp_signing import mint_token
from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig
from wi_super_root.agent.memory.chat.threads import on_web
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

# Reading needs one of these on the grant (older grants may hold the wider
# scope). Each permission has its own box on Google's consent screen, so a
# connection can lack one: it is then treated as needing a reconnect, with
# a message that says which box to tick, never a bare "connect Google".
READ_SCOPES = {
    "gmail": {"https://www.googleapis.com/auth/gmail.readonly", GMAIL_MODIFY_SCOPE},
    "calendar": {"https://www.googleapis.com/auth/calendar.events",
                 "https://www.googleapis.com/auth/calendar",
                 "https://www.googleapis.com/auth/calendar.readonly"},
}
MISSING_PERMISSION = ("Wi can't read your email and calendar yet - Google didn't give it permission. "
                      "Reconnect Google and keep the Gmail and Calendar boxes ticked.")


def can_read(connection: GoogleConnection, service_name: str) -> bool:
    needed = READ_SCOPES.get(service_name)
    return needed is None or bool(needed & set(connection.granted_scopes or []))

CONNECT_TEXT = "Connect your Google account so Wi can read your email and calendar."

# Marks a ToolMessage whose text should be used verbatim-or-not-at-all
# (see graph.py's _VERBATIM_ARTIFACT_KINDS) - empty text means "already
# sent directly via the real wi_connect_google_v1 template, say nothing
# else." Without this, the model would narrate its own extra sentence on
# top of that template every time (confirmed live 2026-11-05, reported
# as an unwanted second message alongside the real connect button).
CONNECT_ARTIFACT_KIND = "connect_prompt"
# Only genuine connect prompts are replayed after a later Google connection.
UNAVAILABLE_ARTIFACT_KIND = "google_unavailable"


async def active_connections(user_id: uuid.UUID) -> list[GoogleConnection]:
    """Every Google account the user has connected and that still works,
    the primary first: the one connected earliest (W-012). Before, one
    arbitrary connection was used for everything."""
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.user_id == user_id,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            ).order_by(GoogleConnection.connected_at, GoogleConnection.id)
        )
        return list(result.scalars().all())


async def _load_active_connection(user_id: uuid.UUID) -> GoogleConnection | None:
    """The primary account (the earliest connected), or None."""
    connections = await active_connections(user_id)
    return connections[0] if connections else None


def same_account(connection: GoogleConnection, account: str) -> bool:
    return connection.google_email.strip().casefold() == account.strip().casefold()


async def _record_refresh_failure(connection_id: uuid.UUID) -> None:
    """Only record a confirmed invalid_grant on an active connection."""
    async with db_manager.session() as session:
        connection = await session.get(GoogleConnection, connection_id, with_for_update=True)
        if connection is None or connection.status != GoogleConnectionStatus.ACTIVE:
            return
        connection.status = GoogleConnectionStatus.REAUTH_REQUIRED
        await session.commit()
    logger.warning("connection %s flipped to REAUTH_REQUIRED after a live refresh failure", connection_id)


async def newest_connection(user_id: uuid.UUID) -> GoogleConnection | None:
    """The user's most recently connected Google account, whatever its status."""
    async with db_manager.session() as session:
        return (await session.execute(
            select(GoogleConnection).where(GoogleConnection.user_id == user_id)
            .order_by(GoogleConnection.connected_at.desc()).limit(1)
        )).scalar_one_or_none()


async def connect_first(user_id: uuid.UUID) -> tuple[str, dict[str, Any]] | None:
    """The Connect Google prompt when the user has no active Google account,
    else None. A draft that can only be carried out with Google (an email,
    a calendar event) asks for the connection BEFORE it is drafted: live
    2026-12-16 a draft with no Google got "Sending to ... in 20 seconds", and
    the send then failed on every sweep."""
    if await active_connections(user_id):
        return None
    return await not_connected_message(user_id, await newest_connection(user_id))


async def account_to_use(user_id: uuid.UUID, wanted: str) -> tuple[str, str | None]:
    """(the account to act on, or "" for the primary when there's only one;
    why not, when `wanted` isn't one of their connected accounts)."""
    connections = await active_connections(user_id)
    if wanted.strip():
        match = next((c for c in connections if same_account(c, wanted)), None)
        if match is None:
            have = ", ".join(c.google_email for c in connections) or "none"
            return "", f"{wanted} isn't connected to Wi (connected: {have}) - ask which account to use, or to connect it."
        return match.google_email, None
    return (connections[0].google_email if len(connections) > 1 else ""), None


class GoogleUnavailable(Enum):
    RETRY_LATER = "retry_later"


async def authed_service(
    user_id: uuid.UUID, service_name: str, version: str, account: str = "", *, sending: bool = False,
) -> tuple[Any | None, GoogleConnection | GoogleUnavailable | None]:
    """Return the service and connection. On failure pass the second value
    to not_connected_message so a temporary error never asks for consent.
    """
    connections = await active_connections(user_id)
    if account.strip():
        # A draft made on one account is carried out on that account; if it
        # has been disconnected since, nothing is used instead.
        connections = [c for c in connections if same_account(c, account)]
    if not connections:
        return None, None
    return await _service_for(connections[0], service_name, version, sending=sending)


async def authed_services(
    user_id: uuid.UUID, service_name: str, version: str,
) -> tuple[list[tuple[Any, GoogleConnection]], GoogleConnection | GoogleUnavailable | None]:
    """A service for every connected account, the primary first - for
    reading across all of them (W-012). If none work, prefer a temporary
    failure over asking to reconnect another account."""
    working: list[tuple[Any, GoogleConnection]] = []
    broken: GoogleConnection | GoogleUnavailable | None = None
    for connection in await active_connections(user_id):
        service, result = await _service_for(connection, service_name, version)
        if service is None:
            if broken is None or result is GoogleUnavailable.RETRY_LATER:
                broken = result
        else:
            working.append((service, connection))
    return working, (None if working else broken)


async def _service_for(
    connection: GoogleConnection, service_name: str, version: str, *, sending: bool = False,
) -> tuple[Any | None, GoogleConnection | GoogleUnavailable]:
    # The send tool checks gmail.send before executing. It does not need inbox access.
    if not (service_name == "gmail" and sending) and not can_read(connection, service_name):
        return None, connection
    manager = GoogleOAuthManager()
    try:
        token_data = await manager.refresh_access_token(
            connection.id, connection.encrypted_refresh_token, connection.granted_scopes,
            raise_on_invalid_grant=True,
        )
    except InvalidGoogleGrant:
        await _record_refresh_failure(connection.id)
        return None, connection
    if token_data is None:
        return None, GoogleUnavailable.RETRY_LATER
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


async def send_connect_prompt(user_id: uuid.UUID, text: str = CONNECT_TEXT) -> str | None:
    """Sends the connect link as a WhatsApp button (an interactive cta_url
    message - richer than a plain pasted link) as its own message. Returns
    a short confirmation string on success, or None if the send failed -
    callers fall back to a plain-text link in that case, so the link is
    never lost.

    Not the old wi_connect_google_v1 template: a template's URL button can
    only append a path suffix to its approved base URL, which put the token
    in the path. This is always sent in reply to the user's own message, so
    it is inside the 24-hour window and needs no template.

    On the website nothing goes to WhatsApp (None): callers' plain-text
    link is the reply, in the web chat where the user asked.
    """
    if on_web():
        return None
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
    if user is None or not user.phone_number:
        return None
    link = await build_connect_link(user_id)
    to_number = user.phone_number.lstrip("+")
    wamid = await asyncio.to_thread(
        _whatsapp_client.send_cta_url_button, to_number,
        text, "Connect Google" if text == CONNECT_TEXT else "Reconnect Google", link,
    )
    if wamid:
        return "I just sent you a button to connect your Google account - tap it to continue."
    logger.warning("connect button send failed for user %s", user_id)
    return None


# The website's own Google connect flow (wi_web_service main.py /connect/google):
# the signed-in browser needs no token link.
WEB_CONNECT_PATH = "/connect/google"


REFRESH_TEXT = "Your Google connection needs to be refreshed - reconnect it to continue."


def lacks_permission(connection: GoogleConnection | None) -> bool:
    """Connected, but a box was left unticked on Google's consent screen."""
    return connection is not None and not all(can_read(connection, name) for name in READ_SCOPES)


def prompt_text(connection: GoogleConnection | None) -> str:
    if connection is None:
        return CONNECT_TEXT
    return MISSING_PERMISSION if lacks_permission(connection) else REFRESH_TEXT


def web_connect_prompt(reconnect: bool = False, connection: GoogleConnection | None = None) -> tuple[str, dict[str, Any]]:
    """On the website: a Connect Google button in the chat, never the
    WhatsApp token link (owner, 2026-12-15)."""
    text = prompt_text(connection) if connection is not None else (REFRESH_TEXT if reconnect else CONNECT_TEXT)
    title = "Reconnect Google" if reconnect else "Connect Google"
    return text, {"kind": CONNECT_ARTIFACT_KIND, "text": text,
                  "buttons": [{"id": "connect:google", "title": title, "url": WEB_CONNECT_PATH}]}


async def not_connected_message(
    user_id: uuid.UUID, connection: GoogleConnection | GoogleUnavailable | None,
) -> tuple[str, dict[str, Any]]:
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
    if isinstance(connection, GoogleUnavailable):
        text = "I'm having trouble reaching Google right now. Please try again in a moment."
        return text, {"kind": UNAVAILABLE_ARTIFACT_KIND, "text": text}
    if on_web():
        return web_connect_prompt(reconnect=connection is not None, connection=connection)
    sent = await send_connect_prompt(user_id, prompt_text(connection))
    if sent is not None:
        return sent, {"kind": CONNECT_ARTIFACT_KIND, "text": ""}
    link = await build_connect_link(user_id)
    if connection is None:
        text = f"You haven't connected your Google account yet - connect here: {link}"
    elif lacks_permission(connection):
        text = f"{MISSING_PERMISSION} Reconnect here: {link}"
    else:
        text = f"Your Google connection needs to be refreshed - reconnect here: {link}"
    return text, {"kind": CONNECT_ARTIFACT_KIND, "text": text}
