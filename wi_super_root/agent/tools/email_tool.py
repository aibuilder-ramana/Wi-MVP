"""Email tool - live read, plus write actions (send) gated behind an
explicit draft/confirm handshake. Fully independent from calendar_tool.py
- each tool owns its own read/draft/confirm/cancel lifecycle, sharing only
_google_connection.py's OAuth/service-building helper.

Write actions never call the real Gmail API directly from draft_send_email
- see the module docstring on confirm_send_email for why (Postgres-backed
confirmation, not an in-memory handoff or a LangGraph interrupt).
"""
import base64
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from wi_data_access.models import PendingActionStatus, PendingAgentAction
from wi_data_access.utils.database import db_manager

from ..config import get_settings
from ._google_connection import GMAIL_MODIFY_SCOPE, authed_service
from ._pending_actions import find_pending_action

_KIND = "send_email"
_OTHER_KINDS = ["create_event"]


@tool
async def get_recent_emails(config: RunnableConfig, max_results: int = 10) -> str:
    """Lists whatever is literally sitting in the inbox right now, by
    subject/sender/date only, with no filter of any kind. Use ONLY for
    "what's in my inbox" / "list my latest emails" style requests with
    NOTHING to search for - no sender, no topic, no date range. The
    moment the request names ANY of those (a person, a subject, "last
    week", "about the invoice"), use search_emails instead, which can
    actually filter - this tool can't. Only use this tool when there's
    truly nothing to search for, just "show me what's there."
    """
    user_id = config["configurable"]["user_id"]
    service, connection = await authed_service(user_id, "gmail", "v1")
    if service is None:
        return "No active Google account connected." if connection is None else "Could not refresh Google access - reconnect the account."
    results = service.users().messages().list(userId="me", maxResults=max_results).execute()
    message_ids = [m["id"] for m in results.get("messages", [])]
    lines = []
    for message_id in message_ids:
        msg = service.users().messages().get(
            userId="me", id=message_id, format="metadata",
            metadataHeaders=["From", "Subject", "Date"],
        ).execute()
        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
        lines.append(f"- From: {headers.get('From', '?')}, Subject: {headers.get('Subject', '(no subject)')}, Date: {headers.get('Date', '?')}")
    return "\n".join(lines) if lines else "No recent emails found."


@tool
async def search_emails(query: str, config: RunnableConfig, max_results: int = 10) -> str:
    """Finds specific emails matching a sender, topic, or date, live from
    Gmail directly - no knowledge graph or pre-ingested data involved, so
    results are always current even for an account that's never been
    synced. Use for anything with a filter criterion: "is there an email
    from ramana", "emails about the invoice", "anything from amazon last
    week" - as opposed to get_recent_emails (no filter at all, just "show
    me what's there") or ask_personal_knowledge_base (answers from
    already-ingested history, not a live Gmail call).

    `query` must be built using Gmail's own search operators, the same
    ones its search bar accepts - translate the user's request into
    these yourself:
      from:NAME_OR_EMAIL, to:NAME_OR_EMAIL, subject:WORD,
      after:YYYY/MM/DD, before:YYYY/MM/DD, has:attachment, is:unread,
      "exact phrase" in quotes. Combine with spaces for AND (e.g.
      'from:ramana after:2026/10/01'). A bare keyword with no operator
      searches subject+body+sender, same as typing it into Gmail's own
      search box.
    """
    user_id = config["configurable"]["user_id"]
    service, connection = await authed_service(user_id, "gmail", "v1")
    if service is None:
        return "No active Google account connected." if connection is None else "Could not refresh Google access - reconnect the account."
    results = service.users().messages().list(userId="me", q=query, maxResults=max_results).execute()
    message_ids = [m["id"] for m in results.get("messages", [])]
    lines = []
    for message_id in message_ids:
        msg = service.users().messages().get(
            userId="me", id=message_id, format="metadata",
            metadataHeaders=["From", "Subject", "Date"],
        ).execute()
        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
        snippet = msg.get("snippet", "")
        lines.append(
            f"- From: {headers.get('From', '?')}, Subject: {headers.get('Subject', '(no subject)')}, "
            f"Date: {headers.get('Date', '?')}" + (f"\n  {snippet}" if snippet else "")
        )
    return "\n".join(lines) if lines else "No emails found matching that search."


@tool
async def draft_send_email(to: str, subject: str, body: str, config: RunnableConfig) -> str:
    """Draft an email to send. This does NOT send it - it only prepares a
    draft and asks the user to confirm. Only call confirm_send_email after
    the user has explicitly confirmed (e.g. replied "yes" or "send it") in
    their very next message.
    """
    user_id = config["configurable"]["user_id"]
    ttl = get_settings().agent.pending_action_ttl_minutes
    async with db_manager.session() as session:
        action = PendingAgentAction(
            user_id=user_id,
            kind=_KIND,
            payload={"to": to, "subject": subject, "body": body},
            status=PendingActionStatus.PENDING,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=ttl),
        )
        session.add(action)
        await session.commit()
    return (
        f"Draft ready - To: {to}, Subject: {subject}, Body: {body}\n"
        f"Reply 'yes' to send it, or tell me what to change."
    )


@tool
async def confirm_send_email(config: RunnableConfig) -> str:
    """Call this when the user's message is an affirmative reply (yes,
    confirm, send it, go ahead) to an email you just drafted with
    draft_send_email. Actually sends the real email.
    """
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action, ambiguous = await find_pending_action(session, user_id, _KIND, _OTHER_KINDS)
        if ambiguous:
            return "You have more than one pending draft right now - say which one (the email or the calendar event) to confirm."
        if action is None:
            return "There's no pending draft email to confirm."
        if action.kind != _KIND:
            # Cross-domain fallback (see _pending_actions.py) - the only
            # other pending thing right now is a calendar event, not an
            # email, so that's almost certainly what "yes"/"confirm" was
            # actually about even though this tool's own kind is email.
            return "There's no pending draft email to confirm - did you mean to confirm the pending calendar event instead?"
        if action.expires_at < datetime.now(timezone.utc):
            action.status = PendingActionStatus.EXPIRED
            await session.commit()
            return "That draft has expired - ask me to draft it again."

        service, connection = await authed_service(user_id, "gmail", "v1")
        if service is None or GMAIL_MODIFY_SCOPE not in (connection.granted_scopes if connection else []):
            return "Can't send right now - the Google account isn't connected with permission to send email."

        mime = MIMEText(action.payload["body"])
        mime["To"] = action.payload["to"]
        mime["Subject"] = action.payload["subject"]
        raw = base64.urlsafe_b64encode(mime.as_bytes()).decode("utf-8")
        sent = service.users().messages().send(userId="me", body={"raw": raw}).execute()

        action.status = PendingActionStatus.EXECUTED
        action.executed_result = {"message_id": sent.get("id")}
        await session.commit()
    return f"Sent the email to {action.payload['to']}."


@tool
async def cancel_send_email(config: RunnableConfig) -> str:
    """Call this when the user declines or cancels a drafted email (no,
    cancel, don't send it)."""
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action, ambiguous = await find_pending_action(session, user_id, _KIND, _OTHER_KINDS)
        if ambiguous:
            return "You have more than one pending draft right now - say which one (the email or the calendar event) to cancel."
        if action is None:
            return "There's no pending draft email to cancel."
        if action.kind != _KIND:
            return "There's no pending draft email to cancel - did you mean to cancel the pending calendar event instead?"
        action.status = PendingActionStatus.CANCELLED
        await session.commit()
    return "Cancelled - the email was not sent."
