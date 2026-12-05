"""Occurrence mutations shared by the command handlers, button taps and
the delivery worker: closing, snoozing, reopening, and keeping a
recurring series supplied with its next occurrence.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Nudge, NudgeOccurrence, NudgeState, OccurrenceState

from . import repository as repo
from .config import get_config
from .recurrence import next_after
from .state_machine import Event, apply
from .time_rules import localize

_MAX_SKIP_AHEAD = 400


def _reset_delivery(occurrence: NudgeOccurrence) -> None:
    occurrence.next_fire_at = None
    occurrence.claimed_by = None
    occurrence.lease_until = None


@dataclass(frozen=True)
class Closing:
    """How an occurrence is being closed: the event (Done / Got it / Skip /
    Cancel), who closed it, and why (shown in the audit and undo)."""
    event: Event
    actor: str
    reason: str | None = None


def close_occurrence(session: AsyncSession, occurrence: NudgeOccurrence, closing: Closing, now: datetime) -> str:
    """Moves an occurrence to its closed state (Done / Got it / skipped or
    cancelled) and opens its undo window. Returns the new state."""
    event, actor, reason = closing.event, closing.actor, closing.reason
    before = occurrence.state
    occurrence.previous_state = before
    occurrence.state = apply(before, event)
    _reset_delivery(occurrence)
    occurrence.closed_at = now
    occurrence.closed_by = actor
    occurrence.closed_reason = reason
    occurrence.undo_until = now + timedelta(hours=get_config().undo_window_hours)
    occurrence.version += 1
    repo.audit(
        session, occurrence.user_id, f"closed_{event.value}", actor, occurrence.nudge_id, occurrence.id,
        before, occurrence.state, {"reason": reason} if reason else None,
    )
    return occurrence.state


def snooze_occurrence(
    session: AsyncSession, occurrence: NudgeOccurrence, until_utc: datetime, actor: str,
) -> None:
    before = occurrence.state
    occurrence.state = apply(before, Event.SNOOZE)
    occurrence.next_fire_at = until_utc
    occurrence.claimed_by = None
    occurrence.lease_until = None
    occurrence.version += 1
    repo.audit(
        session, occurrence.user_id, "snoozed", actor, occurrence.nudge_id, occurrence.id,
        before, occurrence.state, {"until": until_utc.isoformat()},
    )


def reschedule_occurrence(
    session: AsyncSession, occurrence: NudgeOccurrence, due_local: datetime, due_utc: datetime, actor: str,
) -> None:
    """A new due time: back to SCHEDULED with a fresh delivery cycle."""
    before = occurrence.state
    occurrence.state = apply(before, Event.RESCHEDULE)
    occurrence.due_local, occurrence.due_at = due_local, due_utc
    occurrence.next_fire_at = due_utc
    occurrence.fire_count = 0
    occurrence.not_delivered = False
    occurrence.not_delivered_reason = None
    occurrence.disclosed_at = None
    occurrence.claimed_by = None
    occurrence.lease_until = None
    occurrence.closed_at = occurrence.closed_by = occurrence.closed_reason = None
    occurrence.version += 1
    repo.audit(
        session, occurrence.user_id, "rescheduled", actor, occurrence.nudge_id, occurrence.id,
        before, occurrence.state, {"due_at": due_utc.isoformat()},
    )


def restore_occurrence(
    session: AsyncSession, occurrence: NudgeOccurrence, actor: str, now: datetime, reopen: bool,
) -> str:
    """Undo (inside the window) or reopen (after it): the occurrence comes
    back WITHOUT replaying its old notification - OPEN if its time has
    passed, SCHEDULED if it is still ahead."""
    before = occurrence.state
    target = OccurrenceState.SCHEDULED if occurrence.due_at > now else OccurrenceState.OPEN
    occurrence.state = target.value
    occurrence.next_fire_at = occurrence.due_at if target is OccurrenceState.SCHEDULED else None
    occurrence.claimed_by = None
    occurrence.lease_until = None
    occurrence.closed_at = occurrence.closed_by = occurrence.closed_reason = None
    occurrence.undo_until = None
    occurrence.version += 1
    repo.audit(
        session, occurrence.user_id, "reopened" if reopen else "undone", actor, occurrence.nudge_id,
        occurrence.id, before, occurrence.state,
    )
    return occurrence.state


async def ensure_next_occurrence(
    session: AsyncSession, nudge: Nudge, anchor: NudgeOccurrence, now: datetime,
) -> NudgeOccurrence | None:
    """Keeps exactly one future occurrence queued for a recurring series.
    Called when an occurrence fires or closes; idempotent (a later live
    occurrence already existing, or the unique (nudge_id, due_at), makes
    a repeat a no-op) and serialised per series by a lock on the nudge.
    Occurrences that would already be in the past are skipped, so a
    long-closed series never bursts stale reminders."""
    if not nudge.recurrence:
        return None
    locked = await repo.get_nudge(session, nudge.id, for_update=True)
    if locked is None or locked.state != NudgeState.ACTIVE.value or not locked.recurrence:
        return None
    rule = locked.recurrence
    if await repo.later_occurrence_exists(session, locked.id, anchor.due_at):
        return None
    tz = ZoneInfo(locked.tz)
    candidate = next_after(rule, anchor.due_local, locked.ends_on)
    for _ in range(_MAX_SKIP_AHEAD):
        if candidate is None:
            if await repo.live_count_for_nudge(session, locked.id) == 0:
                locked.state = NudgeState.ENDED.value
                repo.audit(session, locked.user_id, "series_ended", "system", locked.id)
            return None
        due_utc = localize(candidate, tz)
        if due_utc > now:
            created = await repo.create_occurrence(session, locked, candidate, due_utc)
            if created is not None:
                repo.audit(session, locked.user_id, "occurrence_scheduled", "system", locked.id, created.id)
            return created
        candidate = next_after(rule, candidate, locked.ends_on)
    return None
