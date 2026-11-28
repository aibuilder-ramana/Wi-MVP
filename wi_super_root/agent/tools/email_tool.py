"""Email tool - live read, plus write actions (send) gated behind an
explicit draft/confirm handshake. Fully independent from calendar_tool.py
- each tool owns its own read/draft/confirm/cancel lifecycle, sharing only
user/connections/google.py's OAuth/service-building helper.

Write actions never call the real Gmail API directly from draft_send_email
- see the module docstring on confirm_send_email for why (Postgres-backed
confirmation, not an in-memory handoff or a LangGraph interrupt).
"""
import base64
from email.mime.text import MIMEText
from email.utils import getaddresses
from typing import Any, Dict, List, Optional, Tuple

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from wi_common.db.models import PendingActionStatus
from wi_common.db.session import db_manager
from wi_super_root.config import get_settings
from wi_super_root.drafts.pending import create_pending_action, other_write_kinds, resolve_pending
from wi_super_root.user.connections.google import (
    GMAIL_MODIFY_SCOPE,
    GMAIL_SEND_SCOPE,
    authed_service,
    not_connected_message,
)

_KIND = "send_email"
_OTHER_KINDS = other_write_kinds(_KIND)


@tool(response_format="content_and_artifact")
async def get_recent_emails(config: RunnableConfig, max_results: int = 10) -> tuple[str, dict[str, Any] | None]:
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
        return await not_connected_message(user_id, connection)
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
    return ("\n".join(lines) if lines else "No recent emails found."), None


@tool(response_format="content_and_artifact")
async def search_emails(query: str, config: RunnableConfig, max_results: int = 10) -> tuple[str, dict[str, Any] | None]:
    """Finds specific emails matching a sender, topic, or date, live from
    Gmail directly - no knowledge graph or pre-ingested data involved, so
    results are always current even for an account that's never been
    synced. Use for anything with a filter criterion: "is there an email
    from ramana", "emails about the invoice", "anything from amazon last
    week" - as opposed to get_recent_emails, which has no filter at all,
    just "show me what's there".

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
        return await not_connected_message(user_id, connection)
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
    return ("\n".join(lines) if lines else "No emails found matching that search."), None


@tool
async def draft_send_email(to: str, subject: str, body: str, config: RunnableConfig) -> str:
    """Draft an email to send. This does NOT send it - it only prepares a
    draft and asks the user to confirm. Only call confirm_send_email after
    the user has explicitly confirmed (e.g. replied "yes" or "send it") in
    their very next message.
    """
    user_id = config["configurable"]["user_id"]
    ttl = get_settings().agent.pending_action_ttl_minutes
    await create_pending_action(user_id, _KIND, {"to": to, "subject": subject, "body": body}, ttl)
    return (
        f"Draft ready - To: {to}, Subject: {subject}, Body: {body}\n"
        f"Reply 'yes' to send it, or tell me what to change."
    )


_REPLY_HEADERS = ["From", "Reply-To", "To", "Cc", "Subject", "Date", "Message-ID", "References"]


def _addresses(*values: str) -> list[str]:
    return [addr.strip().lower() for _, addr in getaddresses([v for v in values if v]) if addr.strip()]


def build_reply(headers: dict[str, str], thread_id: str, own_email: str, body: str, reply_all: bool) -> dict[str, str]:
    """The send_email payload for a reply to the message whose headers are
    given: goes back to Reply-To (else From), keeps the thread (threadId +
    In-Reply-To/References, so it shows as a reply on both sides) and, for
    reply-all, copies everyone else on To/Cc except the user."""
    own = (own_email or "").lower()
    to = _addresses(headers.get("Reply-To") or headers.get("From", ""))
    cc = []
    if reply_all:
        cc = [a for a in _addresses(headers.get("To", ""), headers.get("Cc", "")) if a != own and a not in to]
    subject = headers.get("Subject", "")
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}".strip()
    message_id = headers.get("Message-ID", "")
    references = " ".join(x for x in (headers.get("References", ""), message_id) if x).strip()
    return {
        "to": ", ".join(to), "cc": ", ".join(dict.fromkeys(cc)), "subject": subject, "body": body,
        "thread_id": thread_id, "in_reply_to": message_id, "references": references,
        "replying_to": f"{headers.get('From', '?')} - \"{headers.get('Subject', '(no subject)')}\" ({headers.get('Date', '?')})",
    }


def build_message(payload: dict[str, Any]) -> dict[str, str]:
    """The Gmail messages.send body for a send_email payload - a new email,
    or a reply when the payload carries a thread."""
    mime = MIMEText(payload["body"])
    mime["To"] = payload["to"]
    if payload.get("cc"):
        mime["Cc"] = payload["cc"]
    mime["Subject"] = payload["subject"]
    if payload.get("in_reply_to"):
        mime["In-Reply-To"] = payload["in_reply_to"]
        mime["References"] = payload.get("references") or payload["in_reply_to"]
    message = {"raw": base64.urlsafe_b64encode(mime.as_bytes()).decode("utf-8")}
    if payload.get("thread_id"):
        message["threadId"] = payload["thread_id"]
    return message


@tool(response_format="content_and_artifact")
async def draft_reply_email(
    email_query: str, body: str, config: RunnableConfig, reply_all: bool = False,
) -> tuple[str, dict[str, Any] | None]:
    """Draft a REPLY to an email the user received, inside that email's
    thread. This does NOT send it - it shows the user exactly what would
    be sent and asks them to confirm. Use this, not draft_send_email,
    whenever the user wants to answer an existing email ("reply to
    Ravi's invoice email saying approved", "tell her yes").

    email_query uses Gmail search operators, same as search_emails
    (e.g. 'from:ravi subject:invoice'); the newest matching email is the
    one replied to, and the draft names it so the user can check. body is
    the reply text only (no quoted history). reply_all=True also copies
    everyone else on the original. Only call confirm_send_email after the
    user has explicitly confirmed in their very next message.
    """
    user_id = config["configurable"]["user_id"]
    service, connection = await authed_service(user_id, "gmail", "v1")
    if service is None:
        return await not_connected_message(user_id, connection)
    found = service.users().messages().list(userId="me", q=email_query, maxResults=1).execute()
    messages = found.get("messages", [])
    if not messages:
        return f"Couldn't find an email matching \"{email_query}\" - try search_emails to look first.", None
    msg = service.users().messages().get(
        userId="me", id=messages[0]["id"], format="metadata", metadataHeaders=_REPLY_HEADERS,
    ).execute()
    headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
    own_email = connection.google_email if connection is not None else ""
    payload = build_reply(headers, msg.get("threadId", ""), own_email, body, reply_all)

    ttl = get_settings().agent.pending_action_ttl_minutes
    await create_pending_action(user_id, _KIND, payload, ttl)
    cc_line = f"\nCc: {payload['cc']}" if payload["cc"] else ""
    return (
        f"Reply draft to {payload['replying_to']}\n"
        f"To: {payload['to']}{cc_line}\nSubject: {payload['subject']}\n\n{body}\n\n"
        f"Reply 'yes' to send it, or tell me what to change."
    ), None


@tool(response_format="content_and_artifact")
async def confirm_send_email(config: RunnableConfig) -> tuple[str, dict[str, Any] | None]:
    """Call this when the user's message is an affirmative reply (yes,
    confirm, send it, go ahead) to an email you just drafted with
    draft_send_email or draft_reply_email. Actually sends the real email.
    """
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action = await resolve_pending(
            session, user_id, _KIND, _OTHER_KINDS, "email", "calendar event", "confirm", check_expiry=True,
        )
        if isinstance(action, str):
            return action, None

        service, connection = await authed_service(user_id, "gmail", "v1")
        if service is None:
            return await not_connected_message(user_id, connection)
        scopes = connection.granted_scopes if connection is not None else []
        if GMAIL_SEND_SCOPE not in scopes and GMAIL_MODIFY_SCOPE not in scopes:
            return "Can't send right now - connected, but without permission to send email. Reconnect to grant it.", None

        sent = service.users().messages().send(userId="me", body=build_message(action.payload)).execute()

        action.status = PendingActionStatus.EXECUTED
        action.executed_result = {"message_id": sent.get("id")}
        await session.commit()
    if action.payload.get("thread_id"):
        return f"Sent your reply to {action.payload['to']}.", None
    return f"Sent the email to {action.payload['to']}.", None


@tool
async def cancel_send_email(config: RunnableConfig) -> str:
    """Call this when the user declines or cancels a drafted email or
    reply (no, cancel, don't send it)."""
    user_id = config["configurable"]["user_id"]
    async with db_manager.session() as session:
        action = await resolve_pending(
            session, user_id, _KIND, _OTHER_KINDS, "email", "calendar event", "cancel", check_expiry=False,
        )
        if isinstance(action, str):
            return action
        action.status = PendingActionStatus.CANCELLED
        await session.commit()
    return "Cancelled - the email was not sent."
