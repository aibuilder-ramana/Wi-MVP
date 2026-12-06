"""Everything Wi has on file about the user, handed to the agent to answer
from: their identity (their users row and active Google connection), their
preferences (user_preferences), what Wi remembers about their life
(user_memories) and the "about me" summaries they approved in Claude or
ChatGPT (user_profile_imports). No
extra LLM call: the agent is the model that reads it. Secrets (password
hash, tokens) and the raw LinkedIn snippet are never included."""
import logging
import uuid
from typing import List

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from sqlalchemy import select

from wi_common.db.models import (
    GoogleConnection,
    GoogleConnectionStatus,
    User,
    UserMemory,
    UserPreference,
    UserProfileImport,
)
from wi_common.db.session import db_manager
from wi_super_root.agent.memory import user_memories as user_memory
from wi_super_root.agent.memory import user_preferences as user_preferences
from wi_super_root.agent.memory.user_attributes import resolve_timezone
from wi_super_root.agent.tools.user.connections.linkedin import linkedin_summary

logger = logging.getLogger("wi_super_root.agent.tools.about_me")

_SCOPE_NAMES = {"gmail": "Gmail", "calendar": "Google Calendar", "contacts": "Contacts"}


def _google_services(scopes: list[str]) -> str:
    names = []
    for key, label in _SCOPE_NAMES.items():
        if any(f"/auth/{key}" in scope for scope in scopes or []) and label not in names:
            names.append(label)
    return ", ".join(names) or "no data access"


def describe_saved(preferences: list[UserPreference], memories: list[UserMemory]) -> list[str]:
    """Their preferences and everything Wi remembers - so "what do you
    remember about me" is complete and honest, and they can ask Wi to
    forget any of it."""
    lines = []
    if preferences:
        lines.append("Their preferences (how they want Wi to treat them):")
        lines.extend(f"  - {p.text}" for p in preferences)
    else:
        lines.append("Their preferences: none saved yet")
    if memories:
        lines.append("What Wi remembers about their life:")
        lines.extend(f"  - {m.text}" for m in memories)
    else:
        lines.append("What Wi remembers about their life: nothing yet")
    if preferences or memories:
        lines.append("(They can say \"forget ...\" to remove any of it.)")
    return lines


_ASSISTANT_NAMES = {"claude": "Claude", "chatgpt": "ChatGPT"}


def describe_imports(imports: list[UserProfileImport]) -> list[str]:
    """The summaries an assistant sent through Wi's connector, with the
    user's approval - fuller than the short memories."""
    lines = []
    for row in imports:
        name = _ASSISTANT_NAMES.get(row.source, "another AI assistant")
        lines.append(f"About them, from {name} (they approved sending it, {row.updated_at:%d %B %Y}):")
        lines.extend("  " + line for line in row.summary.splitlines() if line.strip())
    return lines


def describe_user(  # noqa: PLR0913 - everything on file, each from its own table
    user: User, connections: list[GoogleConnection], tz_name: str | None, tz_source: str,
    saved: tuple[list[UserPreference], list[UserMemory]] = ([], []),
    imports: list[UserProfileImport] | None = None,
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
    lines.extend(describe_saved(*saved))
    lines.extend(describe_imports(imports or []))
    return "\n".join(lines)


async def _saved(user_id: uuid.UUID) -> tuple[list[UserPreference], list[UserMemory]]:
    """Never raises: a failed read (e.g. before the migration has run)
    only leaves them out."""
    try:
        async with db_manager.session() as session:
            return await user_preferences.active(session, user_id), await user_memory.active(session, user_id)
    except Exception:
        logger.warning("could not read the user's preferences and memories", exc_info=True)
        return [], []


async def _imports(user_id: uuid.UUID) -> list[UserProfileImport]:
    """Never raises: a failed read (e.g. before the migration has run)
    only leaves them out."""
    try:
        async with db_manager.session() as session:
            return list((await session.execute(
                select(UserProfileImport).where(UserProfileImport.user_id == user_id)
                .order_by(UserProfileImport.updated_at.desc())
            )).scalars().all())
    except Exception:
        logger.warning("could not read the user's assistant summaries", exc_info=True)
        return []


@tool
async def about_me(config: RunnableConfig) -> str:
    """What Wi knows about the user themselves, straight from their account:
    name, WhatsApp number, email, when they joined, time zone, connected
    Google account, LinkedIn profile (role, company, education, skills),
    data setting, invite code, their preferences, everything Wi
    remembers about them, and the fuller "about me" summary they approved
    in Claude or ChatGPT (work, projects, background, goals).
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
    saved = await _saved(uid)
    if user is None:
        return "No account found for this user."
    tz_name, tz_source = await resolve_timezone(uid, user.phone_number)
    return describe_user(user, connections, tz_name, tz_source, saved, await _imports(uid))
