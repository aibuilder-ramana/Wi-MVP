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
from typing import Any

from sqlalchemy import select

from wi_common.db.models import GoogleConnection, GoogleConnectionStatus, User
from wi_common.db.session import db_manager
from wi_common.google import GoogleOAuthManager
from wi_common.google.grants import mark_invalid_grant
from wi_common.google.oauth import InvalidGoogleGrant
from wi_common.google.permissions import CALENDAR_READ, CALENDAR_WRITE, GMAIL_READ, GMAIL_SEND
from wi_common.security.whatsapp_signing import mint_token
from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig
from wi_super_root.agent.memory.chat.threads import on_web
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.connections.google")

_whatsapp_client = MetaWhatsAppClient(MetaWhatsAppConfig())

_CONNECT_LINK_PURPOSE = "connect"
READ_SCOPES = {"gmail": GMAIL_READ, "calendar": CALENDAR_READ}
MISSING_PERMISSION = "To read email, enable Gmail read access."
MISSING_CALENDAR = "To view events, enable Google Calendar access."
NEED_SEND = "To send email, enable Gmail sending access."
NEED_WRITE = "To change events, enable permission to manage your Google Calendar."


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
    READ_EMAIL = MISSING_PERMISSION
    VIEW_EVENTS = MISSING_CALENDAR
    SEND = NEED_SEND
    WRITE = NEED_WRITE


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
    if sending:
        granted = set(connection.granted_scopes or [])
        if service_name == "gmail" and not (GMAIL_SEND & granted):
            return None, GoogleUnavailable.SEND
        if service_name == "calendar" and not (CALENDAR_WRITE & granted):
            return None, GoogleUnavailable.WRITE
    elif not can_read(connection, service_name):
        return None, GoogleUnavailable.READ_EMAIL if service_name == "gmail" else GoogleUnavailable.VIEW_EVENTS
    manager = GoogleOAuthManager()
    try:
        token_data = await manager.refresh_access_token(
            connection.id, connection.encrypted_refresh_token, connection.granted_scopes,
            raise_on_invalid_grant=True,
        )
    except InvalidGoogleGrant:
        if not await mark_invalid_grant(connection.id, connection.encrypted_refresh_token):
            return None, GoogleUnavailable.RETRY_LATER
        connection.status = GoogleConnectionStatus.REAUTH_REQUIRED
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


def prompt_text(connection: GoogleConnection | None) -> str:
    if connection is None:
        return CONNECT_TEXT
    if getattr(connection, "status", None) == GoogleConnectionStatus.REAUTH_REQUIRED:
        return REFRESH_TEXT
    if not can_read(connection, "gmail"):
        return MISSING_PERMISSION
    if not can_read(connection, "calendar"):
        return MISSING_CALENDAR
    return REFRESH_TEXT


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
    if connection is GoogleUnavailable.RETRY_LATER:
        text = "I'm having trouble reaching Google right now. Please try again in a moment."
        return text, {"kind": UNAVAILABLE_ARTIFACT_KIND, "text": text}
    if isinstance(connection, GoogleUnavailable):
        message = connection.value
    else:
        message = prompt_text(connection)
    if on_web():
        text, artifact = web_connect_prompt(reconnect=connection is not None)
        artifact["text"] = message
        return message, artifact
    sent = await send_connect_prompt(user_id, message)
    if sent is not None:
        return sent, {"kind": CONNECT_ARTIFACT_KIND, "text": ""}
    link = await build_connect_link(user_id)
    if connection is None:
        text = f"You haven't connected your Google account yet - connect here: {link}"
    elif message != REFRESH_TEXT:
        text = f"{message} Enable access here: {link}"
    else:
        text = f"Your Google connection needs to be refreshed - reconnect here: {link}"
    return text, {"kind": CONNECT_ARTIFACT_KIND, "text": text}
