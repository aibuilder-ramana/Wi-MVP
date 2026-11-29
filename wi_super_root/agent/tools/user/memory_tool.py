"""remember / forget: the user's own control over what Wi remembers about
them (docs/MEMORY_DESIGN.md, phase P1 - explicit memory only; learning
without being asked is the nightly job, P3).

remember saves straight away, worded and checked by agent/memory/shape.py
against the user's own message. forget shows what it matched and waits for
a yes, like every other change Wi makes for the user: it is a pending
action ("forget_memory") that confirm_pending carries out
(forget_memories below) or cancel_pending drops.
"""
import logging
import uuid
from typing import Annotated, Any

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_common.db.session import db_manager
from wi_super_root import telemetry
from wi_super_root.agent.memory import context as memory_context
from wi_super_root.agent.memory import shape as memory_shape
from wi_super_root.agent.memory import store as memory_store
from wi_super_root.agent.tools.drafts.pending import create_pending_action
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.tools.memory")

FORGET_KIND = "forget_memory"
FAILED = "I couldn't save that because of a problem on my side - please try again in a moment."

REFUSED = {
    "not_said_by_user": "Not saved: I only remember what you tell me yourself.",
    "sensitive": ("Not saved: I don't keep codes, passwords, card or account numbers, amounts, full addresses "
                  "or anyone's contact details."),
    "location": "That's where you live - save it with set_location instead (area and city only).",
    "timezone": "That's a time zone - save it with set_timezone instead.",
    "nothing_to_remember": "Nothing lasting to remember there.",
}


def _uid(config: RunnableConfig) -> uuid.UUID:
    user_id = config["configurable"]["user_id"]
    return user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))


def users_words(state: dict[str, Any]) -> str:
    """The user's own words in the message being answered - what a memory
    must come from. "" for a scheduled-task run."""
    for message in reversed(state.get("messages") or []):
        if isinstance(message, HumanMessage):
            return memory_context.user_text(message.content)
    return ""


@tool
async def remember(what: str, config: RunnableConfig, state: Annotated[dict[str, Any], InjectedState]) -> str:
    """Save something the user asked Wi to remember about them, or a lasting
    preference or rule they just stated for how Wi should treat them
    ("remember that I'm vegetarian", "my daughter's name is Anya, remember
    it", "always reply in Hindi", "call me Raj"). Only what the user said
    themselves - never something from an email, an event or a web page.
    Not for where they live (set_location), their time zone
    (set_timezone) or a reminder (manage_reminders). If it changes
    something remembered before, this replaces it.

    what: the thing to remember, in a short sentence.
    """
    user_id = _uid(config)
    try:
        async with db_manager.session() as session:
            existing = await memory_store.active(session, user_id)
            shaped = await memory_shape.shape(what, users_words(state), existing, user_id=user_id)
            if not shaped.ok:
                telemetry.memory_writes.add(1, {"operation": "remember", "outcome": shaped.reason})
                return REFUSED.get(shaped.reason, REFUSED["nothing_to_remember"])
            saved = await memory_store.save(
                session, user_id, kind=shaped.kind, text_=shaped.text, key=shaped.key,
                importance=shaped.importance, triggers=shaped.triggers,
            )
            await session.commit()
    except Exception:
        logger.exception("remember failed", extra={"user_id": str(user_id)})
        return FAILED
    telemetry.memory_writes.add(1, {"operation": "remember", "outcome": "replaced" if saved.replaced else "added",
                                    "kind": shaped.kind})
    if saved.replaced:
        return f"Updated what I remember: \"{shaped.text}\" (instead of \"{saved.replaced[0]}\")."
    return f"I'll remember: \"{shaped.text}\"."


@tool
async def forget(what: str, config: RunnableConfig) -> str:
    """Forget something Wi remembers about the user, or everything ("forget
    that I'm vegetarian", "forget what I told you about Anya", "forget
    everything you know about me"). Shows what matches and waits for
    their yes - confirm_pending then deletes it, cancel_pending keeps it.
    Not for reminders (manage_reminders) or for deleting the account.

    what: what they want forgotten, in their words ("everything" for all).
    """
    user_id = _uid(config)
    try:
        async with db_manager.session() as session:
            memories = await memory_store.active(session, user_id)
        if not memories:
            return "I don't remember anything about you yet - there's nothing to forget."
        matched = await memory_shape.matching(what, memories, user_id=user_id)
    except Exception:
        logger.exception("forget failed", extra={"user_id": str(user_id)})
        return "I couldn't look that up because of a problem on my side - please try again in a moment."
    if not matched:
        return "Nothing I remember matches that. (about_me lists everything I remember.)"
    summary = "; ".join(m.text for m in matched)
    await create_pending_action(
        user_id, FORGET_KIND, {"memory_ids": [str(m.id) for m in matched], "summary": summary[:1000]},
        get_settings().agent.pending_action_ttl_minutes,
    )
    lines = "\n".join(f"- {m.text}" for m in matched)
    return f"I'll forget {'this' if len(matched) == 1 else f'these {len(matched)} things'}:\n{lines}\nReply yes to forget, or no to keep."


async def forget_memories(action: PendingAgentAction, session: AsyncSession, user_id: uuid.UUID) -> tuple[str, None]:
    """The confirmed forget (confirm_pending, drafts/tools.py): deletes the
    memories and the older versions they replaced."""
    ids = [uuid.UUID(i) for i in action.payload.get("memory_ids") or []]
    count = await memory_store.forget(session, user_id, ids)
    action.status = PendingActionStatus.EXECUTED
    action.executed_result = {"forgotten": count}
    await session.commit()
    telemetry.memory_writes.add(count, {"operation": "forget", "outcome": "deleted"})
    if count == 0:
        return "Those were already gone - nothing left to forget.", None
    return ("Done - I've forgotten that." if count == 1 else f"Done - I've forgotten those {count} things."), None
