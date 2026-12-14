"""remember / forget: the user's own control over their preferences
(preferences.md) and what Wi remembers about their life (memory.md) -
docs/agent/MEMORY_DESIGN.md, phase P1. Learning without being asked is the
nightly job (P3).

remember saves straight away, to the right place, worded and checked by
agent/memory/save_checks.py against the user's own message. forget shows what it
matched and waits for a yes, like every other change Wi makes for the
user: a pending action ("forget_memory") that confirm_pending carries out
(forget_memories below) or cancel_pending drops.
"""
import logging
import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import PendingActionStatus, PendingAgentAction, UserPreference
from wi_common.db.session import db_manager
from wi_common.utils.timezones import valid_timezone
from wi_super_root import telemetry
from wi_super_root.agent.memory import save_checks as memory_shape
from wi_super_root.agent.memory import user_memories as user_memory
from wi_super_root.agent.memory import user_preferences as user_preferences
from wi_super_root.agent.memory.chat import window as memory_context
from wi_super_root.agent.waiting import drafts, open_items
from wi_super_root.agent.waiting import store as pending_store
from wi_super_root.agent.waiting.store import UNDO_MEMORY_KIND, create_pending_action
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.tools.memory")

FORGET_KIND = "forget_memory"
FAILED = "I couldn't save that because of a problem on my side - please try again in a moment."

REFUSED = {
    "not_said_by_user": "Not saved: I only remember what you tell me yourself.",
    "sensitive": ("Not saved: I don't keep codes, passwords, card or account numbers, amounts, full addresses "
                  "or anyone's contact details."),
    "location": "That's where you live - save it with update_profile instead (area and city only).",
    "timezone": "That's a time zone - save it with update_profile instead.",
    "nothing_to_remember": "Nothing lasting to remember there.",
}
OVER = "Not saved: that's already over."


def _uid(config: RunnableConfig) -> uuid.UUID:
    user_id = config["configurable"]["user_id"]
    return user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))


def users_today(state: dict[str, Any]) -> date:
    """Today in the user's time zone (the agent's state carries it)."""
    zone = state.get("timezone")
    return datetime.now(ZoneInfo(zone) if zone and valid_timezone(zone) else UTC).date()


def users_words(state: dict[str, Any]) -> str:
    """The user's own words in the message being answered - what anything
    saved must come from. "" for a scheduled-task run."""
    for message in reversed(state.get("messages") or []):
        if isinstance(message, HumanMessage):
            return memory_context.user_text(message.content)
    return ""


def users_message_id(state: dict[str, Any]) -> str | None:
    """The id of the user's message being answered - where a remembered
    fact came from (user_memories.source_ref)."""
    for message in reversed(state.get("messages") or []):
        if isinstance(message, HumanMessage):
            return (message.id or None) and str(message.id)[:64]
    return None


@tool(response_format="content_and_artifact")
async def remember(
    what: str, config: RunnableConfig, state: Annotated[dict[str, Any], InjectedState],
) -> tuple[str, dict[str, Any] | None]:
    """Save something the user asked Wi to remember about them, a lasting
    preference they just stated for how Wi should treat them ("remember
    that I'm vegetarian", "my daughter's name is Anya, remember it",
    "always reply in Hindi", "call me Raj"), or something about them that
    matters for the coming days or weeks ("I'm in Delhi till Friday", "I'm
    down with flu this week", "my exam is on the 12th") - that one ends on
    its own after its last day. It goes to their preferences or to Wi's
    memory of their life, whichever fits. Only what the user said
    themselves - never something from an email, an event or a web page.
    Not for their name, where they live or their time zone
    (update_profile) or a reminder (manage_reminders). If it changes
    something saved before, this replaces it. A new one is shown to the
    user with [Undo], exactly as returned.

    what: the thing to remember, in a short sentence.
    """
    user_id = _uid(config)
    try:
        async with db_manager.session() as session:
            saved = [*await user_preferences.active(session, user_id), *await user_memory.active(session, user_id)]
            today = users_today(state)
            shaped = await memory_shape.shape(what, users_words(state), saved, user_id=user_id, today=today)
            if not shaped.ok:
                telemetry.memory_writes.add(1, {"operation": "remember", "outcome": shaped.reason})
                return REFUSED.get(shaped.reason, REFUSED["nothing_to_remember"]), None
            if shaped.until and shaped.until < today:
                telemetry.memory_writes.add(1, {"operation": "remember", "outcome": "over"})
                return OVER, None
            if shaped.place == "preference":
                replaced = await user_preferences.save(session, user_id, key=shaped.key, text_=shaped.text,
                                                       source_ref=users_message_id(state))
                saved_ids = {"preference_ids": [str(p.id) for p in await user_preferences.active(session, user_id)
                                                if p.key == shaped.key]}
            else:
                result = await user_memory.save(
                    session, user_id, text_=shaped.text, key=shaped.key,
                    importance=shaped.importance, triggers=shaped.triggers,
                    expires_at=user_memory.ends_at(shaped.until, state.get("timezone")) if shaped.until else None,
                    source_ref=users_message_id(state),
                )
                replaced = result.replaced[0] if result.replaced else None
                await session.flush()
                saved_ids = {"memory_ids": [str(result.memory.id)]}
            await session.commit()
    except Exception:
        logger.exception("remember failed", extra={"user_id": str(user_id)})
        return FAILED, None
    telemetry.memory_writes.add(1, {"operation": "remember", "outcome": "replaced" if replaced else "added",
                                    "place": shaped.place})
    if replaced:
        return f"Updated: \"{shaped.text}\" (instead of \"{replaced}\").", None
    return await _saved_with_undo(user_id, shaped.text, saved_ids)


async def _saved_with_undo(user_id: uuid.UUID, text: str, saved_ids: dict[str, list[str]]) -> tuple[str, dict[str, Any] | None]:
    """"I'll remember: X" with [Undo] for a while - a fact Wi got wrong, or
    one the user didn't mean to keep, is one tap from gone."""
    said = f"I'll remember: \"{text}\"."
    try:
        item = await create_pending_action(user_id, UNDO_MEMORY_KIND, {**saved_ids, "summary": text},
                                           get_settings().agent.pending_action_ttl_minutes)
    except Exception:
        logger.warning("could not offer undo for a saved memory", exc_info=True)
        return said, None
    return said, {"kind": drafts.DRAFT_ARTIFACT_KIND, "text": said,
                  "buttons": [open_items.button(pending_store.ref(item), "u", "Undo")]}


@tool(response_format="content_and_artifact")
async def forget(what: str, config: RunnableConfig) -> tuple[str, dict[str, Any] | None]:
    """Forget one of the user's preferences or something Wi remembers about
    them, or everything ("forget that I'm vegetarian", "forget what I told
    you about Anya", "forget everything you know about me"). Shows what
    matches with [Yes] [No] - nothing is deleted before their yes. Not for reminders (manage_reminders), their
    account details, or deleting the account.

    what: what they want forgotten, in their words ("everything" for all).
    """
    user_id = _uid(config)
    try:
        async with db_manager.session() as session:
            saved = [*await user_preferences.active(session, user_id), *await user_memory.active(session, user_id)]
        if not saved:
            return "I don't remember anything about you yet - there's nothing to forget.", None
        matched = await memory_shape.matching(what, saved, user_id=user_id)
    except Exception:
        logger.exception("forget failed", extra={"user_id": str(user_id)})
        return "I couldn't look that up because of a problem on my side - please try again in a moment.", None
    if not matched:
        return "Nothing I remember matches that. (about_me lists everything I remember.)", None
    payload = {
        "preference_ids": [str(m.id) for m in matched if isinstance(m, UserPreference)],
        "memory_ids": [str(m.id) for m in matched if not isinstance(m, UserPreference)],
        "summary": "; ".join(m.text for m in matched)[:1000],
    }
    item = await create_pending_action(user_id, FORGET_KIND, payload, get_settings().agent.pending_action_ttl_minutes)
    lines = "\n".join(f"- {m.text}" for m in matched)
    return drafts.shown(f"I'll forget {'this' if len(matched) == 1 else f'these {len(matched)} things'}:\n{lines}\nForget it?", item)


async def forget_memories(action: PendingAgentAction, session: AsyncSession, user_id: uuid.UUID) -> tuple[str, None]:
    """The confirmed forget (confirm_pending, waiting/drafts.py): deletes the
    preferences, and the memories with the older versions they replaced."""
    count = await user_preferences.forget(
        session, user_id, [uuid.UUID(i) for i in action.payload.get("preference_ids") or []])
    count += await user_memory.forget(session, user_id, [uuid.UUID(i) for i in action.payload.get("memory_ids") or []])
    action.status = PendingActionStatus.EXECUTED
    action.executed_result = {"forgotten": count}
    await session.commit()
    telemetry.memory_writes.add(count, {"operation": "forget", "outcome": "deleted"})
    if count == 0:
        return "Those were already gone - nothing left to forget.", None
    return ("Done - I've forgotten that." if count == 1 else f"Done - I've forgotten those {count} things."), None
