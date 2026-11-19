"""Shared pending-action lifecycle for email_tool.py/calendar_tool.py's
draft/confirm/cancel tools - not a tool itself.

Each tool's own kind is tried first (the common, correct case when the
LLM had enough context to pick the right tool). The cross-domain
fallback exists for the case confirmed live via wi_super_root/agent/
evals.py: the agent has no conversation memory between separate
WhatsApp messages (each is a fresh, stateless graph invocation), so a
bare "cancel it"/"yes" with no domain word in it gives the model nothing
to disambiguate with if it guesses the wrong tool. Rather than failing
the user's real intent just because the tool NAME didn't match, fall
back to whatever's actually pending - but only when that's unambiguous
(exactly one kind has something pending across the whole account). If
more than one kind has something pending at once, guessing which one
the user meant would be a real mistake, not a safe recovery - that case
asks the user to say which one instead.

create_pending_action/resolve_pending factor out the boilerplate that
was previously duplicated near-verbatim across email_tool.py's and
calendar_tool.py's draft/confirm/cancel tools (4 call sites each for
the confirm/cancel decision tree) - only the human-facing labels differ
between domains now, not the logic.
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
    **{kind: "reminder question" for kind in NUDGE_KINDS},
}

# Every write kind that takes part in the shared draft/confirm/cancel
# arbitration - see other_write_kinds below.
WRITE_KINDS = ("send_email", "create_event", "update_event", "delete_event", "respond_event", "place_food_order")


def other_write_kinds(own_kind: str) -> list[str]:
    """Every write kind except `own_kind`, for the `other_kinds` argument
    to resolve_pending/find_pending_action - the cross-domain fallback set
    so a bare "yes"/"cancel it" can find whatever's actually pending
    regardless of which of the four tools it belongs to (see this
    module's own docstring on why that fallback exists)."""
    return [kind for kind in WRITE_KINDS if kind != own_kind]


def nudge_kinds_in_play() -> tuple[str, ...]:
    """Reminder questions take part in the arbitration only when the Nudges
    plumbing is on - off, the email/calendar confirm queries are exactly what
    they were before reminders existed."""
    return NUDGE_KINDS if get_data_access_settings().feature_flags.nudges_plumbing_enabled else ()


def label_for(kind: str, default: str = "pending item") -> str:
    return _KIND_LABELS.get(kind, default)


def _resolve_pending(
    actions: Sequence[PendingAgentAction], now: datetime,
) -> tuple[PendingAgentAction | None, bool]:
    """The actual decision logic, pulled out of find_pending_action as its
    own pure function (no DB access) so it's unit-testable without a
    database - see wi_super_root/tests/test_pending_actions.py.

    `actions` is every PENDING row across own_kind + other_kinds for this
    user, newest-first (find_pending_action's own query already filters
    to that). The expiry check happens HERE, in Python, rather than in
    the SQL WHERE clause it used to live in - confirmed live as a real,
    permanently-stuck bug otherwise: status only ever flips to EXPIRED
    lazily, the one time a row is fetched AS the single target action in
    confirm_send_email/confirm_create_event. A row that's never fetched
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

    # Exactly one kind present (own_kind or one of other_kinds) - the most
    # recent action of that kind, same "latest wins" behavior as before
    # this fallback existed.
    return live[0], False


async def find_pending_action(
    session: AsyncSession, user_id: uuid.UUID, own_kind: str, other_kinds: list[str],
) -> tuple[PendingAgentAction | None, bool]:
    """Returns (action, is_ambiguous) - see _resolve_pending for the
    actual decision. Status filtering happens here in SQL (cheap, index-
    backed); expiry filtering happens in _resolve_pending (see its own
    docstring for why).
    """
    result = await session.execute(
        select(PendingAgentAction).where(
            PendingAgentAction.user_id == user_id,
            PendingAgentAction.kind.in_([own_kind, *other_kinds]),
            PendingAgentAction.status == PendingActionStatus.PENDING,
        ).order_by(PendingAgentAction.created_at.desc())
    )
    return _resolve_pending(result.scalars().all(), datetime.now(UTC))


async def create_pending_action(user_id: uuid.UUID, kind: str, payload: dict[str, Any], ttl_minutes: int) -> None:
    """Persists a freshly-drafted write action awaiting confirmation -
    shared by draft_send_email/draft_create_event, which differ only in
    `kind`/`payload`.
    """
    async with db_manager.session() as session:
        session.add(PendingAgentAction(
            user_id=user_id,
            kind=kind,
            payload=payload,
            status=PendingActionStatus.PENDING,
            expires_at=datetime.now(UTC) + timedelta(minutes=ttl_minutes),
        ))
        await session.commit()


async def resolve_pending(  # noqa: PLR0913 - shared by 12 confirm/cancel tools; tests call and stub this exact signature
    session: AsyncSession, user_id: uuid.UUID, own_kind: str, other_kinds: list[str],
    own_label: str, other_label: str, verb: str, check_expiry: bool,
) -> PendingAgentAction | str:
    """The ambiguous/missing/wrong-kind/expired decision tree shared by
    all four confirm/cancel tools (email_tool.py/calendar_tool.py) - only
    the labels and verb ("confirm"/"cancel") differ between call sites.

    Returns the action when it is valid and the caller should act on it,
    or the message (a str) to return instead without doing anything. check_expiry is
    False for cancel (cancelling an already-expired draft is harmless and
    was never gated on expiry) and True for confirm (acting on an expired
    draft would actually try the real Gmail/Calendar write).
    """
    # Reminder questions take part in the arbitration too (see NUDGE_KINDS).
    other_kinds = list(dict.fromkeys([*other_kinds, *nudge_kinds_in_play()]))
    action, ambiguous = await find_pending_action(session, user_id, own_kind, other_kinds)
    if ambiguous:
        labels = await _live_labels(session, user_id, [own_kind, *other_kinds])
        return f"You have more than one pending item right now - say which one ({labels}) to {verb}."
    if action is None:
        return f"There's no pending draft {own_label} to {verb}."
    if action.kind != own_kind:
        return f"There's no pending draft {own_label} to {verb} - did you mean to {verb} the pending {label_for(action.kind, other_label)} instead?"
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
    if action.kind == "place_food_order":
        return f"a food order from {p.get('restaurant_name', 'the restaurant')} totalling {p.get('to_pay', 'an unknown amount')}"
    return f"a calendar event '{p['summary']}' from {p['start_iso']} to {p['end_iso']}"


async def describe_single_pending_action(user_id: uuid.UUID) -> str | None:
    """A short, human-readable description of the one thing currently
    pending for this user - used as context for the confirmation
    classifier (_confirmation_classifier.py), run once per turn BEFORE
    the main agent call so the classifier knows what "yes"/"book it"/etc
    would actually be agreeing to. Returns None when nothing is pending,
    or when more than one kind is pending at once (same ambiguous case
    find_pending_action already handles by asking the user to clarify -
    not this classifier's job to guess between them).
    """
    async with db_manager.session() as session:
        action, ambiguous = await find_pending_action(
            session, user_id, "send_email", [*other_write_kinds("send_email"), *nudge_kinds_in_play()],
        )
    if action is None or ambiguous:
        return None
    return _describe(action)
