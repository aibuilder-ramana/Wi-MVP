"""What a yes, a no, or "details" does to a suggestion. Runs inside the
caller's transaction (a tap, or a typed reply routed by the webhook), so
accepting commits the suggestion, the private reminder, its audit event and
the pending action together - nothing is patched up afterwards.
"""
import re
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import PendingActionStatus, SuggestionDelivery, SuggestionStatus

from .. import presentation, repository as repo
from ..common import reply, set_focus
from ..config import get_config
from ..schemas import NudgeContext, NudgeReply, NudgeStatus
from . import store, texts
from .plan import ReminderPlan, plan_reminder, zone_label

S = NudgeStatus
SS = SuggestionStatus

_YES = re.compile(r"^\W*(?:y|yes|yeah|yep|yup|sure|ok|okay|please do|do it|go ahead|sounds good|yes please)\W*$", re.I)
_NO = re.compile(r"^\W*(?:n|no|nope|nah|no thanks|no thank you|not now|don'?t|never ?mind|skip(?: it)?)\W*$", re.I)
_DETAILS = re.compile(
    r"^\W*(?:details?|more details?|why|what(?:'s| is)? (?:this|it|that)(?: about)?|what is this about"
    r"|more info|tell me more|who(?:'s| is) (?:it|this) from|show me)\W*$", re.I)


def classify_reply(text: str) -> Optional[str]:
    """"y" | "n" | "d" for a bare typed answer to a suggestion, else None -
    anything longer is a new request and goes to the agent."""
    if _YES.match(text or ""):
        return "y"
    if _NO.match(text or ""):
        return "n"
    if _DETAILS.match(text or ""):
        return "d"
    return None


def _plan_from_row(row, now: datetime) -> Optional[ReminderPlan]:
    if row.due_date is None or not row.tz:
        return None
    return plan_reminder(row.due_date, now, row.tz, get_config())


def _when_text(row, now: datetime) -> str:
    return presentation.format_when(row.remind_at, row.tz, now) if row.remind_at and row.tz else "then"


def _close_pending(pending, status: PendingActionStatus) -> None:
    if pending is not None and pending.status == PendingActionStatus.PENDING:
        pending.status = status


def _settle_delivery(row) -> None:
    """Any answer proves the question arrived, whatever the send bookkeeping
    last said (it may still be SENDING if the reply beat the worker's write)."""
    if row.delivery_state in (SuggestionDelivery.SENDING.value, SuggestionDelivery.UNKNOWN.value):
        row.delivery_state = SuggestionDelivery.SENT.value
        row.claimed_by = row.lease_until = None


async def resolve(session: AsyncSession, ctx: NudgeContext, pending, answer: str) -> NudgeReply:
    """`answer` is y | n | d. Safe to repeat: every state answers sensibly."""
    try:
        row = await store.get(session, uuid.UUID(pending.payload["suggestion_id"]), for_update=True)
    except (KeyError, ValueError):
        row = None
    if row is None or row.user_id != ctx.user_id:
        return reply(S.NOT_FOUND, "That question is no longer valid - just ask me again.")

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
        row.status, row.answered_at, row.last_error_code = SS.EXPIRED.value, ctx.now, "no_reply"
        row.version += 1
        _close_pending(pending, PendingActionStatus.EXPIRED)
        return reply(S.NOT_FOUND, texts.EXPIRED)

    _settle_delivery(row)
    if answer == "n":
        row.status, row.answered_at = SS.DECLINED.value, ctx.now
        row.version += 1
        _close_pending(pending, PendingActionStatus.CANCELLED)
        repo.audit(session, ctx.user_id, "suggestion_declined", "user", detail={"suggestion_id": str(row.id)})
        return reply(S.COMPLETED, texts.DECLINED)

    plan = _plan_from_row(row, ctx.now)
    if plan is None:
        row.status, row.answered_at, row.last_error_code = SS.EXPIRED.value, ctx.now, "no_time_left"
        row.version += 1
        _close_pending(pending, PendingActionStatus.EXPIRED)
        return reply(S.CONFLICT, texts.TOO_LATE)
    zone = zone_label(await repo.get_preferences(session, ctx.user_id), row.tz or "")

    if answer == "d":
        # Stays open: the user still has to say yes or no.
        return reply(
            S.NEEDS_CONFIRMATION,
            texts.details(row.sender_display or row.sender_domain, row.email_received_at, row.evidence, plan, zone),
            presentation.confirm_buttons(str(pending.id), "Yes, remind me", "No thanks"), pending_id=pending.id,
        )
    if answer != "y":
        return reply(S.NEEDS_CLARIFICATION, "Reply YES for a reminder, NO to skip it, or DETAILS.", None, pending_id=pending.id)

    assert row.due_date is not None and row.tz is not None        # _plan_from_row returned a plan only for these
    nudge = await repo.create_nudge(
        session, ctx.user_id, texts.reminder_title(row.kind, row.sender_display or row.sender_domain, row.amount_text, row.due_date), "todo", row.tz,
        None, None, privacy_mode="private", source="deadline_email",
    )
    occurrence = await repo.create_occurrence(session, nudge, plan.remind_local, plan.remind_at)
    assert occurrence is not None
    repo.audit(
        session, ctx.user_id, "created", "user", nudge.id, occurrence.id, None, occurrence.state,
        {"source": "deadline_email", "suggestion_id": str(row.id)},
    )
    set_focus(session, ctx, occurrence)
    row.status, row.answered_at, row.nudge_id, row.remind_at = SS.ACCEPTED.value, ctx.now, nudge.id, plan.remind_at
    row.version += 1
    _close_pending(pending, PendingActionStatus.EXECUTED)
    return reply(S.COMPLETED, texts.accepted(plan, zone), None, nudge.id, [occurrence.id])
