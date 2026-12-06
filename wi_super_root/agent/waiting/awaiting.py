"""A tool asking for details it needs before it can act - kept waiting like
a draft, so the request isn't lost if the user says something else first.

Each tool keeps its own rules next to it (google/clarify.py for email and
calendar, food/clarify.py for Swiggy; answers/clarify/ for questions;
reminders ask inside wi_nudges): which details it can't act without, and
how to ask for them. This file is the shared part:

1. ask(): the tool's question goes to the user exactly as written, and an
   "awaiting_details" item is saved (pending_agent_actions, like a draft),
   with what the user asked for and what Wi asked.
2. The waiting-answer step (confirm.py) sees it with the drafts: a message
   giving any of the details answers it (pending.DETAILS_ANSWER) - even
   after something else in between - and the agent gets a DETAILS note
   naming the request to carry on; "never mind" drops it; anything else
   leaves it waiting until it expires (AGENT_PENDING_ACTION_TTL_MINUTES).
3. When the agent calls the tool again, the tool fills its empty fields
   from what was already given (recall) and, once it drafts, finishes the
   waiting request (done).

Live 2026-12-04: "Send an email to my landlord" -> "What should it say?" ->
an unrelated question -> the email request was gone.
"""
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import HumanMessage

from wi_common.db.models import PendingActionStatus
from wi_common.db.session import db_manager
from wi_super_root.agent.memory.chat import window as memory_context
from wi_super_root.agent.waiting import open_items
from wi_super_root.agent.waiting import store as pending
from wi_super_root.agent.waiting.store import AWAITING_KIND, create_pending_action
from wi_super_root.config import get_settings

TOOL_QUESTION_KIND = "tool_question"   # the verbatim artifact a tool's question goes out as


@dataclass(frozen=True)
class Detail:
    key: str
    ask: str


def missing(details: Sequence[Detail], given: dict[str, str]) -> list[Detail]:
    """The details a tool can't act without that the call left empty."""
    return [d for d in details if not str(given.get(d.key) or "").strip()]


def question(action: str, needed: Sequence[Detail]) -> str:
    if len(needed) == 1:
        return needed[0].ask
    lines = "\n".join(f"{i}. {d.ask}" for i, d in enumerate(needed, 1))
    return f"For {action}, I need:\n{lines}"


USER_TURNS = 3


def _normalize(text: str) -> str:
    return " ".join(text.split()).strip().strip(".,!?;:\"'").lower()


def said_by_user(quote: str, state: dict[str, Any]) -> bool:
    """The words really appear in the user's own recent messages - so a
    detail the model made up (an email's content, a time) never counts as
    given (live, it drafted an email nobody had said anything about)."""
    q = _normalize(quote)
    if len(q) < 2:
        return False
    recent = memory_context.recent_exchanges(state.get("messages") or [], USER_TURNS, users_only=True)
    # A button tap ("Just suggest") is never content: live, the agent quoted it
    # as an email's body.
    from wi_super_root.agent.tools.answers.plan import TAP_MESSAGES   # noqa: PLC0415 - agent.tools imports this module
    taps = frozenset(TAP_MESSAGES.values())
    words = [e.text for e in recent if e.text.strip() not in taps]
    return q in _normalize(" ".join(words))


def _latest_user_words(messages: Sequence[Any]) -> str:
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            return memory_context.user_text(message.content)
    return ""


async def ask(  # noqa: PLR0913 - the waiting request's parts
    user_id: Any, tool: str, action: str, needed: Sequence[Detail], state: dict[str, Any],
    known: dict[str, str] | None = None,
) -> tuple[str, dict[str, Any]]:
    """The question, sent as it is, and the request kept waiting for the
    answer - with what is already known, so it isn't asked again (live, the
    recipient given at the start was lost by the time the content came)."""
    text = question(action, needed)
    await open_items.park_older(user_id, AWAITING_KIND)
    await create_pending_action(user_id, AWAITING_KIND, {
        "tool": tool, "action": action, "question": text,
        "request": _latest_user_words(state.get("messages") or [])[:500],
        "needs": [d.key for d in needed],
        "known": {key: value for key, value in (known or {}).items() if str(value or "").strip()},
    }, open_items.ttl_for(AWAITING_KIND))
    return text, {"kind": TOOL_QUESTION_KIND, "text": text}


async def recall(user_id: Any, tool: str) -> dict[str, str]:
    """What the user already gave for this tool's request that is still
    waiting - the tool fills its empty fields from it, so nothing is asked
    twice (live, the recipient was lost by the time the content came)."""
    async with db_manager.session() as session:
        for row in await pending.live_items(session, user_id):
            payload = row.payload or {}
            if row.kind == AWAITING_KIND and payload.get("tool") == tool:
                return {str(k): str(v) for k, v in (payload.get("known") or {}).items()}
    return {}


async def done(user_id: Any, tool: str) -> None:
    """The tool acted: its waiting request is finished."""
    async with db_manager.session() as session:
        for row in await pending.live_items(session, user_id):
            if row.kind == AWAITING_KIND and (row.payload or {}).get("tool") == tool:
                row.status = PendingActionStatus.EXECUTED
        await session.commit()
