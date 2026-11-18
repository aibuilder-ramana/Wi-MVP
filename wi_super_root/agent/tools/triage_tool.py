"""What needs the user's attention in their inbox, from the email triage
results (agent/triage). The rows hold only Gmail ids and the decision, so
each email's sender and subject are read live from Gmail here and never
stored."""
import logging
import uuid
from datetime import UTC, datetime, timedelta, timezone
from typing import Optional, Tuple

from googleapiclient.errors import HttpError
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from wi_common.config import get_settings
from wi_common.db.models import TriageDecision
from wi_common.db.session import db_manager

from ..helpers._google_connection import authed_service, not_connected_message
from ..triage import store

logger = logging.getLogger("wi_super_root.agent.tools.triage_tool")

_MAX_DAYS = 7


def _headers(service, message_id: str) -> dict | None:
    try:
        msg = service.users().messages().get(
            userId="me", id=message_id, format="metadata", metadataHeaders=["From", "Subject"],
        ).execute()
    except HttpError:
        return None  # deleted since, or no longer readable
    except Exception:
        logger.warning("could not read an email's headers", exc_info=True, extra={"message_id": message_id})
        return None
    return {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}


def _line(headers: dict, urgent: bool) -> str:
    mark = "[urgent] " if urgent else ""
    return f"- {mark}From: {headers.get('From', '?')}, Subject: {headers.get('Subject', '(no subject)')}"


@tool(response_format="content_and_artifact")
async def emails_needing_attention(config: RunnableConfig, days: int = 2) -> tuple[str, dict | None]:
    """Which recent emails need the user's attention: ones they should reply
    to, and ones worth knowing about (no reply needed), urgent ones first.
    Use for "what needs my attention", "anything important in my inbox",
    "what do I need to reply to", "any urgent emails". NOT for finding a
    specific email by sender or topic (use search_emails) and NOT for simply
    listing the inbox (use get_recent_emails).

    - days: how far back to look, 1 to 7 (default 2).
    """
    if not get_settings().feature_flags.email_triage_consumer_enabled:
        return "Inbox triage isn't switched on yet, so I can't tell which emails are important.", None
    user_id = config["configurable"]["user_id"]
    service, connection = await authed_service(user_id, "gmail", "v1")
    if service is None:
        return await not_connected_message(user_id, connection)

    since = datetime.now(UTC) - timedelta(days=max(1, min(days, _MAX_DAYS)))
    uid = user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))
    async with db_manager.session() as session:
        rows = await store.recent(session, uid, [TriageDecision.RESPOND, TriageDecision.NOTIFY], since)

    reply: list[str] = []
    know: list[str] = []
    for row in rows:
        headers = _headers(service, row.message_id)
        if headers is None:
            continue
        (reply if row.decision == TriageDecision.RESPOND else know).append(_line(headers, row.urgent))

    if not reply and not know:
        return "Nothing in the last few days needs your attention.", None
    parts = []
    if reply:
        parts.append("Needs a reply:\n" + "\n".join(reply))
    if know:
        parts.append("Worth knowing (no reply needed):\n" + "\n".join(know))
    return "\n\n".join(parts), None
