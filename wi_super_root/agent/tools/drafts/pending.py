"""Drafts waiting for a yes or no - not a tool itself.

Every write Wi makes for the user (send an email, create/change/delete an
event, answer an invite, place a food order, forget a memory) is first saved here as a
pending action: the draft tool shows it, and nothing happens until the
user says yes. The agent's two tools for that answer are confirm_pending /
cancel_pending (tools.py); they act on whatever is actually waiting, so the
agent never has to pick the right one of a dozen confirm/cancel tools.

Reminder questions (wi_nudges: "cancel this one or all future?", time
zone, consent) sit in the same table so one bare "yes" can never be
applied to the wrong pending thing, but they are answered with
manage_reminders, not confirm_pending.

When more than one kind is waiting at once, Wi never guesses: it asks
which one. A draft past its expiry (PENDING_ACTION_TTL_MINUTES) stops
counting the moment it expires, with no sweep job needed.
"""
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import PendingActionStatus, PendingAgentAction
from wi_common.db.session import db_manager

AMBIGUOUS = "AMBIGUOUS"

# Reminder (wi_nudges) questions parked while the user answers - a cancel
# confirmation, "this one or all future?", and the first-use steps (time
# zone, consent, "which day?"). They sit in the same table and take part
# in the same typed-"yes" arbitration as email and calendar drafts, so one
# bare "yes" can never be applied to the wrong pending thing. Each carries
# a human-readable payload["summary"], so nothing here needs to know its
# payload shape.
NUDGE_KINDS = ("nudge_cancel", "nudge_modify_series", "nudge_pending_create")

_KIND_LABELS = {
    "send_email": "email draft",
    "create_event": "calendar event draft",
    "update_event": "calendar event change",
    "delete_event": "calendar event deletion",
    "respond_event": "invite reply",
    "place_food_order": "food order",
    "forget_memory": "request to forget",
    **{kind: "reminder question" for kind in NUDGE_KINDS},
}

# Every write kind confirm_pending / cancel_pending act on.
WRITE_KINDS = (
    "send_email", "create_event", "update_event", "delete_event", "respond_event", "place_food_order", "forget_memory",
)


def nudge_kinds_in_play() -> tuple[str, ...]:
    """Reminder questions take part in the arbitration only when the Nudges
    plumbing is on - off, the email/calendar confirm queries are exactly what
    they were before reminders existed."""
    return NUDGE_KINDS if get_data_access_settings().feature_flags.nudges_plumbing_enabled else ()


def pending_kinds() -> list[str]:
    """Every kind that takes part in the arbitration right now."""
    return [*WRITE_KINDS, *nudge_kinds_in_play()]


def label_for(kind: str, default: str = "pending item") -> str:
    return _KIND_LABELS.get(kind, default)


def _resolve_pending(
    actions: Sequence[PendingAgentAction], now: datetime,
) -> tuple[PendingAgentAction | None, bool]:
    """The actual decision logic, pulled out of find_pending_action as its
    own pure function (no DB access) so it's unit-testable without a
    database - see wi_super_root/tests/test_pending_actions.py.

    `actions` is every PENDING row of the kinds in play for this user,
    newest-first (find_pending_action's own query already filters
    to that). The expiry check happens HERE, in Python, rather than in
    the SQL WHERE clause it used to live in - confirmed live as a real,
    permanently-stuck bug otherwise: status only ever flips to EXPIRED
    lazily, the one time a row is fetched AS the target of confirm_pending. A row that's never fetched
    that way again (e.g. an old email draft nobody ever replied to)
    would stay PENDING forever and keep counting toward "more than one
    kind is pending", permanently blocking every future confirm of a
    DIFFERENT kind with a false AMBIGUOUS - the account never recovers
    without someone manually clearing it. Filtering by expiry means a
    truly stale row stops counting the moment it's past its TTL, with no
    separate sweep job needed to flip its status first.

    Returns (action, is_ambiguous). action is None with is_ambiguous
    False when nothing live is pending at all. is_ambiguous is True
    (action is then the most recent live one, a reasonable default to
    mention, not to act on) when more than one kind has a live pending
    action right now.
    """
    live = [a for a in actions if a.expires_at >= now]
    if not live:
        return None, False

    distinct_kinds = {a.kind for a in live}
    if len(distinct_kinds) > 1:
        return live[0], True

    # Exactly one kind present - the most recent action of that kind.
    return live[0], False


async def find_pending_action(
    session: AsyncSession, user_id: uuid.UUID, kinds: Sequence[str] | None = None,
) -> tuple[PendingAgentAction | None, bool]:
    """Returns (action, is_ambiguous) - see _resolve_pending for the
    actual decision. Status filtering happens here in SQL (cheap, index-
    backed); expiry filtering happens in _resolve_pending (see its own
    docstring for why).
    """
    result = await session.execute(
        select(PendingAgentAction).where(
            PendingAgentAction.user_id == user_id,
            PendingAgentAction.kind.in_(list(kinds) if kinds is not None else pending_kinds()),
            PendingAgentAction.status == PendingActionStatus.PENDING,
        ).order_by(PendingAgentAction.created_at.desc())
    )
    return _resolve_pending(result.scalars().all(), datetime.now(UTC))


async def create_pending_action(user_id: uuid.UUID, kind: str, payload: dict[str, Any], ttl_minutes: int) -> None:
    """Saves a freshly drafted write action awaiting the user's yes -
    every draft tool calls this with its own `kind` and `payload`."""
    async with db_manager.session() as session:
        session.add(PendingAgentAction(
            user_id=user_id,
            kind=kind,
            payload=payload,
            status=PendingActionStatus.PENDING,
            expires_at=datetime.now(UTC) + timedelta(minutes=ttl_minutes),
        ))
        await session.commit()


async def resolve_pending(session: AsyncSession, user_id: uuid.UUID, verb: str, check_expiry: bool) -> PendingAgentAction | str:
    """For confirm_pending / cancel_pending: the one draft to act on, or the
    message (a str) to return instead without doing anything.

    check_expiry is False for cancel (cancelling an expired draft is
    harmless) and True for confirm (acting on one would try the real
    Gmail/Calendar/Swiggy write).
    """
    action, ambiguous = await find_pending_action(session, user_id)
    if ambiguous:
        labels = await _live_labels(session, user_id, pending_kinds())
        return f"You have more than one pending item right now - say which one ({labels}) to {verb}."
    if action is None:
        return f"There's nothing waiting for a yes or no right now - nothing to {verb}."
    if action.kind in NUDGE_KINDS:
        return ("What's waiting is a reminder question - answer it with manage_reminders "
                "(confirm for yes, decline for no), not confirm_pending/cancel_pending.")
    if check_expiry and action.expires_at < datetime.now(UTC):
        action.status = PendingActionStatus.EXPIRED
        await session.commit()
        return "That draft has expired - ask me to draft it again."
    return action


async def _live_labels(session: AsyncSession, user_id: uuid.UUID, kinds: list[str]) -> str:
    """"the calendar event draft or the reminder question" - the labels of
    what is actually pending, for the ambiguity message."""
    result = await session.execute(
        select(PendingAgentAction).where(
            PendingAgentAction.user_id == user_id,
            PendingAgentAction.kind.in_(kinds),
            PendingAgentAction.status == PendingActionStatus.PENDING,
        )
    )
    now = datetime.now(UTC)
    labels = sorted({label_for(a.kind) for a in result.scalars().all() if a.expires_at >= now})
    return " or ".join(f"the {label}" for label in labels)


def _describe(action: PendingAgentAction) -> str:
    if action.kind in NUDGE_KINDS:
        return f"a reminder question - {action.payload.get('summary', 'waiting for an answer')}"
    if action.kind == "send_email":
        p = action.payload
        if p.get("thread_id"):
            return f"a reply to {p.get('replying_to', p['to'])}, sent to {p['to']}"
        return f"an email to {p['to']} with subject '{p['subject']}'"
    p = action.payload
    if action.kind == "respond_event":
        word = {"accepted": "accept", "declined": "decline", "tentative": "reply maybe to"}.get(str(p.get("response")), "answer")
        return f"to {word} the invite '{p['summary']}' at {p['start_iso']}"
    if action.kind == "forget_memory":
        return f"to forget what Wi remembers: {p.get('summary', 'some memories')}"
    if action.kind == "place_food_order":
        return f"a food order from {p.get('restaurant_name', 'the restaurant')} totalling {p.get('to_pay', 'an unknown amount')}"
    return f"a calendar event '{p['summary']}' from {p['start_iso']} to {p['end_iso']}"


async def describe_single_pending_action(user_id: uuid.UUID) -> str | None:
    """A short description of the one thing waiting for this user, for
    the reply classifier (confirm.py), run before the agent so it knows
    what "yes"/"book it" would agree to. None when nothing is waiting, or
    when more than one kind is (resolve_pending asks which one then)."""
    async with db_manager.session() as session:
        action, ambiguous = await find_pending_action(session, user_id)
    if action is None or ambiguous:
        return None
    return _describe(action)
