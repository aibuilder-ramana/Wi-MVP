"""What the Claude connector does for a user (wi-web-service's MCP server,
wi_web_service/mcp_connector/, calls it through internal_api.py with the service
token; the user was identified there by their OAuth access token).

    find_expert     one generated Wi Expert for their question (their city
                    shapes it, demo/expert.py), with the link to chat with
                    them and book a call on Wi
    profile         what Wi knows about them, for the assistant to build on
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


async def find_expert(user_id: uuid.UUID, question: str) -> dict[str, Any]:
    await _user(user_id)
    result = await get_expert_result(user_id, question)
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
    return await imported.current(user_id, source)


async def save_profile(user_id: uuid.UUID, source: str, summary: str, items: list[str]) -> dict[str, Any]:
    await _user(user_id)
    result = await imported.save(user_id, source, summary, items)
    return {"summary_saved": result.summary_saved, "saved": result.saved, "not_saved": result.skipped}
