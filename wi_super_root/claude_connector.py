"""What the Claude connector does for a user (wi-web-service's MCP server,
wi_web_service/connectors/claude_mcp/, calls it through internal_api.py with the service
token; the user was identified there by their OAuth access token).

    find_expert     one generated Wi Expert for their question (their city
                    shapes it, demo/expert.py), picked with what the
                    assistant summarised of the chat, what it knows about
                    them and what Wi remembers - with why they fit this
                    user, and the link to chat with them and book a consultation
    profile         what Wi knows about them, for the assistant to build on
                    ("Get my profile", owner 2026-12-29): area and city
                    (never a street), time zone, their background (LinkedIn
                    and approved "about me"), preferences and memories
    save_profile    the "about me" summary and facts the user approved in
                    the assistant (agent/memory/user_profile_imports.py)
"""
import logging
import uuid
from typing import Any

from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_common.experts import avatar_url
from wi_common.experts.generated import for_card
from wi_super_root.agent.memory import user_attributes
from wi_super_root.agent.memory import user_profile_imports as imported
from wi_super_root.config import get_settings
from wi_super_root.demo.expert import get_expert_result
from wi_super_root.whatsapp.cards.carousel_cards import expert_page_url

logger = logging.getLogger("wi_super_root.claude_connector")


class UnknownUser(Exception):
    pass


async def _user(user_id: uuid.UUID) -> User:
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
    if user is None:
        raise UnknownUser(str(user_id))
    return user


MAX_WI_KNOWS_CHARS = 1500


async def _wi_knows(user_id: uuid.UUID) -> str:
    """What Wi remembers about them (preferences and memories), for the
    match - never their name, phone or email."""
    known = await imported.current(user_id, "assistant")
    lines = [*known.get("preferences", []), *known.get("memories", [])]
    return "\n".join(f"- {line}" for line in lines)[:MAX_WI_KNOWS_CHARS]


def expert_context(conversation: str, about_user: str, wi_knows: str) -> str:
    """The context block after the question (demo/expert.py reads it)."""
    parts = [("What was discussed", conversation), ("What their assistant knows about them", about_user),
             ("What Wi remembers about them", wi_knows)]
    return "\n\n".join(f"{label}:\n{text.strip()}" for label, text in parts if text.strip())


async def find_expert(user_id: uuid.UUID, question: str, conversation: str = "", about_user: str = "") -> dict[str, Any]:
    await _user(user_id)
    context = expert_context(conversation, about_user, await _wi_knows(user_id))
    # The assistant only calls this when the user wants help: always an
    # expert, no second judgement on whether the need deserves one.
    result = await get_expert_result(user_id, question, decided=True, context=context,
                                     keep={"conversation": conversation, "about_user": about_user})
    if not result.candidates:
        return {"found": False}
    card = result.candidates[0]
    profile = card.get("profile") or {}
    base_url = get_settings().app.web_service_url
    link = expert_page_url(base_url, card["token"])
    found: dict[str, Any] = {
        "found": True,
        "name": profile.get("name"),
        "title": profile.get("title"),
        "why": card.get("reason") or profile.get("reason"),
        "link": link,
    }
    # The rest of the card Wi shows on WhatsApp (carousel_cards.py): the
    # same picture, rating and price, for the card inside Claude and ChatGPT.
    expert = for_card(card)
    if expert is not None:
        found.update({
            "name": expert.name, "title": expert.title, "first_name": expert.first_name,
            "image_url": avatar_url(expert, base_url),
            "rating": expert.rating, "reviews": expert.reviews, "years": expert.years,
            "price": expert.price, "price_unit": expert.price_unit,
            "profile_link": f"{link}/profile",
        })
    return found


async def profile(user_id: uuid.UUID, source: str) -> dict[str, Any]:
    await _user(user_id)
    place = await user_attributes.stored_location(user_id)
    return {
        "location": place.label if place else None,          # area, city, country - never a street
        "time_zone": await user_attributes.stored_timezone(user_id),
        "background": await user_attributes.background(user_id) or None,
        **await imported.current(user_id, source),
    }


async def save_profile(user_id: uuid.UUID, source: str, summary: str, items: list[str]) -> dict[str, Any]:
    await _user(user_id)
    result = await imported.save(user_id, source, summary, items)
    return {"summary_saved": result.summary_saved, "saved": result.saved, "not_saved": result.skipped}
