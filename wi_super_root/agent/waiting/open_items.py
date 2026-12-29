"""Open items: one list of everything Wi is waiting on the user for.

Drafts, reminder questions, a tool's missing details (agent/clarify/missing_details.py),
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
- Each message that carries an item's buttons has its WhatsApp id saved on
  the item (remember_sent), so a swipe-reply to that message goes exactly to
  that item too (reply/handle.for_swipe).
- Wi never offers a waiting item back after an answer ("... still waiting -
  want to finish it?" was removed, owner 2026-12-15): it stays on the waiting
  list (waiting_list: the website's "Waiting on you") until answered, dropped
  or expired. Nothing is ever settled by a silent guess.
"""
import json
import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import String, cast, func, literal, or_, update
from sqlalchemy.dialects.postgresql import JSONB

from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_common.db.session import db_manager
from wi_meta import ReplyButton
from wi_super_root import telemetry
from wi_super_root.agent.waiting import store as pending
from wi_super_root.agent.waiting.store import (
    AWAITING_KIND,
    CLARIFY_KIND,
    DETAILS_ANSWER,
    JUST_SUGGEST_ANSWER,
    MAKE_PLAN_ANSWER,
    PLAN_OFFER_KIND,
)
from wi_super_root.config import get_settings

logger = logging.getLogger("wi_super_root.agent.waiting.open_items")

TAP_PREFIX = "oi:"
RESUME, DROP = "resume", "drop"
PARKABLE = (CLARIFY_KIND, AWAITING_KIND)
TTL_MINUTES = {CLARIFY_KIND: 30, PLAN_OFFER_KIND: 24 * 60}     # others: AGENT_PENDING_ACTION_TTL_MINUTES
NOT_OPEN = "That question isn't open any more - just ask me again."
ALREADY_DONE = "That's already done."
WAS_CANCELLED = "You'd cancelled that one - just ask me again if you still want it."
NEWER_VERSION = "You changed that one - use the buttons on the newer version."
# Questions whose expiry their owner decides (wi_nudges expires a deadline
# suggestion when its deadline passes): a tap never reopens them.
NEVER_REOPENED = ("nudge_deadline_suggestion",)
DROPPED = "Okay, I've dropped it."
NO_PLAN = "No problem."
TITLE_MAX = 20
# Never offered back: Wi's own "which one?" questions, and undo windows (nothing to finish).
NOT_OFFERED = (pending.REPLY_CHECK_KIND, pending.REPLY_PICK_KIND, *pending.UNDO_KINDS)
_TAP = re.compile(r"^oi:([0-9a-f]{8}):([a-z_]{1,12})$")


def button(ref: str, code: str, title: str) -> ReplyButton:
    return ReplyButton(id=f"{TAP_PREFIX}{ref}:{code}", title=title)


def option_buttons(ref: str, options: Sequence[str]) -> list[ReplyButton]:
    """Likely answers as buttons (WhatsApp titles: 20 characters at most)."""
    return [button(ref, code, _title(option)) for code, option in zip(pending.OPTION_CODES, options, strict=False)]


def _title(text: str) -> str:
    """A WhatsApp button title (20 characters at most): shortened by whole
    words, never cut mid-word (owner, 2026-12-29: "reduce the text instead of
    cut"); a single word that is too long is the only thing cut."""
    words = str(text).split()
    title = ""
    for word in words:
        longer = f"{title} {word}".strip()
        if len(longer) > TITLE_MAX:
            break
        title = longer
    if title != " ".join(words):
        kept = title.split()
        while len(kept) > 1 and kept[-1].lower().strip(",;:-") in _DANGLING:
            kept.pop()                       # never end on "and", "of", ...
        title = " ".join(kept).rstrip(",;:-")
    return title or " ".join(words)[:TITLE_MAX]


_DANGLING = frozenset({"a", "an", "and", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with"})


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


def _timed_out(item: PendingAgentAction, now: datetime) -> bool:
    return pending.timed_out(item, now)


async def remember_sent(buttons: Sequence[Any], wamid: str | None) -> None:
    """The WhatsApp id of a message that carried items' buttons, saved on
    those items: a swipe-reply to that message quotes the id, and goes to
    the item (reply/handle.for_swipe). Best effort - a failure only means a
    swipe-reply is read like any typed reply."""
    refs = {tap[0] for b in buttons if (tap := parse_tap(str((b or {}).get("id") or "")))}
    if not refs or not wamid:
        return
    # One UPDATE appending the id in place, so a change to the item's payload
    # made at the same moment (parked, a tap) is never overwritten.
    added = func.coalesce(PendingAgentAction.payload["wamids"], cast(literal("[]"), JSONB)).op("||")(
        cast(literal(json.dumps([wamid])), JSONB))
    try:
        async with db_manager.session() as session:
            await session.execute(update(PendingAgentAction).where(
                or_(*(cast(PendingAgentAction.id, String).like(f"{r}%") for r in refs)),
                ~PendingAgentAction.payload.contains({"wamids": [wamid]}),
            ).values(payload=PendingAgentAction.payload.op("||")(func.jsonb_build_object("wamids", added))))
            await session.commit()
    except Exception:
        logger.warning("could not save which message an item was shown in", exc_info=True)


async def by_sent_message(user_id: uuid.UUID, wamid: str) -> PendingAgentAction | None:
    async with db_manager.session() as session:
        return await pending.by_sent_message(session, user_id, wamid)


async def find_for_tap(user_id: uuid.UUID, ref: str) -> tuple[PendingAgentAction | None, str]:
    """A button names its item exactly, so a tap can answer a question that
    timed out: it is made live again (for its usual time) and answered -
    timed-out items are kept inactive, not deleted. Typed replies still see
    only live items: a "yes" typed much later must not land on an old draft.
    (item, "") or (None, what to tell the user)."""
    now = datetime.now(UTC)
    async with db_manager.session() as session:
        item = await pending.any_item(session, user_id, ref)
        if item is None:
            return None, NOT_OPEN
        if item.status == PendingActionStatus.PENDING and not _timed_out(item, now):
            return item, ""
        if item.status == PendingActionStatus.EXECUTED:
            return None, ALREADY_DONE
        if item.status == PendingActionStatus.CANCELLED:
            return None, NEWER_VERSION if (item.payload or {}).get("superseded") else WAS_CANCELLED
        if not _timed_out(item, now) or item.kind in NEVER_REOPENED or not pending.answers_for(item):
            return None, NOT_OPEN
        item.status = PendingActionStatus.PENDING
        item.expires_at = now + timedelta(minutes=ttl_for(item.kind))
        item.payload = {**(item.payload or {}), "parked": False, "timed_out": False}
        await session.commit()
    telemetry.draft_outcome.add(1, {"kind": item.kind, "outcome": "reopened_by_tap"})
    return item, ""


async def close(user_id: uuid.UUID, ref: str, status: PendingActionStatus = PendingActionStatus.EXECUTED) -> None:
    await _update(user_id, ref, status=status)


async def ask_again(user_id: uuid.UUID, item: PendingAgentAction) -> tuple[str, list[ReplyButton]]:
    """[Finish it] on a parked question: it is unparked and asked again,
    with its button."""
    ref = pending.ref(item)
    await _update(user_id, ref, parked=False)
    buttons = [button(ref, JUST_SUGGEST_ANSWER, "Just suggest")] if item.kind == CLARIFY_KIND else []
    return str((item.payload or {}).get("question") or ""), buttons


# Button titles for the answer codes that have a fixed meaning (WhatsApp: at
# most 3 buttons, 20 characters each); free-text answers get no button.
_TITLES = {"y": "Yes", "n": "No", "u": "Undo", JUST_SUGGEST_ANSWER: "Just suggest", MAKE_PLAN_ANSWER: "Make it a plan",
           "1": "The first one", "2": "The second one", "d": "Details", "s": "Don't suggest"}
NOTHING_TO_REPEAT = "Nothing is waiting for your answer right now."


async def show_again(user_id: uuid.UUID, item: PendingAgentAction) -> tuple[str, list[ReplyButton]]:
    """"Show me the draft again" / "what did you ask?": the item once more,
    with its buttons - a parked question is unparked and asked again."""
    if item.kind in PARKABLE:
        return await ask_again(user_id, item)
    ref = pending.ref(item)
    codes = [code for code, _ in pending.answers_for(item) if code in _TITLES][:3]
    return f"Still waiting: {pending.describe(item)}.", [button(ref, code, _TITLES[code]) for code in codes]


@dataclass(frozen=True)
class Waiting:
    """One row of the website's "Waiting on you" list."""
    ref: str
    kind: str
    title: str
    text: str
    buttons: list[ReplyButton] = field(default_factory=list)


async def waiting_list(user_id: uuid.UUID) -> list[Waiting]:
    """Everything still waiting for the user's answer, newest first, each
    with [Finish it] [Drop it] (the same taps as any item's buttons, so the
    website needs no new answer paths). Wi's own
    "which one?" questions, undo windows and queued emails are left out."""
    rows = [i for i in await _live(user_id) if i.kind not in NOT_OFFERED and not (i.payload or {}).get("send_at")]
    return [
        Waiting(ref, item.kind, pending.title(item), pending.describe(item),
                [button(ref, RESUME, "Finish it"), button(ref, DROP, "Drop it")])
        for item in rows
        for ref in (pending.ref(item),)
    ]
