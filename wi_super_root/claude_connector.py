"""What the Claude connector does for a user (wi-web-service's MCP server,
wi_web_service/mcp_connector/, calls it through internal_api.py with the service
token; the user was identified there by their OAuth access token).

One thing only, by the owner's choice (2026-12-04): find_expert - one
generated Wi Expert for their question (their city shapes it, demo/expert.py),
with the link to chat with them and book a call on Wi.
"""
import logging
import uuid
from typing import Any

from wi_common.db.models import User
from wi_common.db.session import db_manager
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
    return {
        "found": True,
        "name": profile.get("name"),
        "title": profile.get("title"),
        "why": card.get("reason") or profile.get("reason"),
        "link": expert_page_url(get_settings().app.web_service_url, card["token"]),
    }
