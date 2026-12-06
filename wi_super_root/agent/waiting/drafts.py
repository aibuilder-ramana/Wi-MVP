"""confirm_pending / cancel_pending: the agent's two tools for the user's
answer to whatever is waiting (pending.py) - a draft or a reminder
question. The one yes/no step (confirm.decide) names the item in its note;
with no item named, the only waiting item is the one, and with several
they ask which.

Doing the real write stays with each domain: email_tool.send_email,
calendar_tool.create_event / update_event / delete_event /
respond_to_invite, swiggy_tool.place_food_order,
memory_tool.forget_memories; a reminder question is answered by wi_nudges
(service.answer_pending), whose reply goes to the user exactly as returned.
"""
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_common.db.session import db_manager
from wi_nudges import service as nudges_service
from wi_super_root.agent.waiting import store as pending
from wi_super_root.agent.tools.food import swiggy_tool
from wi_super_root.agent.tools.google import calendar_tool, email_tool
from wi_super_root.agent.tools.reminders import reminders_tool
from wi_super_root.agent.tools.user import memory_tool

logger = logging.getLogger("wi_super_root.agent.waiting.drafts")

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


def _user(config: RunnableConfig) -> uuid.UUID:
    user_id = config["configurable"]["user_id"]
    return user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))


async def _answer_reminder(action: PendingAgentAction, answer: str, config: RunnableConfig) -> _Reply:
    """A reminder question is answered by wi_nudges; its reply (and any
    buttons) is sent exactly as returned."""
    reply = await nudges_service.answer_pending(
        _user(config), str(config["configurable"].get("from_number") or ""),
        config["configurable"].get("inbound_message_id"), action.id, answer,
        llm_complete=reminders_tool._llm_complete,
    )
    return reply.text, reminders_tool.artifact(reply)


@tool(response_format="content_and_artifact")
async def confirm_pending(config: RunnableConfig, item: str = "", answer: str = "y") -> _Reply:
    """Carry out the user's answer to what is waiting for it: go ahead with
    a draft (send the email or reply, create/change/delete the event,
    answer the invite, place the food order, forget the memories), or
    answer a reminder question. This actually sends, books, orders or
    deletes. Call it for a [Pending-action classifier: CONFIRM item=...] or
    [...: ANSWER <code> item=...] note, or when the user clearly says yes
    to a draft they name.

    item: the item id from the note ("item=3f2a91c0"), or "" for the only
    waiting item.
    answer: the answer code from the note - "y" (yes) unless the note says
    ANSWER with another code ("1", "2", "d", "s").
    """
    user_id = _user(config)
    try:
        async with db_manager.session() as session:
            action = await pending.choose(session, user_id, item, "confirm")
            if isinstance(action, str):
                return action, None
            if action.kind in pending.NUDGE_KINDS:
                chosen = action
            elif answer != "y":
                return f"That {pending.label_for(action.kind)} only takes yes or no.", None
            elif action.kind == "place_food_order" and swiggy_tool._not_enabled(config):
                return "Food ordering isn't turned on for this number yet.", None
            else:
                return await EXECUTE[action.kind](action, session, user_id)
        return await _answer_reminder(chosen, answer or "y", config)
    except Exception:
        logger.exception("confirm_pending failed", extra={"user_id": str(user_id)})
        return FAILED, None


@tool(response_format="content_and_artifact")
async def cancel_pending(config: RunnableConfig, item: str = "") -> _Reply:
    """Drop what is waiting for the user's answer, without doing it - a
    draft, or "no" to a reminder question. Call it for a [Pending-action
    classifier: CANCEL item=...] note, or when the user clearly says no to
    a draft they name ("don't send the email to Ravi").

    item: the item id from the note, or "" for the only waiting item.
    """
    user_id = _user(config)
    try:
        async with db_manager.session() as session:
            action = await pending.choose(session, user_id, item, "cancel")
            if isinstance(action, str):
                return action, None
            if action.kind in pending.NUDGE_KINDS:
                chosen = action
            else:
                action.status = PendingActionStatus.CANCELLED
                action.updated_at = datetime.now(UTC)
                await session.commit()
                return CANCELLED.get(action.kind, "Cancelled."), None
        return await _answer_reminder(chosen, "n", config)
    except Exception:
        logger.exception("cancel_pending failed", extra={"user_id": str(user_id)})
        return FAILED, None
