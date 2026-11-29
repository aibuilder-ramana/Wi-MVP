"""confirm_pending / cancel_pending: the agent's two tools for the user's
yes or no to a draft. They act on whatever is actually waiting
(pending.resolve_pending), so a bare "yes" always reaches the right draft;
when more than one kind is waiting, they ask which one.

Doing the real write stays with each domain: email_tool.send_email,
calendar_tool.create_event / update_event / delete_event /
respond_to_invite, swiggy_tool.place_food_order, memory_tool.forget_memories. Reminder questions are
answered with manage_reminders.
"""
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_common.db.session import db_manager
from wi_super_root.agent.tools.drafts.pending import resolve_pending
from wi_super_root.agent.tools.food import swiggy_tool
from wi_super_root.agent.tools.google import calendar_tool, email_tool
from wi_super_root.agent.tools.user import memory_tool

logger = logging.getLogger("wi_super_root.agent.tools.drafts")

_Reply = tuple[str, dict[str, Any] | None]
# A raised exception would leave a tool call with no reply in the saved
# conversation, so a failure is an ordinary reply instead.
FAILED = "That didn't go through because of a problem on my side - please check and try again in a moment."
_Execute = Callable[[PendingAgentAction, AsyncSession, Any], Awaitable[_Reply]]

EXECUTE: dict[str, _Execute] = {
    "send_email": email_tool.send_email,
    "create_event": calendar_tool.create_event,
    "update_event": calendar_tool.update_event,
    "delete_event": calendar_tool.delete_event,
    "respond_event": calendar_tool.respond_to_invite,
    "place_food_order": swiggy_tool.place_food_order,
    memory_tool.FORGET_KIND: memory_tool.forget_memories,
}

CANCELLED = {
    "send_email": "Cancelled - the email was not sent.",
    "create_event": "Cancelled - the event was not created.",
    "update_event": "Cancelled - the event was not changed.",
    "delete_event": "Cancelled - the event was not deleted.",
    "respond_event": "Okay - the invite was left unanswered.",
    "place_food_order": "Cancelled - the order was not placed.",
    memory_tool.FORGET_KIND: "Okay - I'll keep remembering it.",
}


@tool(response_format="content_and_artifact")
async def confirm_pending(config: RunnableConfig) -> _Reply:
    """Go ahead with the draft waiting for the user's yes - an email or
    reply, a new/changed/deleted calendar event, an invite answer, a food
    order, or forgetting something Wi remembers. Call it when the message
    is a yes to that draft ("yes", "send it", "book it", "go ahead", or a
    [Pending-action classifier: CONFIRM] note). This actually sends,
    books, orders or deletes.
    """
    user_id = config["configurable"]["user_id"]
    try:
        async with db_manager.session() as session:
            action = await resolve_pending(session, user_id, "confirm", check_expiry=True)
            if isinstance(action, str):
                return action, None
            if action.kind == "place_food_order" and swiggy_tool._not_enabled(config):
                return "Food ordering isn't turned on for this number yet.", None
            return await EXECUTE[action.kind](action, session, user_id)
    except Exception:
        logger.exception("confirm_pending failed", extra={"user_id": str(user_id)})
        return FAILED, None


@tool
async def cancel_pending(config: RunnableConfig) -> str:
    """Drop the draft waiting for the user's yes, without doing it. Call it
    when the message is a no to that draft ("no", "cancel", "don't send
    it", "scrap it", or a [Pending-action classifier: CANCEL] note).
    """
    user_id = config["configurable"]["user_id"]
    try:
        async with db_manager.session() as session:
            action = await resolve_pending(session, user_id, "cancel", check_expiry=False)
            if isinstance(action, str):
                return action
            action.status = PendingActionStatus.CANCELLED
            await session.commit()
    except Exception:
        logger.exception("cancel_pending failed", extra={"user_id": str(user_id)})
        return FAILED
    return CANCELLED.get(action.kind, "Cancelled.")
