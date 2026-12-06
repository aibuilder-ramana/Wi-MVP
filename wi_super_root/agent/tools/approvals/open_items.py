"""Open items: one list of everything Wi is waiting on the user for.

Drafts, reminder questions, a tool's missing details (awaiting.py),
clarifying questions before an answer and the plan offer after one all live
in pending_agent_actions (no new table). Each owner keeps its own questions
next to it; this is the shared part:

- open(): a new question. A newer question PARKS the older ones of the
  parkable kinds (clarifying questions, a tool's missing details); drafts
  and reminder questions are never parked.
- Buttons carry their item's id ("oi:<ref>:<code>"), so a tap goes exactly
  to the question it was on - no guessing (live 2026-12-04: a "Just suggest"
  tap on interview questions was taken as a waiting email's content).
- A typed reply is matched against every open item (confirm.py), the
  newest unparked one first.
- When nothing new was asked and an item is parked, Wi asks once:
  "... is still waiting - want to finish it?" [Finish it] [Drop it].
  Nothing is ever settled by a silent guess.
"""
import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_common.db.session import db_manager
from wi_meta import ReplyButton
from wi_super_root.agent.tools.approvals import pending
from wi_super_root.agent.tools.approvals.pending import (
    AWAITING_KIND,
    CLARIFY_KIND,
    DETAILS_ANSWER,
    JUST_SUGGEST_ANSWER,
    MAKE_PLAN_ANSWER,
    PLAN_OFFER_KIND,
)
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.tools.approvals.open_items")

TAP_PREFIX = "oi:"
RESUME, DROP = "resume", "drop"
PARKABLE = (CLARIFY_KIND, AWAITING_KIND)
TTL_MINUTES = {CLARIFY_KIND: 30, PLAN_OFFER_KIND: 24 * 60}     # others: AGENT_PENDING_ACTION_TTL_MINUTES
ANSWERED_PREFIX = "[Open item answered:"
NOT_OPEN = "That question isn't open any more - just ask me again."
DROPPED = "Okay, I've dropped it."
NO_PLAN = "No problem."
_TAP = re.compile(r"^oi:([0-9a-f]{8}):([a-z_]{1,12})$")


@dataclass(frozen=True)
class TapResult:
    """A tap: either Wi replies directly (reply), or the agent runs with a
    note in front of the words the tap stands for."""
    reply: str | None = None
    buttons: list[ReplyButton] = field(default_factory=list)
    note: str = ""
    words: str = ""


def button(ref: str, code: str, title: str) -> ReplyButton:
    return ReplyButton(id=f"{TAP_PREFIX}{ref}:{code}", title=title)


def parse_tap(text: str) -> tuple[str, str] | None:
    match = _TAP.match(text.strip())
    return (match.group(1), match.group(2)) if match else None


async def _live(user_id: uuid.UUID) -> list[PendingAgentAction]:
    async with db_manager.session() as session:
        return await pending.live_items(session, user_id)


async def park_older(user_id: uuid.UUID, kind: str) -> None:
    """A new parkable question parks the older parkable ones (not drafts or
    reminder questions)."""
    if kind not in PARKABLE:
        return
    async with db_manager.session() as session:
        for older in await pending.live_items(session, user_id):
            if older.kind in PARKABLE and not (older.payload or {}).get("parked"):
                older.payload = {**(older.payload or {}), "parked": True}
        await session.commit()


def ttl_for(kind: str) -> int:
    return TTL_MINUTES.get(kind) or get_settings().agent.pending_action_ttl_minutes


async def open_item(user_id: uuid.UUID, kind: str, payload: dict[str, Any]) -> str:
    """Saves a new question and returns its ref; a parkable question parks the
    older parkable ones first."""
    await park_older(user_id, kind)
    item = await pending.create_pending_action(user_id, kind, payload, ttl_for(kind))
    return pending.ref(item)


async def _update(user_id: uuid.UUID, ref: str, status: PendingActionStatus | None = None, **payload: Any) -> PendingAgentAction | None:
    async with db_manager.session() as session:
        item = pending.find(await pending.live_items(session, user_id), ref)
        if item is not None:
            if payload:
                item.payload = {**(item.payload or {}), **payload}
            if status is not None:
                item.status = status
            await session.commit()
        return item


async def find(user_id: uuid.UUID, ref: str) -> PendingAgentAction | None:
    return pending.find(await _live(user_id), ref)


async def close(user_id: uuid.UUID, ref: str, status: PendingActionStatus = PendingActionStatus.EXECUTED) -> None:
    await _update(user_id, ref, status=status)


def declined(item: PendingAgentAction, code: str) -> str | None:
    """Wi's whole reply when a typed answer turns down a clarifying question
    or the plan offer - code replies, the agent doesn't run. None when the
    answer goes on (see answered)."""
    if item.kind == PLAN_OFFER_KIND:
        return None if code == MAKE_PLAN_ANSWER else NO_PLAN
    return None if code in (JUST_SUGGEST_ANSWER, DETAILS_ANSWER) else DROPPED


def answered(item: PendingAgentAction, code: str, typed: str = "") -> tuple[str, str]:
    """(the note for the agent, the words the answer stands for) for an
    answered clarifying question or plan offer that goes on (declined() is
    None)."""
    p, ref = item.payload or {}, pending.ref(item)
    if item.kind == PLAN_OFFER_KIND:
        if code == MAKE_PLAN_ANSWER:
            return (f"{ANSWERED_PREFIX} {ref} plan offer for \"{p.get('question', '')}\" - they want the plan: call "
                    "get_answer with make_plan=true and that goal.]", typed or "Yes, make it a plan Wi tracks with me.")
        return (f"{ANSWERED_PREFIX} {ref} plan offer - they said no thanks.]", typed or "No thanks, I don't need a plan.")
    about = f"clarifying questions about \"{p.get('request', '')}\" (topic {p.get('topic', '')})"
    if code == JUST_SUGGEST_ANSWER:
        return (f"{ANSWERED_PREFIX} {ref} {about} - they said just suggest: call get_answer with that question; "
                "nothing more will be asked, assume what's missing and say so.]",
                typed or "Just suggest - go ahead and assume the rest.")
    if code == DETAILS_ANSWER:
        return (f"{ANSWERED_PREFIX} {ref} {about} - they are answering them: call get_answer with the complete "
                "question including their answers.]", typed)
    return f"{ANSWERED_PREFIX} {ref} {about} - they don't want to go on.]", typed


def _question_again(item: PendingAgentAction) -> TapResult:
    p, ref = item.payload or {}, pending.ref(item)
    question = str(p.get("question") or "")
    buttons = [button(ref, JUST_SUGGEST_ANSWER, "Just suggest")] if item.kind == CLARIFY_KIND else []
    return TapResult(reply=question, buttons=buttons)


async def handle_tap(user_id: uuid.UUID, ref: str, code: str) -> TapResult:
    item = pending.find(await _live(user_id), ref)
    if item is None:
        return TapResult(reply=NOT_OPEN)
    if code == RESUME and item.kind in PARKABLE:
        await _update(user_id, ref, parked=False)
        return _question_again(item)
    if code == DROP:
        await close(user_id, ref, PendingActionStatus.CANCELLED)
        return TapResult(reply=DROPPED)
    if item.kind == PLAN_OFFER_KIND and code == "n":
        await close(user_id, ref)
        return TapResult(reply=NO_PLAN)
    if item.kind in (CLARIFY_KIND, PLAN_OFFER_KIND) and code in (JUST_SUGGEST_ANSWER, MAKE_PLAN_ANSWER):
        await close(user_id, ref)
        note, words = answered(item, code)
        return TapResult(note=note, words=words)
    return TapResult(reply=NOT_OPEN)


def _waiting_line(item: PendingAgentAction) -> str:
    p = item.payload or {}
    if item.kind == CLARIFY_KIND:
        return f"Your question \"{p.get('request', '')}\" is still waiting for a few details - want to finish it?"
    return f"{str(p.get('action') or 'Your request').capitalize()} is still waiting for one more thing - want to finish it?"


async def resume_offer(user_id: uuid.UUID) -> tuple[str, list[ReplyButton]] | None:
    """The newest parked item not offered yet, as "... want to finish it?"
    with [Finish it] [Drop it] - asked once per item."""
    parked = [i for i in await _live(user_id) if i.kind in PARKABLE and (i.payload or {}).get("parked")
              and not (i.payload or {}).get("resume_offered")]
    if not parked:
        return None
    item = parked[0]                                          # newest first
    ref = pending.ref(item)
    await _update(user_id, ref, resume_offered=True)
    logger.info("open item resume offered", extra={"kind": item.kind})
    return _waiting_line(item), [button(ref, RESUME, "Finish it"), button(ref, DROP, "Drop it")]
