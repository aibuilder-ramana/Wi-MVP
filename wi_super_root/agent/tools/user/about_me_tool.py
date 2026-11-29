"""Everything Wi has on file about the user, from their own users row (and
their active Google connection) and everything they asked Wi to remember
(user_memories), handed to the agent to answer from. No
extra LLM call: the agent is the model that reads it. Secrets (password
hash, tokens) and the raw LinkedIn snippet are never included."""
import logging
import uuid
from typing import List

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from sqlalchemy import select

from wi_common.db.models import GoogleConnection, GoogleConnectionStatus, User, UserMemory
from wi_common.db.session import db_manager
from wi_super_root.agent.memory import store as memory_store
from wi_super_root.agent.tools.user.connections.linkedin import linkedin_summary
from wi_super_root.agent.tools.user.timezone import resolve_timezone

logger = logging.getLogger("wi_super_root.agent.tools.about_me")

_SCOPE_NAMES = {"gmail": "Gmail", "calendar": "Google Calendar", "contacts": "Contacts"}


def _google_services(scopes: list[str]) -> str:
    names = []
    for key, label in _SCOPE_NAMES.items():
        if any(f"/auth/{key}" in scope for scope in scopes or []) and label not in names:
            names.append(label)
    return ", ".join(names) or "no data access"


_MEMORY_HEADINGS = {"profile": "About them", "directive": "How they want Wi to behave", "fact": "Things they told Wi"}


def describe_memories(memories: list[UserMemory]) -> list[str]:
    """Every memory, grouped by kind - so "what do you remember about me"
    is complete and honest, and they can ask Wi to forget any of it."""
    if not memories:
        return ["What they asked Wi to remember: nothing yet"]
    lines = ["What they asked Wi to remember (they can say \"forget ...\" to remove any of it):"]
    for kind, heading in _MEMORY_HEADINGS.items():
        texts = [m.text for m in memories if m.kind == kind]
        if texts:
            lines.append(f"  {heading}:")
            lines.extend(f"    - {t}" for t in texts)
    return lines


def describe_user(
    user: User, connections: list[GoogleConnection], tz_name: str | None, tz_source: str,
    memories: list[UserMemory] | None = None,
) -> str:
    lines = ["What Wi has on file about this user:"]
    if user.name:
        lines.append(f"Name: {user.name}")
    if user.phone_number:
        lines.append(f"WhatsApp number: {user.phone_number}")
    if user.email:
        lines.append(f"Account email: {user.email}")
    if user.created_at:
        lines.append(f"Joined Wi: {user.created_at:%d %B %Y}")
    tz_from = {"user": "set by the user", "calendar": "from Google Calendar", "phone": "from phone number"}
    lines.append(f"Time zone: {tz_name} ({tz_from[tz_source]})" if tz_name else "Time zone: not known yet")
    if connections:
        for conn in connections:
            lines.append(
                f"Connected Google account: {conn.google_email} ({_google_services(conn.granted_scopes)}), "
                f"connected {conn.connected_at:%d %B %Y}"
            )
    else:
        lines.append("Connected Google account: none")
    if user.has_linkedin:
        lines.append(f"LinkedIn: {user.linkedin_url}")
        summary = linkedin_summary(user.linkedin_profile or {})
        if summary:
            lines.extend("  " + line for line in summary.splitlines())
    else:
        lines.append("LinkedIn: not connected")
    prefs = user.preferences or {}
    lines.append(
        "Lets Wi use their Wi conversations to improve Wi: "
        + ("no" if prefs.get("improve_with_data") is False else "yes")
    )
    if user.invite_code:
        lines.append(f"Their invite code: {user.invite_code}")
    lines.extend(describe_memories(memories or []))
    return "\n".join(lines)


async def _memories(user_id: uuid.UUID) -> list[UserMemory]:
    """Never raises: a failed read (e.g. before the migration has run)
    only leaves the memories out."""
    try:
        async with db_manager.session() as session:
            return await memory_store.active(session, user_id)
    except Exception:
        logger.warning("could not read the user's memories", exc_info=True)
        return []


@tool
async def about_me(config: RunnableConfig) -> str:
    """What Wi knows about the user themselves, straight from their account:
    name, WhatsApp number, email, when they joined, time zone, connected
    Google account, LinkedIn profile (role, company, education, skills),
    data setting, invite code, and everything they asked Wi to remember.
    Use for "what do you know about me", "what do you remember about me",
    "what's my email on file", "which Gmail did I connect", "what does my
    LinkedIn say", "what's my invite code". Answer only what was asked,
    from this. NOT for career advice (career_context) or for searching
    their emails or calendar.
    """
    user_id = config["configurable"]["user_id"]
    uid = user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))
    async with db_manager.session() as session:
        user = await session.get(User, uid)
        connections = list((await session.execute(
            select(GoogleConnection).where(
                GoogleConnection.user_id == uid, GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
            )
        )).scalars().all())
    memories = await _memories(uid)
    if user is None:
        return "No account found for this user."
    tz_name, tz_source = await resolve_timezone(uid, user.phone_number)
    return describe_user(user, connections, tz_name, tz_source, memories)
