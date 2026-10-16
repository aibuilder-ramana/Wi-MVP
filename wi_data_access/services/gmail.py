"""Live, on-demand Gmail reads for Wi-Bots (search + full-thread) - called
by wi_web_service's /internal/gmail/* routes, never directly by a bot (see
wi_data_access.utils.internal_auth's module docstring for the credential
boundary this exists behind).

Deliberately separate from wi_ingestion.connectors.gmail: that module syncs
into the knowledge graph on a schedule: this module answers "what's in
Gmail right now" for an inference-time request, where staleness from the
last sync cycle isn't acceptable (e.g. "summarize my emails from today").
Its message-parsing logic (header/MIME extraction) is intentionally a
fresh, self-contained implementation here rather than importing from
wi_ingestion - wi_data_access must never depend on a package that already
depends on it (see wi_ingestion/connectors/gmail.py's own
`from wi_data_access... import`), and this task's "don't break anything"
requirement made refactoring that actively-relied-on sync path to share
code too much risk for this change. Worth consolidating later if the two
drift apart; tracked as a known duplication, not an oversight.
"""
import base64
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from googleapiclient.errors import HttpError
from sqlalchemy import select

from ..auth.google_oauth import GoogleOAuthManager
from ..models import GoogleConnection, GoogleConnectionStatus
from ..utils.database import db_manager


class GmailAccessError(Exception):
    """No active Google connection for this user, or the Gmail API call
    itself failed (permission revoked, rate limited, message not found).
    One type, with a message - callers (the /internal/* routes) turn this
    into the appropriate HTTP status, not branch on which kind.
    """


@dataclass(frozen=True)
class GmailMessageSummary:
    id: str
    thread_id: str
    subject: str
    sender_email: str
    snippet: str
    date: str


@dataclass(frozen=True)
class GmailMessageFull(GmailMessageSummary):
    recipients: str = ""
    body_text: str = ""


@dataclass(frozen=True)
class GmailThread:
    thread_id: str
    messages: list[GmailMessageFull] = field(default_factory=list)


async def _active_connection(user_id: uuid.UUID, connection_id: uuid.UUID) -> GoogleConnection:
    """`connection_id` is required, not inferred - a user can have several
    Google connections (see GoogleConnection), so "the first active one"
    silently picks a possibly-different account than the one the caller
    actually authorized a token for. The WHERE clause binds both
    conditions together: this also doubles as the ownership check (a
    connection_id from a different user's token claim simply won't match
    user_id here and comes back as "no connection found," never someone
    else's data) - see callers, which get connection_id from the verified
    token's account_id claim.
    """
    async with db_manager.session() as session:
        result = await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.id == connection_id,
                GoogleConnection.user_id == user_id,
                GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
        )
        connection = result.scalars().first()
    if connection is None:
        raise GmailAccessError(f"No active Google connection {connection_id} for user {user_id}")
    return connection


async def _gmail_service(user_id: uuid.UUID, connection_id: uuid.UUID):
    """Refreshes a live access token and builds an authenticated Gmail API
    client for this specific connection - same two-step resolution
    (GoogleConnection only ever persists the encrypted refresh token) as
    wi_ingestion.sync.connections.initialize_connectors uses.
    """
    oauth_manager = GoogleOAuthManager()
    connection = await _active_connection(user_id, connection_id)
    token_data = await oauth_manager.refresh_access_token(
        connection.id, connection.encrypted_refresh_token, connection.granted_scopes
    )
    if not token_data:
        raise GmailAccessError(f"Could not refresh Google token for user {user_id}")
    return oauth_manager.build_service(connection, token_data["access_token"], "gmail", "v1")


def _header(headers: list[dict], name: str) -> str:
    for h in headers:
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


def _extract_body_text(payload: dict) -> str:
    if payload.get("mimeType") == "text/plain":
        data = payload.get("body", {}).get("data", "")
        return base64.urlsafe_b64decode(data).decode("utf-8", errors="ignore") if data else ""
    for part in payload.get("parts", []):
        text = _extract_body_text(part)
        if text:
            return text
    return ""


def _parse_summary(msg: dict) -> GmailMessageSummary:
    headers = msg.get("payload", {}).get("headers", [])
    return GmailMessageSummary(
        id=msg["id"],
        thread_id=msg.get("threadId", ""),
        subject=_header(headers, "Subject"),
        sender_email=_header(headers, "From"),
        snippet=msg.get("snippet", ""),
        date=_header(headers, "Date"),
    )


def _parse_full(msg: dict) -> GmailMessageFull:
    summary = _parse_summary(msg)
    headers = msg.get("payload", {}).get("headers", [])
    return GmailMessageFull(
        **summary.__dict__,
        recipients=_header(headers, "To"),
        body_text=_extract_body_text(msg.get("payload", {})),
    )


async def search_messages(
    user_id: uuid.UUID, connection_id: uuid.UUID, query: str, max_results: int = 20
) -> list[GmailMessageSummary]:
    """`query` is Gmail's own search syntax (e.g. "after:2026/10/15",
    "from:someone@example.com is:unread") - passed straight through, not
    reinterpreted, since that's the vocabulary an LLM-built query will
    already be using. Returns summaries (no body text) - callers needing
    full content call get_thread for a specific result.

    `connection_id` - which of the user's (possibly several) Google
    connections to read, and must belong to `user_id` - see
    _active_connection's docstring.
    """
    service = await _gmail_service(user_id, connection_id)
    try:
        listing = service.users().messages().list(
            userId="me", q=query, maxResults=max_results
        ).execute()
    except HttpError as error:
        raise GmailAccessError(f"Gmail search failed: {error}") from error

    message_ids = [m["id"] for m in listing.get("messages", [])]
    summaries = []
    for message_id in message_ids:
        try:
            msg = service.users().messages().get(
                userId="me", id=message_id, format="metadata",
                metadataHeaders=["Subject", "From", "Date"],
            ).execute()
        except HttpError as error:
            if error.resp is not None and error.resp.status == 404:
                continue
            raise GmailAccessError(f"Gmail message fetch failed: {error}") from error
        summaries.append(_parse_summary(msg))
    return summaries


async def get_thread(user_id: uuid.UUID, connection_id: uuid.UUID, thread_id: str) -> GmailThread:
    """Full thread, every message's full body - the "get_thread" MCP tool
    needs complete context to draft a reply or summarize accurately, not
    just metadata. See search_messages for connection_id.
    """
    service = await _gmail_service(user_id, connection_id)
    try:
        thread = service.users().threads().get(
            userId="me", id=thread_id, format="full"
        ).execute()
    except HttpError as error:
        if error.resp is not None and error.resp.status == 404:
            raise GmailAccessError(f"Thread {thread_id} not found") from error
        raise GmailAccessError(f"Gmail thread fetch failed: {error}") from error

    messages = [_parse_full(msg) for msg in thread.get("messages", [])]
    return GmailThread(thread_id=thread_id, messages=messages)
