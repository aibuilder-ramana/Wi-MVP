"""Everything waiting for the user's answer - not a tool itself. The one
place Wi decides what a "yes", a "no" or a "the second one" applies to.

Every change Wi makes for the user is first saved as a pending action
(pending_agent_actions) and shown to them; nothing happens until they
answer:
    drafts         send an email or reply, create/change/delete an event,
                   answer an invite, place a food order, forget a memory
    reminder       wi_nudges: "cancel it?", "this one or all future?",
    questions      "the 5th or the 12th?", "turn reminders on?", a
                   suggested reminder from an email deadline
    details        a tool asking for what it can't act without ("What
                   should the email say?" - clarify/missing_details.py)
    questions      clarifying questions before an answer, and the plan
                   offer after one (waiting/open_items.py)
All of them are "open items": one list, so a reply is matched against
everything Wi is waiting on, and a button carries its item's id.

How an answer is found (one path for all of them):
1. live_items: every unexpired item, newest first.
2. confirm.decide (before the agent, graph.ainvoke_agent): one small model
   call sees the items, what each answer means, the last turns and the
   message, and picks the item and the answer - or says it is unrelated,
   or that it can't tell which item.
3. confirm_pending / cancel_pending (tools.py) carry it out: a draft by its
   domain's executor, a reminder question by wi_nudges.

An item past its expiry stops counting the moment it expires (filtered
here, no sweep job needed).
"""
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_common.db.session import db_manager
from wi_super_root import telemetry
from wi_super_root.agent.memory.chat import threads

# Reminder (wi_nudges) questions. A question waiting for a typed time zone
# isn't a yes/no: manage_reminders takes that answer.
NUDGE_KINDS = ("nudge_cancel", "nudge_modify_series", "nudge_pending_create", "nudge_deadline_suggestion")

# A tool waiting for details it asked for (clarify/missing_details.py): answered by
# giving them ("d"), or dropped ("n").
AWAITING_KIND = "awaiting_details"
DETAILS_ANSWER = "g"   # its own code: "d" already means "show details" for a suggested reminder
# Clarifying questions before an answer, and the plan offer after one (open_items.py).
CLARIFY_KIND = "clarify_questions"
PLAN_OFFER_KIND = "plan_offer"
JUST_SUGGEST_ANSWER = "s"
MAKE_PLAN_ANSWER = "m"
# "Is this your answer to that, or something new?" - the router couldn't tell (reply/handle.py).
REPLY_CHECK_KIND = "reply_check"
FOR_THAT_ANSWER, NEW_THING_ANSWER = "a", "w"
# "Which of these is it about, or something new?" with one button (or list row) per
# waiting item, and [Something new] (reply/handle.py). WhatsApp lists take 10 rows:
# nine items and "Something new".
REPLY_PICK_KIND = "reply_pick"
PICK_CODES = ("pa", "pb", "pc", "pd", "pe", "pf", "pg", "ph", "pi")
# A likely answer offered as a button on a question (clarifying questions, a tool's missing details).
OPTION_CODES = ("oa", "ob", "oc")
QUESTION_KINDS = (AWAITING_KIND, CLARIFY_KIND, PLAN_OFFER_KIND, REPLY_CHECK_KIND, REPLY_PICK_KIND)

# Every draft kind confirm_pending / cancel_pending carry out themselves.
WRITE_KINDS = (
    "send_email", "create_event", "update_event", "delete_event", "respond_event", "place_food_order", "forget_memory",
)

# An event added at once (a hold, no attendees): waiting only for [Undo].
UNDO_EVENT_KIND = "undo_event"
# A memory just saved ("I'll remember: X"): waiting only for [Undo].
UNDO_MEMORY_KIND = "undo_memory"
UNDO_KINDS = (UNDO_EVENT_KIND, UNDO_MEMORY_KIND)

_LABELS = {
    "send_email": "email draft",
    "create_event": "calendar event draft",
    "update_event": "calendar event change",
    "delete_event": "calendar event deletion",
    "respond_event": "invite reply",
    "place_food_order": "food order",
    "forget_memory": "request to forget",
    UNDO_EVENT_KIND: "event just added",
    UNDO_MEMORY_KIND: "memory just saved",
    "nudge_deadline_suggestion": "suggested reminder",
    AWAITING_KIND: "request waiting for details",
    CLARIFY_KIND: "clarifying questions",
    PLAN_OFFER_KIND: "plan offer",
}

YES_NO = (("y", "yes, go ahead"), ("n", "no, drop it"))


def label_for(kind: str) -> str:
    return _LABELS.get(kind, "reminder question" if kind in NUDGE_KINDS else "pending item")


def kinds_in_play() -> tuple[str, ...]:
    """Reminder questions count only when the Nudges plumbing is on."""
    plumbing = get_data_access_settings().feature_flags.nudges_plumbing_enabled
    kinds = (*WRITE_KINDS, *UNDO_KINDS, *QUESTION_KINDS)
    return (*kinds, *NUDGE_KINDS) if plumbing else kinds


def ref(action: PendingAgentAction) -> str:
    """The short id an item is named by in notes and tool calls."""
    return str(action.id).replace("-", "")[:8]


# What a reply to each of Wi's own questions can be.
_QUESTION_ANSWERS: dict[str, tuple[tuple[str, str], ...]] = {
    AWAITING_KIND: ((DETAILS_ANSWER, "gives any of the details Wi asked for (free text)"),
                    ("n", "never mind, drop the request")),
    CLARIFY_KIND: ((DETAILS_ANSWER, "answers any of the questions (free text)"),
                   (JUST_SUGGEST_ANSWER, "just suggest / you decide / go ahead without answering"), ("n", "never mind")),
    PLAN_OFFER_KIND: ((MAKE_PLAN_ANSWER, "yes, make it a plan Wi tracks"), ("n", "no thanks")),
    REPLY_CHECK_KIND: ((FOR_THAT_ANSWER, "yes, their earlier message was the answer to that"),
                       (NEW_THING_ANSWER, "no, it was something new")),
    REPLY_PICK_KIND: (*((code, f"item {n} of the ones Wi listed") for n, code in enumerate(PICK_CODES, 1)),
                      (NEW_THING_ANSWER, "none of them - it was something new")),
}


def _queued_email_answers(action: PendingAgentAction) -> tuple[tuple[str, str], ...] | None:
    """A sent-but-undoable email (waiting/undo_send.py) takes only Undo."""
    if action.kind == "send_email" and (action.payload or {}).get("send_at"):
        return (("u", "undo - don't send it after all (it's about to go)"),)
    if action.kind == UNDO_EVENT_KIND:
        return (("u", "undo - remove the event that was just added"),)
    if action.kind == UNDO_MEMORY_KIND:
        return (("u", "undo - don't remember that after all"),)
    return None


def _describe_undoable(kind: str, p: dict[str, Any]) -> str:
    if kind == UNDO_EVENT_KIND:
        return f"the event '{p.get('summary')}' just added at {p.get('start_iso')} (it can still be undone)"
    return f"what Wi just saved to remember: \"{p.get('summary')}\" (it can still be undone)"


def _describe_email(p: dict[str, Any]) -> str:
    if p.get("send_at"):
        return f"the email to {p.get('to')} with subject '{p.get('subject')}', sending in a moment (it can still be undone)"
    if p.get("thread_id"):
        return f"a reply to {p.get('replying_to', p.get('to'))}, sent to {p.get('to')}"
    return f"an email to {p.get('to')} with subject '{p.get('subject')}'"


def answers_for(action: PendingAgentAction) -> tuple[tuple[str, str], ...]:
    """What each possible answer means for this item. () when it isn't
    waiting for a choice (a reminder question that needs a time zone and
    has no zones to offer: the user types their city)."""
    payload = action.payload or {}
    if action.kind in _QUESTION_ANSWERS:
        return _QUESTION_ANSWERS[action.kind]
    if (queued := _queued_email_answers(action)) is not None:
        return queued
    if action.kind == "nudge_deadline_suggestion":
        return (("y", "yes, set the reminder"), ("n", "no, skip it"), ("d", "show the details first - why Wi suggested it, which email it came from"),
                ("s", "don't suggest this again"), ("1", "the first date offered"), ("2", "the second date offered"))
    if action.kind in ("nudge_cancel", "nudge_modify_series") and (payload.get("awaiting_scope") or action.kind == "nudge_modify_series"):
        return (("1", "just this one"), ("2", "all future ones"), ("n", "never mind, keep it"))
    if action.kind == "nudge_pending_create":
        awaiting = payload.get("awaiting")
        if awaiting == "timezone":
            zones = (payload.get("extra") or {}).get("zones") or []
            return tuple((str(i + 1), f"time zone {zone}") for i, zone in enumerate(zones))
        if awaiting == "which_day":
            return (("1", "the first day offered"), ("2", "the second day offered"), ("n", "never mind"))
        if awaiting == "month_end":
            return (("y", "use the last day of shorter months"), ("n", "skip those months"))
    return YES_NO


def _describe_awaiting(p: dict[str, Any]) -> str:
    known = "; ".join(f"{key}: {value}" for key, value in (p.get("known") or {}).items())
    return f"Wi asked for details before {p.get('action', 'doing it')}: \"{p.get('question', '')}\" " \
           f"(their request: \"{p.get('request', '')}\"" + (f"; already given - {known}" if known else "") + ")"


def _describe_question(kind: str, p: dict[str, Any]) -> str:
    parked = "(parked - asked before a newer question) " if p.get("parked") else ""
    if kind == CLARIFY_KIND:
        return f"{parked}clarifying questions before answering \"{p.get('request', '')}\": {p.get('question', '')}"
    if kind == PLAN_OFFER_KIND:
        return f"the offer to turn \"{p.get('question', '')}\" into a plan Wi tracks"
    if kind == REPLY_PICK_KIND:
        return f"Wi asked which waiting item \"{p.get('message', '')}\" was for: {p.get('listed', '')}"
    if kind == REPLY_CHECK_KIND:
        return f"Wi asked whether \"{p.get('message', '')}\" was the answer to {p.get('about', 'its question')}, or something new"
    return parked + _describe_awaiting(p)


def describe(action: PendingAgentAction) -> str:
    """What the item is, for the classifier and for "which one?"."""
    p = action.payload or {}
    if action.kind in QUESTION_KINDS:
        return _describe_question(action.kind, p)
    if action.kind in NUDGE_KINDS:
        return f"{label_for(action.kind)}: {p.get('question') or p.get('summary') or 'waiting for an answer'}"
    if action.kind == "send_email":
        return _describe_email(p)
    if action.kind in UNDO_KINDS:
        return _describe_undoable(action.kind, p)
    if action.kind == "respond_event":
        word = {"accepted": "accept", "declined": "decline", "tentative": "reply maybe to"}.get(str(p.get("response")), "answer")
        return f"to {word} the invite '{p.get('summary')}' at {p.get('start_iso')}"
    if action.kind == "place_food_order":
        return f"a food order from {p.get('restaurant_name', 'the restaurant')} totalling {p.get('to_pay', 'an unknown amount')}"
    if action.kind == "forget_memory":
        return f"to forget what Wi remembers: {p.get('summary', 'some memories')}"
    if action.kind == "delete_event":
        return f"deleting the calendar event '{p.get('summary')}' at {p.get('start_iso')}"
    if action.kind == "update_event":
        return f"changing the calendar event '{p.get('summary')}' to {p.get('start_iso')} - {p.get('end_iso')}"
    return f"a calendar event '{p.get('summary')}' from {p.get('start_iso')} to {p.get('end_iso')}"


# WhatsApp and the website are separate conversations (owner, 2026-12-29): a
# question Wi asked on one is answered there only. Each item records where it
# was asked; older items without one are seen on both.
CHANNEL = "channel"


def here() -> str:
    """The channel of this turn: the website, else WhatsApp (also background jobs)."""
    return threads.WEB if threads.on_web() else threads.WHATSAPP


def asked_here(action: PendingAgentAction) -> bool:
    asked = (action.payload or {}).get(CHANNEL)
    return asked is None or asked == here()


async def live_items(session: AsyncSession, user_id: uuid.UUID) -> list[PendingAgentAction]:
    """Every unexpired item waiting for this user's answer on this channel, newest first."""
    rows = (await session.execute(
        select(PendingAgentAction).where(
            PendingAgentAction.user_id == user_id,
            PendingAgentAction.kind.in_(kinds_in_play()),
            PendingAgentAction.status == PendingActionStatus.PENDING,
        ).order_by(PendingAgentAction.created_at.desc())
    )).scalars().all()
    now = datetime.now(UTC)
    return [row for row in rows if row.expires_at >= now and answers_for(row) and asked_here(row)]


# Waiting items that timed out are still candidates for a typed reply (no time
# limit: the router reads every one), but are never acted on without asking -
# except these, which mean nothing once their time is up.
_NOT_AFTER_TIMEOUT = (REPLY_CHECK_KIND, REPLY_PICK_KIND, *UNDO_KINDS, "nudge_deadline_suggestion")


def timed_out(action: PendingAgentAction, now: datetime | None = None) -> bool:
    """Waited past its time with no answer - not done, not cancelled (the
    retention sweep marks these EXPIRED with timed_out, and keeps them for
    chat_retention_days)."""
    now = now or datetime.now(UTC)
    status, expires = getattr(action, "status", PendingActionStatus.PENDING), getattr(action, "expires_at", None)
    if status == PendingActionStatus.PENDING:
        return expires is not None and expires < now
    return status == PendingActionStatus.EXPIRED and bool((action.payload or {}).get("timed_out"))


async def candidate_items(session: AsyncSession, user_id: uuid.UUID) -> list[PendingAgentAction]:
    """Everything a typed reply could be answering, newest first: every live
    item, and every item that timed out unanswered (kept until the chat it
    was shown in is deleted). No time window - the router reads them all,
    and one that timed out is only ever answered after the user picks it
    (reply/handle.py)."""
    rows = (await session.execute(
        select(PendingAgentAction).where(
            PendingAgentAction.user_id == user_id,
            PendingAgentAction.kind.in_(kinds_in_play()),
            PendingAgentAction.status.in_((PendingActionStatus.PENDING, PendingActionStatus.EXPIRED)),
        ).order_by(PendingAgentAction.created_at.desc())
    )).scalars().all()
    now = datetime.now(UTC)
    found = []
    for row in rows:
        if not asked_here(row):
            continue
        late = timed_out(row, now)
        if row.status == PendingActionStatus.EXPIRED and not late:
            continue
        if late and (row.kind in _NOT_AFTER_TIMEOUT or (row.payload or {}).get("send_at")):
            continue
        if answers_for(row):
            found.append(row)
    return found


async def by_sent_message(session: AsyncSession, user_id: uuid.UUID, wamid: str) -> PendingAgentAction | None:
    """The item whose WhatsApp message (its buttons) has this id - what a
    swipe-reply quotes (open_items.remember_sent)."""
    return (await session.execute(
        select(PendingAgentAction).where(
            PendingAgentAction.user_id == user_id, PendingAgentAction.payload.contains({"wamids": [wamid]}),
        ).order_by(PendingAgentAction.created_at.desc()).limit(1)
    )).scalars().first()


async def any_item(session: AsyncSession, user_id: uuid.UUID, item_ref: str) -> PendingAgentAction | None:
    """The item a button named, whatever its state - live, timed out, done
    or cancelled - for a tap (open_items.find_for_tap). Typed replies only
    ever see live_items."""
    rows = (await session.execute(
        select(PendingAgentAction).where(
            PendingAgentAction.user_id == user_id, PendingAgentAction.kind.in_(kinds_in_play()),
        ).order_by(PendingAgentAction.created_at.desc())
    )).scalars().all()
    return find(rows, item_ref)


async def waiting(user_id: uuid.UUID) -> list[PendingAgentAction]:
    """live_items in its own session."""
    async with db_manager.session() as session:
        return await live_items(session, user_id)


async def candidates(user_id: uuid.UUID) -> list[PendingAgentAction]:
    """candidate_items in its own session (for graph.ainvoke_agent)."""
    async with db_manager.session() as session:
        return await candidate_items(session, user_id)


async def claim(session: AsyncSession, action: PendingAgentAction) -> PendingAgentAction | None:
    """The item, locked for this transaction (SELECT ... FOR UPDATE) and
    re-read - or None if it is no longer waiting (done, dropped, expired).
    A yes or no claims its draft first, so two at once - a double tap, a
    redelivered message, a second process during a deploy - can never both
    act: the second waits for the first to commit, then finds it done."""
    row = (await session.execute(
        select(PendingAgentAction).where(PendingAgentAction.id == action.id)
        .with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if row is None or row.status != PendingActionStatus.PENDING or row.expires_at < datetime.now(UTC):
        return None
    return row


async def supersede(user_id: uuid.UUID, item_ref: str) -> bool:
    """The draft the user changed is closed once a newer draft of the same
    kind is waiting - so the [Yes] on the old message can't send the old
    content. Untouched if the agent didn't make a new one (it asked a
    question instead, or failed). True if closed."""
    async with db_manager.session() as session:
        items = await live_items(session, user_id)
        old = find(items, item_ref)
        if old is None or not any(i.kind == old.kind and i.created_at > old.created_at for i in items):
            return False
        claimed = await claim(session, old)
        if claimed is None:
            return False
        claimed.status = PendingActionStatus.CANCELLED
        claimed.payload = {**(claimed.payload or {}), "superseded": True}
        telemetry.draft_outcome.add(1, {"kind": claimed.kind, "outcome": "superseded"})
        await session.commit()
        return True


def find(items: Sequence[PendingAgentAction], item_ref: str) -> PendingAgentAction | None:
    item_ref = (item_ref or "").strip().lower().lstrip("#")
    if not item_ref:
        return None
    return next((a for a in items if ref(a) == item_ref or str(a.id) == item_ref), None)


def which_one(items: Sequence[PendingAgentAction], verb: str) -> str:
    """Ask, never guess, when it isn't clear which item the user means."""
    lines = "\n".join(f"- {describe(a)} (item {ref(a)})" for a in items)
    return f"More than one thing is waiting - ask the user which one to {verb}:\n{lines}"


async def choose(
    session: AsyncSession, user_id: uuid.UUID, item_ref: str, verb: str,
) -> PendingAgentAction | str:
    """For confirm_pending / cancel_pending: the item to act on, or the
    message (a str) to return instead without doing anything. With no
    item named, the only waiting item is the one; with several, ask."""
    items = await live_items(session, user_id)
    if not items:
        return f"There's nothing waiting for a yes or no right now - nothing to {verb}."
    found = find(items, item_ref)
    if found is not None:
        return found
    if item_ref:
        return f"That one isn't waiting any more (it was done, dropped or has expired). {which_one(items, verb)}" \
            if len(items) > 1 else f"That one isn't waiting any more. What is waiting: {describe(items[0])}."
    if len(items) > 1:
        return which_one(items, verb)
    return items[0]


async def create_pending_action(
    user_id: uuid.UUID, kind: str, payload: dict[str, Any], ttl_minutes: int,
) -> PendingAgentAction:
    """Saves a freshly drafted write action awaiting the user's yes -
    every draft tool calls this with its own `kind` and `payload` - or an
    open question (open_items.py). Returns the saved item."""
    async with db_manager.session() as session:
        item = PendingAgentAction(
            user_id=user_id,
            kind=kind,
            payload={**payload, CHANNEL: payload.get(CHANNEL) or here()},
            status=PendingActionStatus.PENDING,
            expires_at=datetime.now(UTC) + timedelta(minutes=ttl_minutes),
        )
        session.add(item)
        await session.commit()
    return item


@dataclass(frozen=True)
class Item:
    """An item as the classifier sees it, and as Wi names it on a button."""
    ref: str
    text: str
    answers: tuple[tuple[str, str], ...]
    title: str = ""               # a short name (title)
    timed_out: bool = False       # waited past its time: answered only after the user picks it
    kind: str = ""


def _short(value: Any, size: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= size else text[:size - 1] + "…"


_AWAITING_TITLES = {"draft_send_email": "Your email", "draft_reply_email": "Your email reply",
                    "draft_create_event": "Your calendar event", "draft_update_event": "Your event change",
                    "search_food": "Your food order"}


def title(action: PendingAgentAction) -> str:  # noqa: PLR0911 - one name per kind
    """The item in a few words, for a button or list row ("Email to ravi@x.test")."""
    p, kind = action.payload or {}, action.kind
    if kind == "send_email":
        return f"Reply to {p.get('replying_to') or p.get('to')}" if p.get("thread_id") else f"Email to {p.get('to')}"
    if kind in ("create_event", "update_event", "delete_event", "respond_event", UNDO_EVENT_KIND):
        verb = {"create_event": "Event", "update_event": "Change", "delete_event": "Delete",
                "respond_event": "Invite", UNDO_EVENT_KIND: "Added"}[kind]
        return f"{verb}: {p.get('summary') or 'event'}"
    if kind == "place_food_order":
        return f"Order: {p.get('restaurant_name') or 'food'}"
    if kind == AWAITING_KIND:
        return _AWAITING_TITLES.get(str(p.get("tool") or "")) or str(p.get("action") or "Your request").capitalize()
    if kind == CLARIFY_KIND:
        return f"Q: {p.get('request') or 'your question'}"
    if kind == PLAN_OFFER_KIND:
        return f"Plan: {p.get('question') or 'your goal'}"
    if kind in NUDGE_KINDS:
        return f"Reminder: {p.get('summary') or p.get('question') or 'question'}"
    return label_for(kind).capitalize()


def as_items(actions: Sequence[PendingAgentAction]) -> list[Item]:
    now = datetime.now(UTC)
    return [Item(ref(a), describe(a), answers_for(a), title(a), timed_out(a, now), a.kind) for a in actions]
