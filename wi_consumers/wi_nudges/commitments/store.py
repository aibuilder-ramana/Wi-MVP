"""Queries that only commitments need: per-category preferences, the
same-thread rules (restated, replaced, followed up) and the "already have a
reminder for this" check. Shared queries stay in ../deadlines/store.py. Like
that module, functions take an open session and never commit.
"""
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Iterable, List, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import (
    DeadlineSuggestion,
    Nudge,
    NudgeOccurrence,
    NudgeState,
    OccurrenceState,
    PendingActionStatus,
    PendingAgentAction,
    SuggestionPreference,
    SuggestionStatus,
)

S = SuggestionStatus
CATEGORY = "commitment"


# ------------------------------------------------------------ preferences

async def get_pref(session: AsyncSession, user_id: uuid.UUID, category: str) -> SuggestionPreference | None:
    return (await session.execute(
        select(SuggestionPreference).where(
            SuggestionPreference.user_id == user_id, SuggestionPreference.category == category,
        )
    )).scalar_one_or_none()


async def is_suppressed(session: AsyncSession, user_id: uuid.UUID, category: str) -> bool:
    pref = await get_pref(session, user_id, category)
    return pref is not None and pref.suppressed_at is not None


async def set_suppressed(session: AsyncSession, user_id: uuid.UUID, category: str, suppressed: bool, now: datetime) -> None:
    value = now if suppressed else None
    await session.execute(
        pg_insert(SuggestionPreference).values(user_id=user_id, category=category, suppressed_at=value)
        .on_conflict_do_update(index_elements=[SuggestionPreference.user_id, SuggestionPreference.category],
                               set_={"suppressed_at": value})
    )


async def needs_disclosure(session: AsyncSession, user_id: uuid.UUID, category: str) -> bool:
    pref = await get_pref(session, user_id, category)
    return pref is None or pref.disclosed_at is None


async def mark_disclosed(session: AsyncSession, user_id: uuid.UUID, category: str, now: datetime) -> None:
    await session.execute(
        pg_insert(SuggestionPreference).values(user_id=user_id, category=category, disclosed_at=now)
        .on_conflict_do_update(index_elements=[SuggestionPreference.user_id, SuggestionPreference.category],
                               set_={"disclosed_at": func.coalesce(SuggestionPreference.disclosed_at, now)})
    )


# ------------------------------------------------------------ thread rules

async def thread_rows(session: AsyncSession, user_id: uuid.UUID, thread_id: str) -> list[DeadlineSuggestion]:
    return list((await session.execute(
        select(DeadlineSuggestion).where(
            DeadlineSuggestion.user_id == user_id, DeadlineSuggestion.category == CATEGORY,
            DeadlineSuggestion.gmail_thread_id == thread_id,
            DeadlineSuggestion.status.in_([S.PENDING.value, S.OPEN.value, S.ACCEPTED.value, S.DECLINED.value, S.EXPIRED.value]),
        ).order_by(DeadlineSuggestion.created_at).with_for_update()
    )).scalars().all())


async def withdraw(session: AsyncSession, row: DeadlineSuggestion, reason: str, now: datetime) -> None:
    """Closes a suggestion that was never accepted. If its question is already in front of the
    user the pending action is cancelled too, so a late yes is told the question is out of date."""
    if row.pending_action_id is not None:
        pending = await session.get(PendingAgentAction, row.pending_action_id)
        if pending is not None and pending.status == PendingActionStatus.PENDING:
            pending.status = PendingActionStatus.CANCELLED
    row.status, row.suppressed_reason, row.answered_at = S.SUPPRESSED.value, reason, now
    row.version += 1


@dataclass(frozen=True)
class FollowUp:
    """A later message the user sent: its Gmail thread, who it went to, and its own source id."""
    thread_id: str
    recipient_addresses: Iterable[str]
    source_id: uuid.UUID


async def mark_followed_up(session: AsyncSession, user_id: uuid.UUID, follow_up: FollowUp, now: datetime) -> int:
    """A later sent message in the same thread to the same person is cheap evidence the promise is
    being kept: an UNASKED suggestion for it is withdrawn. One that was already asked, or accepted,
    is left alone (a message is not proof the work was done)."""
    thread_id, this_source = follow_up.thread_id, follow_up.source_id
    addresses = {a.lower() for a in follow_up.recipient_addresses}
    if not addresses:
        return 0
    rows = (await session.execute(
        select(DeadlineSuggestion).where(
            DeadlineSuggestion.user_id == user_id, DeadlineSuggestion.category == CATEGORY,
            DeadlineSuggestion.gmail_thread_id == thread_id, DeadlineSuggestion.status == S.PENDING.value,
            DeadlineSuggestion.delivery_state == "NOT_SENT", DeadlineSuggestion.source_id != this_source,
        ).with_for_update()
    )).scalars().all()
    count = 0
    for row in rows:
        if (row.counterparty_address or "").lower() in addresses:
            await withdraw(session, row, "followed_up", now)
            count += 1
    return count


async def already_tracked(
    session: AsyncSession, user_id: uuid.UUID, counterparty: str | None, due: date, span: tuple[datetime, datetime],
) -> bool:
    """The user already has an open reminder that names this person and falls on the promised day (or
    the day before it). Heuristic and conservative; span = [start, end) of those days in UTC."""
    tz_utc_start, tz_utc_end = span
    if not counterparty or len(counterparty.strip()) < 3:
        return False
    first = counterparty.strip().split()[0]
    return (await session.execute(
        select(NudgeOccurrence.id).join(Nudge, Nudge.id == NudgeOccurrence.nudge_id).where(
            Nudge.user_id == user_id, Nudge.state == NudgeState.ACTIVE.value,
            NudgeOccurrence.state.in_([OccurrenceState.SCHEDULED.value, OccurrenceState.OPEN.value, OccurrenceState.SNOOZED.value]),
            NudgeOccurrence.due_at >= tz_utc_start, NudgeOccurrence.due_at < tz_utc_end,
            or_(func.lower(Nudge.title).contains(counterparty.strip().lower()), func.lower(Nudge.title).contains(first.lower())),
        ).limit(1)
    )).first() is not None


async def withdraw_disconnected(session: AsyncSession, now: datetime) -> int:
    """Gmail disconnected: suggestions never answered (unasked or open) are withdrawn, both categories.
    A connection that only needs re-auth is NOT disconnected: its suggestions freeze (the sender
    holds them) and the existing reconnect notice applies."""
    from wi_common.db.models import GoogleConnection, GoogleConnectionStatus

    rows = (await session.execute(
        select(DeadlineSuggestion).where(
            DeadlineSuggestion.status.in_([S.PENDING.value, S.OPEN.value]),
            ~select(GoogleConnection.id).where(
                GoogleConnection.user_id == DeadlineSuggestion.user_id,
                GoogleConnection.status != GoogleConnectionStatus.DISCONNECTED,
            ).exists(),
        ).with_for_update(skip_locked=True).limit(200)
    )).scalars().all()
    for row in rows:
        await withdraw(session, row, "source_gone", now)
    return len(rows)


async def has_active_connection(session: AsyncSession, user_id: uuid.UUID) -> bool:
    from wi_common.db.models import GoogleConnection, GoogleConnectionStatus

    return (await session.execute(
        select(GoogleConnection.id).where(
            GoogleConnection.user_id == user_id, GoogleConnection.status == GoogleConnectionStatus.ACTIVE,
        ).limit(1)
    )).first() is not None
