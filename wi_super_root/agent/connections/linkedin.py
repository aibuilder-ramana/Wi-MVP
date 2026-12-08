"""Shared LinkedIn connect-prompt/lookup helpers - not tools themselves,
the boilerplate tools/linkedin_tool.py's two tools need. Mirrors
agent/connections/google.py's shape (template send with a plain-text
fallback), but the connect link here is a single fixed URL
(linkedin.com/in/me/ - every user goes to the same place, unlike
Google's per-user signed link), so there's no token to mint.
"""
import asyncio
import logging
import uuid
from typing import Any, Optional

from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_connectors.wi_linkedin import LinkedInProfile, lookup_linkedin_profile
from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig, Sent
from wi_super_root.agent import channel as agent_channel

logger = logging.getLogger("wi_super_root.agent.connections.linkedin")

_whatsapp_client = MetaWhatsAppClient(MetaWhatsAppConfig())
FIXED_CONNECT_URL = "https://www.linkedin.com/in/me/"


async def get_stored_linkedin_context(user_id: uuid.UUID) -> str | None:
    """None if nothing's stored yet - callers send the connect prompt in
    that case. Otherwise a plain-text summary read out of the stored
    LinkedIn JSON on the user row, for the model to actually use when answering
    a career question (not just a yes/no "is it connected" check)."""
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
    if user is None or not user.has_linkedin:
        return None
    return linkedin_summary(user.linkedin_profile or {})


def linkedin_summary(data: dict[str, Any]) -> str | None:
    """The stored LinkedIn JSON as plain lines the model can read."""
    lines = []
    if data.get("name"):
        lines.append(f"Name: {data['name']}")
    if data.get("headline"):
        lines.append(f"Headline: {data['headline']}")
    if data.get("location"):
        lines.append(f"Location: {data['location']}")
    for entry in data.get("work_experience") or []:
        bits = [entry.get("title"), entry.get("company"), entry.get("dates")]
        lines.append("Work experience: " + " at ".join(b for b in bits[:2] if b) + (f" ({bits[2]})" if bits[2] else ""))
    for entry in data.get("education") or []:
        bits = [entry.get("degree"), entry.get("school"), entry.get("dates")]
        lines.append("Education: " + ", ".join(b for b in bits[:2] if b) + (f" ({bits[2]})" if bits[2] else ""))
    if data.get("skills"):
        lines.append("Skills: " + ", ".join(data["skills"]))
    if data.get("summary"):
        lines.append(f"Summary: {data['summary']}")
    return "\n".join(lines) if lines else None


async def send_linkedin_connect_prompt(user_id: uuid.UUID) -> str | None:
    """Sends wi_linkedin_connect_v1 directly - returns "" on success (the
    template is the whole message; confirmed live 2026-11-01 that a
    confirmation sentence on top of it is unwanted, same "the tool
    already sent something, don't add text" pattern as confirm_signup/
    wi_welcome_v1), or None if the send failed (not yet approved, or a
    real send error) - caller falls back to plain text in that case,
    same pattern as agent/connections/google.py's send_connect_prompt.
    None on a turn from the Wi app too (agent/channel.py): the template is
    WhatsApp's, the app gets the text fallback.
    """
    if agent_channel.is_web():
        return None
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
    if user is None or not user.phone_number:
        return None
    to_number = user.phone_number.lstrip("+")
    result = await asyncio.to_thread(
        _whatsapp_client.send_template, to_number, "wi_linkedin_connect_v1", "en", [], None,
    )
    if isinstance(result, Sent):
        return ""
    logger.warning("wi_linkedin_connect_v1 send failed for user %s: %r", user_id, result)
    return None


def linkedin_connect_fallback_text() -> str:
    return (
        f"To look at your LinkedIn profile, open this link: {FIXED_CONNECT_URL}\n"
        "In the app, tap the three dots on your profile and \"Share profile\" to copy your link. "
        "In a browser, just copy the URL from your address bar. Then paste it here."
    )


async def store_linkedin_profile(user_id: uuid.UUID, linkedin_url: str) -> LinkedInProfile:
    """Looks up and saves in one call, onto the user's own row (most
    recent lookup wins, not a history log)."""
    profile = await lookup_linkedin_profile(linkedin_url, user_id=user_id)
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
        if user is None:
            raise LookupError(f"user {user_id} not found")
        user.set_linkedin(profile.linkedin_url, profile.source, profile.raw_snippet, profile.model_dump(
            include={"name", "headline", "location", "work_experience", "education", "skills", "summary"}
        ))
    return profile
