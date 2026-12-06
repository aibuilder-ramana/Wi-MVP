"""The user's answer to a draft or a reminder question, carried out in code
(agent/reply/handle.py, after the reply router, or a tapped button) - no
agent tool, no note for the model to follow.

    carry_out(...)   yes (or an option) -> the write itself
    cancel(...)      no -> nothing is done
    shown(...)       a draft tool's reply with [Yes] [No] buttons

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
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_common.db.session import db_manager
from wi_nudges import service as nudges_service
from wi_super_root import telemetry
from wi_super_root.agent.waiting import open_items, undo_send
from wi_super_root.agent.waiting import store as pending

logger = logging.getLogger("wi_super_root.agent.waiting.drafts")

DRAFT_ARTIFACT_KIND = "draft"
_Reply = tuple[str, dict[str, Any] | None]
FAILED = "That didn't go through because of a problem on my side - please check and try again in a moment."
_Execute = Callable[[PendingAgentAction, AsyncSession, Any], Awaitable[_Reply]]

CANCELLED = {
    "send_email": "Cancelled - the email was not sent.",
    "create_event": "Cancelled - the event was not created.",
    "update_event": "Cancelled - the event was not changed.",
    "delete_event": "Cancelled - the event was not deleted.",
    "respond_event": "Okay - the invite was left unanswered.",
    "place_food_order": "Cancelled - the order was not placed.",
    "forget_memory": "Okay - I'll keep remembering it.",
}


def _executors() -> dict[str, _Execute]:
    # Imported here: each domain's tool module saves its drafts through
    # agent.waiting.store, so importing them at the top would be a cycle.
    from wi_super_root.agent.tools.food import swiggy_tool  # noqa: PLC0415
    from wi_super_root.agent.tools.google import calendar_tool, email_tool  # noqa: PLC0415
    from wi_super_root.agent.tools.user import memory_tool  # noqa: PLC0415
    return {
        "send_email": email_tool.send_email,
        "create_event": calendar_tool.create_event,
        "update_event": calendar_tool.update_event,
        "delete_event": calendar_tool.delete_event,
        "respond_event": calendar_tool.respond_to_invite,
        "place_food_order": swiggy_tool.place_food_order,
        memory_tool.FORGET_KIND: memory_tool.forget_memories,
    }

# A yes or no that arrives after its draft was already sent, cancelled or
# expired (a double tap, a redelivered message): nothing happens twice.
ALREADY_SETTLED = "That one is already done or isn't waiting any more - nothing more to do."

async def undo_added(config: RunnableConfig, item: str) -> _Reply:
    """[Undo] on an event added at once (calendar_tool._add_at_once) or a
    memory just saved (memory_tool.remember)."""
    user_id = _user(config)
    try:
        async with db_manager.session() as session:
            action = await pending.choose(session, user_id, item, "undo")
            if isinstance(action, str):
                return action, None
            claimed = await pending.claim(session, action)
            if claimed is None:
                return ALREADY_SETTLED, None
            if claimed.kind == pending.UNDO_MEMORY_KIND:
                from wi_super_root.agent.tools.user import memory_tool  # noqa: PLC0415 - see _executors
                await memory_tool.forget_memories(claimed, session, user_id)
                return "Okay - I won't remember that.", None
            from wi_super_root.agent.tools.google.calendar_tool import remove_added_event  # noqa: PLC0415 - see _executors
            return await remove_added_event(claimed, session, user_id)
    except Exception:
        logger.exception("undoing an added event failed", extra={"user_id": str(user_id)})
        return FAILED, None


def _settled(action: PendingAgentAction, outcome: str) -> None:
    """How the draft ended, and how long the user took (wi.agent.draft.*)."""
    telemetry.draft_outcome.add(1, {"kind": action.kind, "outcome": outcome})
    created = getattr(action, "created_at", None)
    if created is not None:
        seconds = (datetime.now(UTC) - (created if created.tzinfo else created.replace(tzinfo=UTC))).total_seconds()
        telemetry.draft_time_to_answer.record(max(seconds, 0.0), {"kind": action.kind, "answer": outcome})


def shown(text: str, item: PendingAgentAction) -> _Reply:
    """A draft tool's reply: the draft, sent exactly as written, with [Yes]
    [No] - a tap goes straight to this draft (open_items.button ids)."""
    ref = pending.ref(item)
    return text, {"kind": DRAFT_ARTIFACT_KIND, "text": text,
                  "buttons": [open_items.button(ref, "y", "Yes"), open_items.button(ref, "n", "No")]}


def _user(config: RunnableConfig) -> uuid.UUID:
    user_id = config["configurable"]["user_id"]
    return user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))


async def _answer_reminder(action: PendingAgentAction, answer: str, config: RunnableConfig) -> _Reply:
    """A reminder question is answered by wi_nudges; its reply (and any
    buttons) is sent exactly as returned."""
    from wi_super_root.agent.tools.reminders import reminders_tool  # noqa: PLC0415 - see _executors
    reply = await nudges_service.answer_pending(
        _user(config), str(config["configurable"].get("from_number") or ""),
        config["configurable"].get("inbound_message_id"), action.id, answer,
        llm_complete=reminders_tool._llm_complete,
    )
    return reply.text, reminders_tool.artifact(reply)


async def carry_out(config: RunnableConfig, item: str = "", answer: str = "y") -> _Reply:
    """The user said yes (or picked an option) to this item - by its ref, or
    the only waiting item: do it."""
    user_id = _user(config)
    try:
        async with db_manager.session() as session:
            action = await pending.choose(session, user_id, item, "confirm")
            if isinstance(action, str):
                return action, None
            if action.kind not in pending.NUDGE_KINDS:
                if answer != "y":
                    return f"That {pending.label_for(action.kind)} only takes yes or no.", None
                claimed = await pending.claim(session, action)
                if claimed is None:
                    telemetry.draft_outcome.add(1, {"kind": action.kind, "outcome": "late"})
                    return ALREADY_SETTLED, None
                action = claimed
                if undo_send.queued(action):
                    return undo_send.ON_ITS_WAY, None
                _settled(action, "confirmed")
                if action.kind == undo_send.KIND and undo_send.window_seconds() > 0:
                    # Undo for email: sent when the window ends, not now.
                    return await undo_send.queue(action, str(config["configurable"].get("from_number") or ""))
                if action.kind == "place_food_order":
                    from wi_super_root.agent.tools.food import swiggy_tool  # noqa: PLC0415 - see _executors
                    if swiggy_tool._not_enabled(config):
                        return "Food ordering isn't turned on for this number yet.", None
                return await _executors()[action.kind](action, session, user_id)
        return await _answer_reminder(action, answer or "y", config)
    except Exception:
        logger.exception("carrying out a waiting item failed", extra={"user_id": str(user_id)})
        return FAILED, None


async def cancel(config: RunnableConfig, item: str = "") -> _Reply:
    """The user said no to this item - by its ref, or the only waiting item:
    nothing is done."""
    user_id = _user(config)
    try:
        async with db_manager.session() as session:
            action = await pending.choose(session, user_id, item, "cancel")
            if isinstance(action, str):
                return action, None
            if action.kind not in pending.NUDGE_KINDS:
                claimed = await pending.claim(session, action)
                if claimed is None:
                    telemetry.draft_outcome.add(1, {"kind": action.kind, "outcome": "late"})
                    return ALREADY_SETTLED, None
                action = claimed
                _settled(action, "cancelled")
                action.status = PendingActionStatus.CANCELLED
                action.updated_at = datetime.now(UTC)
                await session.commit()
                return CANCELLED.get(action.kind, "Cancelled."), None
        return await _answer_reminder(action, "n", config)
    except Exception:
        logger.exception("cancelling a waiting item failed", extra={"user_id": str(user_id)})
        return FAILED, None
