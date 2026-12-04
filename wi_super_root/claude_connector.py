"""What the Claude connector can do for a user (wi-web-service's MCP server,
wi_web_service/mcp/, calls these through internal_api.py with the service
token; the user was identified there by their OAuth access token).

Claude does the thinking; these only run Wi's own abilities:
- about_me: what Wi knows about them - name, where they live, time zone,
  preferences and memories. Never their phone number, email, connected
  Google account, invite code or anything read from Gmail or Calendar:
  those don't leave Wi through this door.
- reminders: the same envelope as the agent's manage_reminders tool, run
  by wi_nudges; the reminders themselves arrive on WhatsApp.
- find_expert: one generated Wi Expert for their question, with the link
  to chat with them and book a call.
"""
import logging
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from llm_gateway.clients import acomplete
from llm_gateway.usage import LLMUsage
from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_nudges.schemas import NudgeCommand, NudgeContext, NudgeReply, NudgeStatus
from wi_nudges.service import handle_command
from wi_super_root.agent.llm import fast_client
from wi_super_root.agent.memory import identity as user_identity
from wi_super_root.agent.tools.user.about_me_tool import describe_saved
from wi_super_root.agent.tools.user.timezone import resolve_timezone
from wi_super_root.config import get_settings
from wi_super_root.demo.expert import get_expert_result
from wi_super_root.whatsapp.cards.carousel_cards import expert_page_url

logger = logging.getLogger("wi_super_root.claude_connector")

Action = Literal["create", "list", "modify", "snooze", "complete", "cancel", "skip", "pause", "resume", "undo"]


class UnknownUser(Exception):
    pass


class ReminderRequest(BaseModel):
    user_id: uuid.UUID
    action: Action
    request: str = Field(max_length=500)
    title: str | None = Field(default=None, max_length=200)
    when_text: str | None = Field(default=None, max_length=120)
    target_text: str | None = Field(default=None, max_length=120)
    kind: Literal["todo", "event"] = "todo"
    scope: Literal["occurrence", "series", "all", "unspecified"] = "unspecified"
    request_id: str = Field(max_length=100)


async def _user(user_id: uuid.UUID) -> User:
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
    if user is None:
        raise UnknownUser(str(user_id))
    return user


async def about_me(user_id: uuid.UUID) -> str:
    from wi_super_root.agent.tools.user.about_me_tool import _saved  # noqa: PLC0415 - private helper, reused as is

    user = await _user(user_id)
    tz_name, _ = await resolve_timezone(user_id, user.phone_number)
    identity = await user_identity.load(user_id, tz_name)
    lines = ["What Wi knows about this user:"]
    if user.name:
        lines.append(f"Name: {user.name}")
    lines.append(identity.text() or "Where they live and their time zone: not known yet")
    lines.extend(describe_saved(*await _saved(user_id)))
    return "\n".join(lines)


async def _llm_complete(system: str, user: str, usage: LLMUsage) -> str:
    return await acomplete(fast_client(usage), system, user, 300, None, 0.0)


async def reminders(body: ReminderRequest) -> NudgeReply:
    user = await _user(body.user_id)
    phone = user.phone_number or ""
    if not get_data_access_settings().feature_flags.nudges_enabled_for(phone):
        return NudgeReply(status=NudgeStatus.TEMPORARILY_UNAVAILABLE,
                          text="Reminders aren't available for this account yet.")
    try:
        return await handle_command(
            # The connector's own request id: a retried call replays the stored reply instead of acting twice.
            NudgeContext(body.user_id, phone, f"claude:{body.request_id}", datetime.now(UTC)),
            NudgeCommand(action=body.action, request=body.request, title=body.title, kind=body.kind,
                         when_text=body.when_text, target_text=body.target_text, scope=body.scope),
            llm_complete=_llm_complete,
        )
    except Exception:
        logger.exception("claude connector reminders failed", extra={"user_id": str(body.user_id), "action": body.action})
        return NudgeReply(status=NudgeStatus.TEMPORARILY_UNAVAILABLE,
                          text="That didn't work just now - nothing was changed. Please try again in a moment.")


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
