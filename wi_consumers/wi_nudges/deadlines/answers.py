"""What a yes, a no, or "details" does to a suggestion. Runs inside the
caller's transaction (a tap, or a typed reply routed by the webhook), so
accepting commits the suggestion, the private reminder, its audit event and
the pending action together - nothing is patched up afterwards.
"""
import re
import uuid
from datetime import date, datetime
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import (
    DeadlineSuggestion,
    Nudge,
    NudgeOccurrence,
    PendingActionStatus,
    PendingAgentAction,
    SuggestionDelivery,
    SuggestionStatus,
)

from .. import presentation
from .. import repository as repo
from ..commitments import store as commit_store
from ..commitments import texts as commit_texts
from ..common import reply, set_focus
from ..config import get_config
from ..schemas import NudgeContext, NudgeReply, NudgeStatus
from . import store, texts
from .plan import ReminderPlan, plan_for, zone_label

S = NudgeStatus
SS = SuggestionStatus

_YES = re.compile(r"^\W*(?:y|yes|yeah|yep|yup|sure|ok|okay|please do|do it|go ahead|sounds good|yes please)\W*$", re.I)
_NO = re.compile(r"^\W*(?:n|no|nope|nah|no thanks|no thank you|not now|don'?t|never ?mind|skip(?: it)?)\W*$", re.I)
_DETAILS = re.compile(
    r"^\W*(?:details?|more details?|why|what(?:'s| is)? (?:this|it|that)(?: about)?|what is this about"
    r"|more info|tell me more|who(?:'s| is) (?:it|this) from|show me)\W*$", re.I)


_CHOICE_1 = re.compile(r"^\W*(?:1|one|1st|first|option 1|the first(?: one)?|earlier|the earlier(?: one)?)\W*$", re.I)
_CHOICE_2 = re.compile(r"^\W*(?:2|two|2nd|second|option 2|the second(?: one)?|later|the later(?: one)?)\W*$", re.I)

_STOP = re.compile(
    r"^\W*(?:don'?t suggest (?:this )?again|do not suggest again|stop (?:suggesting|asking)(?: me)?(?: (?:about )?"
    r"(?:promises|deadlines|these|this))?|no more suggestions|don'?t suggest(?: (?:these|this))?)\W*$", re.I)
# Said at any time, not only while a question is open.
_TOGGLE_OFF = re.compile(r"^\W*stop (?:suggesting|asking(?: me)? about) (promises|deadlines)\W*$", re.I)
_TOGGLE_ON = re.compile(r"^\W*suggest (promises|deadlines) again\W*$", re.I)


def classify_toggle(text: str) -> tuple[str, str] | None:
    """("off"|"on", "commitment"|"deadline") for "stop suggesting promises" / "suggest deadlines again"."""
    for pattern, state in ((_TOGGLE_OFF, "off"), (_TOGGLE_ON, "on")):
        match = pattern.match(text or "")
        if match:
            return state, ("commitment" if match.group(1).lower() == "promises" else "deadline")
    return None


def classify_reply(text: str) -> str | None:
    """"y" | "n" | "d" | "s" for a bare typed answer to a suggestion, else None -
    anything longer is a new request and goes to the agent."""
    if _STOP.match(text or ""):
        return "s"
    if _CHOICE_1.match(text or ""):
        return "1"
    if _CHOICE_2.match(text or ""):
        return "2"
    if _YES.match(text or ""):
        return "y"
    if _NO.match(text or ""):
        return "n"
    if _DETAILS.match(text or ""):
        return "d"
    return None


def _plan_from_row(row: DeadlineSuggestion, now: datetime) -> ReminderPlan | None:
    if row.due_date is None or not row.tz:
        return None
    return plan_for(row.kind, row.due_date, now, row.tz, get_config())


def _when_text(row: DeadlineSuggestion, now: datetime) -> str:
    return presentation.format_when(row.remind_at, row.tz, now) if row.remind_at and row.tz else "then"


def _close_pending(pending: PendingAgentAction | None, status: PendingActionStatus) -> None:
    if pending is not None and pending.status == PendingActionStatus.PENDING:
        pending.status = status


def _settle_delivery(row: DeadlineSuggestion) -> None:
    """Any answer proves the question arrived, whatever the send bookkeeping
    last said (it may still be SENDING if the reply beat the worker's write)."""
    if row.delivery_state in (SuggestionDelivery.SENDING.value, SuggestionDelivery.UNKNOWN.value):
        row.delivery_state = SuggestionDelivery.SENT.value
        row.claimed_by = row.lease_until = None


async def _load_row(session: AsyncSession, pending: PendingAgentAction) -> DeadlineSuggestion | None:
    try:
        return await store.get(session, uuid.UUID(pending.payload["suggestion_id"]), for_update=True)
    except (KeyError, ValueError):
        return None


def _expire(row: DeadlineSuggestion, pending: PendingAgentAction, now: datetime, code: str) -> None:
    row.status, row.answered_at, row.last_error_code = SS.EXPIRED.value, now, code
    row.version += 1
    _close_pending(pending, PendingActionStatus.EXPIRED)


def _settled_reply(
    row: DeadlineSuggestion, answer: str, ctx: NudgeContext, pending: PendingAgentAction,
) -> NudgeReply | None:
    """The reply when the suggestion is no longer open (replaced, answered, expired), else None."""
    if row.status == SS.SUPPRESSED.value and row.suppressed_reason in ("replaced", "followed_up"):
        return reply(S.NOT_FOUND, texts.REPLACED)
    if row.status == SS.ACCEPTED.value:
        when = _when_text(row, ctx.now)
        if answer == "y":
            return reply(S.COMPLETED, f"Already set. I'll remind you {when}.", None, row.nudge_id)
        return reply(S.CONFLICT, "That one is already set - say \"cancel\" if you'd rather drop it.", None, row.nudge_id)
    if row.status == SS.DECLINED.value:
        if answer == "y":
            return reply(S.CONFLICT, "You said no to that one - if you've changed your mind, just ask me to set a reminder.")
        return reply(S.COMPLETED, texts.DECLINED)
    if row.status != SS.OPEN.value:
        return reply(S.NOT_FOUND, texts.EXPIRED)
    if row.expires_at is not None and row.expires_at <= ctx.now:
        _expire(row, pending, ctx.now, "no_reply")
        return reply(S.NOT_FOUND, texts.EXPIRED)
    return None


def _settle_choice(row: DeadlineSuggestion, answer: str, pending: PendingAgentAction) -> tuple[str, NudgeReply | None]:
    """An email whose numeric date could be read two ways was asked as "1 or 2" (see
    texts.choose_question): "1"/"2" settles the date and counts as yes. Returns the
    answer to carry on with, or a reply to stop with."""
    alt = texts.parse_alt(row.due_expression) if row.category != "commitment" else None
    if alt is None or row.due_date is None:
        return answer, None
    first, second = min(row.due_date, alt), max(row.due_date, alt)
    if answer in ("1", "2"):
        row.due_date = first if answer == "1" else second
        row.due_expression = None                    # settled
        return "y", None
    if answer == "d":
        body = texts.details_choose(row.sender_display or row.sender_domain, row.email_received_at, row.evidence, first, second)
        return answer, reply(S.NEEDS_CLARIFICATION, body, None, pending_id=pending.id)
    if answer == "y":
        return answer, reply(S.NEEDS_CLARIFICATION, texts.CHOOSE_AGAIN, None, pending_id=pending.id)
    return answer, None


def _details_reply(
    row: DeadlineSuggestion, due: date, plan: ReminderPlan, zone: str | None, pending: PendingAgentAction,
) -> NudgeReply:
    """The full details; the question stays open (the user still has to say yes or no).
    `due` is row.due_date, already checked to be set."""
    if row.category == "commitment":
        body = commit_texts.details(
            received=row.email_received_at, tz=row.tz, counterparty=row.counterparty_display, subject=row.subject,
            evidence=row.evidence, due_expression=row.due_expression, due=due, plan=plan, zone=zone,
        )
    else:
        body = texts.details(row.sender_display or row.sender_domain, row.email_received_at, row.evidence, plan, zone)
    return reply(
        S.NEEDS_CONFIRMATION, body,
        presentation.confirm_buttons(str(pending.id), "Yes, remind me", "No thanks"), pending_id=pending.id,
    )


async def _create_reminder(
    session: AsyncSession, ctx: NudgeContext, row: DeadlineSuggestion, plan: ReminderPlan,
) -> tuple[Nudge, NudgeOccurrence]:
    """The reminder for an accepted suggestion (nudge + first occurrence, audited and focused)."""
    if row.due_date is None or row.tz is None:  # _plan_from_row returned a plan only for these
        raise RuntimeError("deadline row has a plan but no due date / time zone")
    if row.category == "commitment":
        # Specific by default (the person and the date); private when the text looks like money or
        # health. None = the user's own reminder-privacy setting applies, as for any reminder they typed.
        title = commit_texts.reminder_title(row.action, row.due_date)
        privacy, source = ("private" if row.sensitive else None), "commitment_email"
    else:
        title = texts.reminder_title(row.kind, row.sender_display or row.sender_domain, row.amount_text, row.due_date)
        privacy, source = "private", "deadline_email"
    nudge = await repo.create_nudge(session, ctx.user_id, title, "todo", row.tz, None, None, privacy_mode=privacy, source=source)
    occurrence = await repo.create_occurrence(session, nudge, plan.remind_local, plan.remind_at)
    if occurrence is None:
        raise RuntimeError("create_occurrence returned no row for a new nudge")
    repo.audit(
        session, ctx.user_id, "created", "user", nudge.id, occurrence.id, None, occurrence.state,
        {"source": source, "suggestion_id": str(row.id)},
    )
    set_focus(session, ctx, occurrence)
    return nudge, occurrence


async def resolve(session: AsyncSession, ctx: NudgeContext, pending: PendingAgentAction, answer: str) -> NudgeReply:
    """`answer` is y | n | d. Safe to repeat: every state answers sensibly."""
    row = await _load_row(session, pending)
    if row is None or row.user_id != ctx.user_id:
        return reply(S.NOT_FOUND, "That question is no longer valid - just ask me again.")

    if answer == "s":
        return await _stop_suggesting(session, ctx, pending, row)
    settled = _settled_reply(row, answer, ctx, pending)
    if settled is not None:
        return settled

    _settle_delivery(row)
    if answer == "n":
        row.status, row.answered_at = SS.DECLINED.value, ctx.now
        row.version += 1
        _close_pending(pending, PendingActionStatus.CANCELLED)
        repo.audit(session, ctx.user_id, "suggestion_declined", "user", detail={"suggestion_id": str(row.id)})
        return reply(S.COMPLETED, texts.DECLINED)

    answer, stop = _settle_choice(row, answer, pending)
    if stop is not None:
        return stop

    plan = _plan_from_row(row, ctx.now)
    if plan is None or row.due_date is None:      # no plan without a due date (see _plan_from_row)
        _expire(row, pending, ctx.now, "no_time_left")
        return reply(S.CONFLICT, texts.TOO_LATE)
    zone = zone_label(await repo.get_preferences(session, ctx.user_id), row.tz or "")

    if answer == "d":
        return _details_reply(row, row.due_date, plan, zone, pending)
    if answer != "y":
        return reply(S.NEEDS_CLARIFICATION, "Reply YES for a reminder or NO to skip it.", None, pending_id=pending.id)

    nudge, occurrence = await _create_reminder(session, ctx, row, plan)
    row.status, row.answered_at, row.nudge_id, row.remind_at = SS.ACCEPTED.value, ctx.now, nudge.id, plan.remind_at
    row.version += 1
    _close_pending(pending, PendingActionStatus.EXECUTED)
    return reply(S.COMPLETED, texts.accepted(plan, zone), None, nudge.id, [occurrence.id])


async def _stop_suggesting(
    session: AsyncSession, ctx: NudgeContext, pending: PendingAgentAction, row: DeadlineSuggestion,
) -> NudgeReply:
    """"Don't suggest again": this category stays off until the user turns it back on. The open question
    (if this one still is) is closed as declined."""
    await commit_store.set_suppressed(session, ctx.user_id, row.category, True, ctx.now)
    if row.status == SS.OPEN.value:
        _settle_delivery(row)
        row.status, row.answered_at = SS.DECLINED.value, ctx.now
        row.version += 1
        _close_pending(pending, PendingActionStatus.CANCELLED)
    repo.audit(session, ctx.user_id, "suggestions_stopped", "user", detail={"category": row.category})
    return reply(S.COMPLETED, commit_texts.SUPPRESSED_REPLY if row.category == "commitment" else commit_texts.SUPPRESSED_DEADLINES_REPLY)


async def toggle_category(session: AsyncSession, ctx: NudgeContext, state: str, category: str) -> NudgeReply:
    """"stop suggesting promises" / "suggest promises again", at any time."""
    off = state == "off"
    await commit_store.set_suppressed(session, ctx.user_id, category, off, ctx.now)
    repo.audit(session, ctx.user_id, "suggestions_stopped" if off else "suggestions_resumed", "user", detail={"category": category})
    if category == "commitment":
        return reply(S.COMPLETED, commit_texts.SUPPRESSED_REPLY if off else commit_texts.RESTORED_REPLY)
    return reply(S.COMPLETED, commit_texts.SUPPRESSED_DEADLINES_REPLY if off else commit_texts.RESTORED_DEADLINES_REPLY)
