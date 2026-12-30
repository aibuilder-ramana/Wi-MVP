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


async def current_connection(user_id: uuid.UUID) -> GoogleConnection | None:
    """A disconnected historical grant is never a fallback."""
    async with db_manager.session() as session:
        return (await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.user_id == user_id,
                GoogleConnection.status != GoogleConnectionStatus.DISCONNECTED,
            )
        )).scalar_one_or_none()


def binding(connection: GoogleConnection) -> dict[str, str]:
    return {"google_connection_id": str(connection.id)}


async def draft_connection(
    user_id: uuid.UUID, service_name: str, wanted: str,
) -> GoogleConnection | tuple[str, dict[str, Any] | None]:
    """Check write access before a draft or countdown promises an action."""
    connection = await current_connection(user_id)
    if connection is None or connection.status != GoogleConnectionStatus.ACTIVE:
        return await not_connected_message(user_id, connection)
    if wanted.strip() and connection.google_email.casefold() != wanted.strip().casefold():
        return "Wi supports one Google account. Disconnect it in Connectors before switching accounts.", None
    missing = missing_write_permission(connection, service_name)
    if missing:
        return await not_connected_message(user_id, missing)
    return connection


class GoogleUnavailable(Enum):
    RETRY_LATER = "retry_later"
    CHANGED = "This draft belongs to a previous or unverified Google connection. Nothing was done. Please create a new draft."
    READ_EMAIL = MISSING_PERMISSION
    VIEW_EVENTS = MISSING_CALENDAR
    SEND = NEED_SEND
    WRITE = NEED_WRITE


def missing_write_permission(connection: GoogleConnection, service_name: str) -> GoogleUnavailable | None:
    granted = set(connection.granted_scopes or [])
    if service_name == "gmail" and not (GMAIL_SEND & granted):
        return GoogleUnavailable.SEND
    if service_name == "calendar" and not (CALENDAR_WRITE & granted):
        return GoogleUnavailable.WRITE
    return None


async def authed_service(
    user_id: uuid.UUID, service_name: str, version: str, *, draft: dict[str, Any] | None = None,
) -> tuple[Any | None, GoogleConnection | GoogleUnavailable | None]:
    """A draft may only execute on the original grant, even after an account switch."""
    connection = await current_connection(user_id)
    if connection is None:
        return None, None
    if draft is not None and draft.get("google_connection_id") != str(connection.id):
        return None, GoogleUnavailable.CHANGED
    if connection.status != GoogleConnectionStatus.ACTIVE:
        return None, connection
    if draft is not None:
        missing = missing_write_permission(connection, service_name)
        if missing:
            return None, missing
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


async def authed_services(
    user_id: uuid.UUID, service_name: str, version: str,
) -> tuple[list[tuple[Any, GoogleConnection]], GoogleConnection | GoogleUnavailable | None]:
    """Compatibility for list-based readers. Resolve exactly one account."""
    service, result = await authed_service(user_id, service_name, version)
    if service is None or not isinstance(result, GoogleConnection):
        return [], result
    return [(service, result)], None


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
        text, _button_title(text), link,
    )
    if wamid:
        return "I just sent you a button to connect your Google account - tap it to continue."
    logger.warning("connect button send failed for user %s", user_id)
    return None


# The website's own Google connect flow (wi_web_service main.py /connect/google):
# the signed-in browser needs no token link.
WEB_CONNECT_PATH = "/connect/google"


REFRESH_TEXT = "Your Google connection needs to be refreshed - reconnect it to continue."


def _button_title(message: str) -> str:
    if message == CONNECT_TEXT:
        return "Connect Google"
    return "Reconnect Google" if message == REFRESH_TEXT else "Enable access"


def prompt_text(connection: GoogleConnection | None) -> str:
    if connection is None:
        return CONNECT_TEXT
    if getattr(connection, "status", None) in (GoogleConnectionStatus.REAUTH_REQUIRED, GoogleConnectionStatus.ERROR):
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
    title = _button_title(text)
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
    if connection is GoogleUnavailable.CHANGED:
        return connection.value, {"kind": UNAVAILABLE_ARTIFACT_KIND, "text": connection.value}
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
        artifact["buttons"][0]["title"] = _button_title(message)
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
