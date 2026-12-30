"""Email tool - live read, plus write actions (send) gated behind an
explicit draft/confirm handshake. Fully independent from calendar_tool.py
- each tool owns its own read/draft/confirm/cancel lifecycle, sharing only
agent/connections/google.py's OAuth/service-building helper.

Write actions never call the real Gmail API directly from draft_send_email
- see agent/waiting/drafts.py (Postgres-backed confirmation, not an
in-memory handoff or a LangGraph interrupt).
"""
import base64
import uuid
from collections.abc import Sequence
from email.mime.text import MIMEText
from email.utils import getaddresses
from typing import Annotated, Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_common.google.permissions import GMAIL_SEND
from wi_super_root.agent import untrusted
from wi_super_root.agent.clarify import email as email_clarify
from wi_super_root.agent.clarify import missing_details
from wi_super_root.agent.connections.google import (
    authed_service,
    authed_services,
    binding,
    draft_connection,
    missing_write_permission,
    not_connected_message,
)
from wi_super_root.agent.tools.google.requests import execute, explain_errors, submit
from wi_super_root.agent.waiting import drafts
from wi_super_root.agent.waiting.store import create_pending_action
from wi_super_root.config import get_settings

_KIND = "send_email"


async def _metadata(service: Any, results: dict[str, Any]) -> list[dict[str, Any]]:
    """One batch per page. Gmail may return the responses out of order."""
    ids = [message["id"] for message in results.get("messages", [])]
    if not ids:
        return []
    messages: dict[str, dict[str, Any]] = {}

    def receive(key: str, response: dict[str, Any], error: Exception | None) -> None:
        if error is not None:
            raise error
        messages[key] = response

    batch = service.new_batch_http_request(callback=receive)
    for key in ids:
        batch.add(service.users().messages().get(
            userId="me", id=key, format="metadata", metadataHeaders=["From", "Subject", "Date"],
        ), request_id=key)
    await execute(batch)
    return [messages[key] for key in ids]


@tool(response_format="content_and_artifact")
@explain_errors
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
    services, broken = await authed_services(user_id, "gmail", "v1")
    if not services:
        return await not_connected_message(user_id, broken)
    lines = []
    for service, connection in services:
        results = await execute(service.users().messages().list(userId="me", maxResults=max(1, min(max_results, 50))))
        for msg in await _metadata(service, results):
            headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
            lines.append(f"- From: {headers.get('From', '?')}, Subject: {headers.get('Subject', '(no subject)')}, "
                         f"Date: {headers.get('Date', '?')}{_in(connection, services)}")
    return (untrusted.wrap("emails", "\n".join(lines)) if lines else "No recent emails found."), None


def _in(connection: Any, services: Sequence[tuple[Any, Any]]) -> str:
    """", in work@x.com" when the user has more than one account, so the
    agent (and they) know where each email or event came from (W-012)."""
    return f", in {connection.google_email}" if len(services) > 1 else ""


@tool(response_format="content_and_artifact")
@explain_errors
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
    services, broken = await authed_services(user_id, "gmail", "v1")
    if not services:
        return await not_connected_message(user_id, broken)
    lines = []
    for service, connection in services:
        results = await execute(service.users().messages().list(userId="me", q=query, maxResults=max(1, min(max_results, 50))))
        for msg in await _metadata(service, results):
            headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
            snippet = msg.get("snippet", "")
            lines.append(
                f"- From: {headers.get('From', '?')}, Subject: {headers.get('Subject', '(no subject)')}, "
                f"Date: {headers.get('Date', '?')}{_in(connection, services)}" + (f"\n  {snippet}" if snippet else "")
            )
    return (untrusted.wrap("emails", "\n".join(lines)) if lines else "No emails found matching that search."), None


@tool(response_format="content_and_artifact")
async def draft_send_email(  # noqa: PLR0913 - LangChain @tool: the parameters are the tool schema the model fills
    config: RunnableConfig, state: Annotated[dict[str, Any], InjectedState], to: str = "", subject: str = "",
    body: str = "", user_said: str = "", from_account: str = "",
) -> tuple[str, dict[str, Any] | None]:
    """Draft an email to send. This does NOT send it - it only prepares a
    draft and shows it with Yes / No; the user's answer is carried out
    without you.
    Fill in only what the user said: leave `to` or `body` empty if they
    haven't said who it's for or what it should say - never invent them;
    the tool asks them itself and keeps the request waiting. Write the
    subject yourself if they didn't give one.
    user_said: the user's own words saying what the email should say,
    copied exactly from their message ("the meeting moves to 4pm on
    Friday"); body is your wording of it. Without them the tool asks - and
    its question is then your whole reply: stop there.
    from_account: an explicit sender address must match the connected Google account.
    """
    user_id = config["configurable"]["user_id"]
    # What they already gave while this email waited for details.
    remembered = await missing_details.recall(user_id, email_clarify.TOOL)
    to, subject = to or remembered.get("to", ""), subject or remembered.get("subject", "")
    # The content must come from the user: words they actually wrote.
    content = body if missing_details.said_by_user(user_said, state) else ""
    needed = missing_details.missing(email_clarify.REQUIRED, {"to": to, "body": content})
    if needed:
        return await missing_details.ask(user_id, email_clarify.TOOL, email_clarify.action(to), needed, state,
                                         known={"to": to, "subject": subject})
    unchecked = [a for a in untrusted.addresses_in(to) if not missing_details.said_by_user(a, state)]
    return await make_draft(user_id, to, subject, body, unchecked, from_account)


async def make_draft(  # noqa: PLR0913 - the email's fields
    user_id: uuid.UUID, to: str, subject: str, body: str, unchecked: Sequence[str] = (), from_account: str = "",
) -> tuple[str, dict[str, Any] | None]:
    """The email draft, shown with Yes / No - from the tool, or from code
    when the user's answer completed it (agent/clarify/email.py).
    unchecked: recipients the user didn't type - flagged in the draft.
    Bind the draft to the current Google connection.
    Without Google there is no draft: the Connect Google prompt instead."""
    target = await draft_connection(user_id, "gmail", from_account)
    if isinstance(target, tuple):
        return target
    account = target.google_email if from_account else ""
    subject = subject.strip() or " ".join(body.split()[:8])
    ttl = get_settings().agent.pending_action_ttl_minutes
    item = await create_pending_action(user_id, _KIND, {"to": to, "subject": subject, "body": body,
                                                        **binding(target)}, ttl)
    await missing_details.done(user_id, email_clarify.TOOL)
    sender = f"From: {account}, " if account else ""
    return drafts.shown(
        f"Draft ready - {sender}To: {to}, Subject: {subject}, Body: {body}\n"
        + (f"{untrusted.check_note(unchecked)}\n" if unchecked else "")
        + "Send it? Or tell me what to change.", item)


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
@explain_errors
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
    everyone else on the original. It is shown with Yes / No; the user's answer is carried out without you.
    """
    user_id = config["configurable"]["user_id"]
    services, broken = await authed_services(user_id, "gmail", "v1")
    if not services:
        return await not_connected_message(user_id, broken)
    # Bind the reply to the grant that supplied the message.
    best: tuple[int, dict[str, Any], Any] | None = None
    for service, connection in services:
        found = (await execute(service.users().messages().list(userId="me", q=email_query, maxResults=1))).get("messages", [])
        if not found:
            continue
        msg = await execute(service.users().messages().get(
            userId="me", id=found[0]["id"], format="metadata", metadataHeaders=_REPLY_HEADERS,
        ))
        received = int(msg.get("internalDate") or 0)
        if best is None or received > best[0]:
            best = (received, msg, connection)
    if best is None:
        return f"Couldn't find an email matching \"{email_query}\" - try search_emails to look first.", None
    _, msg, connection = best
    headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
    payload = build_reply(headers, msg.get("threadId", ""), connection.google_email, body, reply_all)
    if missing := missing_write_permission(connection, "gmail"):
        return await not_connected_message(user_id, missing)
    payload.update(binding(connection))

    ttl = get_settings().agent.pending_action_ttl_minutes
    item = await create_pending_action(user_id, _KIND, payload, ttl)
    cc_line = f"\nCc: {payload['cc']}" if payload["cc"] else ""
    return drafts.shown(
        f"Reply draft to {payload['replying_to']}\n"
        f"To: {payload['to']}{cc_line}\nSubject: {payload['subject']}\n\n{body}\n\n"
        f"Send it? Or tell me what to change.", item)


@explain_errors
async def send_email(action: PendingAgentAction, session: AsyncSession, user_id: uuid.UUID) -> tuple[str, dict[str, Any] | None]:
    """The confirmed email draft (waiting/drafts.py): sends
    the real email or reply, from the account the draft names."""
    service, connection = await authed_service(
        user_id, "gmail", "v1", draft=action.payload,
    )
    if service is None:
        return await not_connected_message(user_id, connection)
    scopes = getattr(connection, "granted_scopes", None) or []
    if not GMAIL_SEND.intersection(scopes):
        return "Can't send right now - connected, but without permission to send email. Reconnect to grant it.", None

    sent = await submit(service.users().messages().send(userId="me", body=build_message(action.payload)), action, session)

    action.status = PendingActionStatus.EXECUTED
    action.executed_result = {"message_id": sent.get("id")}
    await session.commit()
    if action.payload.get("thread_id"):
        return f"Sent your reply to {action.payload['to']}.", None
    return f"Sent the email to {action.payload['to']}.", None
