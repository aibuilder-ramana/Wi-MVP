"""All SQL for wi_nudges. Functions take an open AsyncSession and never
commit - the caller owns the transaction, so an effect, its audit row and
its idempotency record land together or not at all.

Mutations of an occurrence go through get_occurrence(for_update=True) -
a row lock that serialises concurrent taps/commands on the same
occurrence (the `version` column then only needs to detect a stale list
or confirmation, not arbitrate a race).
"""
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, List, Optional, Tuple

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import (
    IngestionDocument,
    Nudge,
    NudgeAuditEvent,
    NudgeDeliveryAttempt,
    NudgeListSnapshot,
    NudgeOccurrence,
    NudgeOperation,
    NudgePreference,
    NudgeRuntimeFlag,
    NudgeState,
    OccurrenceState,
    PendingActionStatus,
    PendingAgentAction,
    SourceType,
    User,
)
from wi_common.utils.timezones import e164

from .config import get_config
from .recurrence import RecurrenceRule
from .state_machine import FIREABLE, LIVE
from .time_rules import phone_timezone, valid_timezone

NUDGE_PENDING_KINDS = ("nudge_cancel", "nudge_modify_series", "nudge_pending_create", "nudge_deadline_suggestion")
OTHER_PENDING_KINDS = ("send_email", "create_event")


# ------------------------------------------------------------- preferences

async def get_preferences(session: AsyncSession, user_id: uuid.UUID) -> NudgePreference | None:
    return await session.get(NudgePreference, user_id)


def reminders_on(prefs: NudgePreference | None) -> bool:
    """May Wi message this user proactively? "Stop messaging me" always
    wins. Otherwise on by default (NUDGES_DEFAULT_OPT_IN), or - with the
    default off - only after an explicit opt-in."""
    if prefs is not None and prefs.opted_out_at is not None:
        return False
    if get_config().default_opt_in:
        return True
    return prefs is not None and prefs.opted_in_at is not None


async def effective_timezone(
    session: AsyncSession, user_id: uuid.UUID, prefs: NudgePreference | None, phone: str | None,
) -> str | None:
    """The zone to read and schedule in: the user's one stored zone
    (users.timezone), else their Calendar's, else the one zone their phone's
    country uses (None for countries spanning several, e.g. +1 - those
    still have to be asked)."""
    if prefs is not None and prefs.timezone and valid_timezone(prefs.timezone):
        return prefs.timezone
    user = await session.get(User, user_id)  # no reminder settings yet: the user's own zone
    if user is not None and user.timezone and valid_timezone(user.timezone):
        return user.timezone
    return await calendar_timezone(session, user_id) or phone_timezone(e164(phone))


async def get_or_create_preferences(session: AsyncSession, user_id: uuid.UUID) -> NudgePreference:
    # Not populate_existing on a row already in this session: that would
    # discard unflushed changes (autoflush is off) such as a timezone just set.
    prefs = await session.get(NudgePreference, user_id)
    if prefs is None:
        await session.execute(
            pg_insert(NudgePreference).values(user_id=user_id, privacy_mode="detailed").on_conflict_do_nothing()
        )
        prefs = await session.get(NudgePreference, user_id, populate_existing=True)
    if prefs is None:
        raise RuntimeError("nudge preferences row missing right after insert")
    return prefs


async def touch_inbound(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> None:
    """Starts/refreshes the 24h WhatsApp window for this user."""
    stmt = pg_insert(NudgePreference).values(
        user_id=user_id, privacy_mode="detailed", last_inbound_at=now,
    )
    await session.execute(stmt.on_conflict_do_update(
        index_elements=[NudgePreference.user_id], set_={"last_inbound_at": now},
    ))


async def calendar_timezone(session: AsyncSession, user_id: uuid.UUID) -> str | None:
    """The most common valid IANA timezone across the user's recently
    synced Calendar events - the suggested zone when none is stored yet.

    Reads IngestionDocument.doc_metadata (calendar_events, which had its
    own indexed start_time/timezone columns, was dropped 2026-10-31 - see
    wi_connectors/persistence.py's module docstring). Ordered by
    updated_at as a proxy for "recently synced" - there's no indexed
    per-event start_time here the way calendar_events had. An accepted,
    real performance trade (an unindexed JSONB scan vs. that old indexed
    column), not a correctness issue - same result as long as content_hash
    hasn't changed it right back.
    """
    rows = await session.execute(
        select(IngestionDocument.doc_metadata["timezone"].as_string()).where(
            IngestionDocument.user_id == user_id,
            IngestionDocument.source_type == SourceType.CALENDAR_EVENT,
        ).order_by(IngestionDocument.updated_at.desc()).limit(200)
    )
    counts = Counter(tz for (tz,) in rows.all() if tz and valid_timezone(tz))
    return counts.most_common(1)[0][0] if counts else None


async def get_user_phone(session: AsyncSession, user_id: uuid.UUID) -> str | None:
    return (await session.execute(select(User.phone_number).where(User.id == user_id))).scalar_one_or_none()


# --------------------------------------------------------------- nudges

async def create_nudge(  # noqa: PLR0913 - the new row's columns; test helpers call it positionally
    session: AsyncSession, user_id: uuid.UUID, title: str, kind: str, tz: str,
    recurrence: RecurrenceRule | None, ends_on: date | None, privacy_mode: str | None = None, source: str = "typed",
) -> Nudge:
    nudge = Nudge(
        user_id=user_id, title=title, kind=kind, tz=tz, recurrence=recurrence, ends_on=ends_on,
        privacy_mode=privacy_mode, state=NudgeState.ACTIVE.value, series_version=1, source=source,
    )
    session.add(nudge)
    await session.flush()
    return nudge


async def get_nudge(session: AsyncSession, nudge_id: uuid.UUID, for_update: bool = False) -> Nudge | None:
    stmt = select(Nudge).where(Nudge.id == nudge_id)
    if for_update:
        stmt = stmt.with_for_update()
    return (await session.execute(stmt)).scalar_one_or_none()


async def lock_nudge(session: AsyncSession, nudge_id: uuid.UUID) -> Nudge:
    """Re-reads, with a row lock, a nudge the caller already holds. It can
    only be missing if the whole account was deleted mid-request."""
    nudge = await get_nudge(session, nudge_id, for_update=True)
    if nudge is None:
        raise LookupError(f"nudge {nudge_id} disappeared")
    return nudge


async def create_occurrence(
    session: AsyncSession, nudge: Nudge, due_local: datetime, due_utc: datetime,
    state: str = OccurrenceState.SCHEDULED.value,
) -> NudgeOccurrence | None:
    """Idempotent on (nudge_id, due_at): returns None if that occurrence
    already exists (a repeated next-occurrence computation)."""
    exists = (await session.execute(
        select(NudgeOccurrence.id).where(NudgeOccurrence.nudge_id == nudge.id, NudgeOccurrence.due_at == due_utc)
    )).first()
    if exists:
        return None
    occurrence = NudgeOccurrence(
        nudge_id=nudge.id, user_id=nudge.user_id, due_at=due_utc, due_local=due_local, state=state,
        next_fire_at=due_utc if state == OccurrenceState.SCHEDULED.value else None,
        not_delivered=False, fire_count=0, version=1,
    )
    session.add(occurrence)
    await session.flush()
    return occurrence


async def get_occurrence(
    session: AsyncSession, occurrence_id: uuid.UUID, for_update: bool = False,
) -> tuple[NudgeOccurrence, Nudge] | None:
    stmt = select(NudgeOccurrence, Nudge).join(Nudge, Nudge.id == NudgeOccurrence.nudge_id).where(
        NudgeOccurrence.id == occurrence_id
    )
    if for_update:
        stmt = stmt.with_for_update(of=NudgeOccurrence)
    row = (await session.execute(stmt)).first()
    return (row[0], row[1]) if row else None


async def live_occurrences(
    session: AsyncSession, user_id: uuid.UUID, limit: int = 100,
) -> list[tuple[NudgeOccurrence, Nudge]]:
    """Open reminders first (oldest due first), then upcoming by due time."""
    stmt = (
        select(NudgeOccurrence, Nudge)
        .join(Nudge, Nudge.id == NudgeOccurrence.nudge_id)
        .where(NudgeOccurrence.user_id == user_id, NudgeOccurrence.state.in_(LIVE))
        .order_by(
            (NudgeOccurrence.state != OccurrenceState.OPEN.value),
            NudgeOccurrence.due_at,
        )
        .limit(limit)
    )
    return [(o, n) for o, n in (await session.execute(stmt)).all()]


async def later_occurrence_exists(session: AsyncSession, nudge_id: uuid.UUID, after_due: datetime) -> bool:
    return (await session.execute(
        select(NudgeOccurrence.id).where(
            NudgeOccurrence.nudge_id == nudge_id, NudgeOccurrence.due_at > after_due,
            NudgeOccurrence.state.in_(LIVE),
        ).limit(1)
    )).first() is not None


async def live_count_for_nudge(session: AsyncSession, nudge_id: uuid.UUID) -> int:
    return (await session.execute(
        select(func.count()).select_from(NudgeOccurrence).where(
            NudgeOccurrence.nudge_id == nudge_id, NudgeOccurrence.state.in_(LIVE))
    )).scalar_one()


async def mark_earlier_missed(session: AsyncSession, occurrence: NudgeOccurrence, now: datetime) -> list[NudgeOccurrence]:
    """When an occurrence fires, any earlier OPEN/SNOOZED occurrence of the
    same series becomes MISSED."""
    rows = (await session.execute(
        select(NudgeOccurrence).where(
            NudgeOccurrence.nudge_id == occurrence.nudge_id,
            NudgeOccurrence.id != occurrence.id,
            NudgeOccurrence.due_at < occurrence.due_at,
            NudgeOccurrence.state.in_([OccurrenceState.OPEN.value, OccurrenceState.SNOOZED.value]),
        ).with_for_update()
    )).scalars().all()
    for earlier in rows:
        earlier.previous_state = earlier.state
        earlier.state = OccurrenceState.MISSED.value
        earlier.next_fire_at = None
        earlier.closed_at = now
        earlier.closed_by = "system"
        earlier.version += 1
    return list(rows)


async def recently_closed(
    session: AsyncSession, user_id: uuid.UUID, now: datetime,
) -> tuple[NudgeOccurrence, Nudge] | None:
    """The most recently closed occurrence still inside its undo window."""
    row = (await session.execute(
        select(NudgeOccurrence, Nudge).join(Nudge, Nudge.id == NudgeOccurrence.nudge_id).where(
            NudgeOccurrence.user_id == user_id,
            NudgeOccurrence.closed_at.is_not(None),
            NudgeOccurrence.closed_by != "system",
            NudgeOccurrence.undo_until > now,
            NudgeOccurrence.state.in_([
                OccurrenceState.DONE.value, OccurrenceState.ACKNOWLEDGED.value, OccurrenceState.CANCELLED.value,
            ]),
        ).order_by(NudgeOccurrence.closed_at.desc()).limit(1)
    )).first()
    return (row[0], row[1]) if row else None


async def series_cancelled_siblings(
    session: AsyncSession, nudge_id: uuid.UUID, closed_at: datetime,
) -> list[NudgeOccurrence]:
    return list((await session.execute(
        select(NudgeOccurrence).where(
            NudgeOccurrence.nudge_id == nudge_id, NudgeOccurrence.closed_reason == "series_cancel",
            NudgeOccurrence.closed_at == closed_at,
        ).with_for_update()
    )).scalars().all())


async def nudges_without_future_occurrence(session: AsyncSession, limit: int = 100) -> list[Nudge]:
    """Active recurring series with no live occurrence - the worker's
    safety net for a missed next-occurrence insert."""
    live = select(NudgeOccurrence.nudge_id).where(NudgeOccurrence.state.in_(LIVE))
    return list((await session.execute(
        select(Nudge).where(
            Nudge.state == NudgeState.ACTIVE.value, Nudge.recurrence.is_not(None), Nudge.id.not_in(live),
        ).limit(limit)
    )).scalars().all())


async def latest_occurrence_of(session: AsyncSession, nudge_id: uuid.UUID) -> NudgeOccurrence | None:
    return (await session.execute(
        select(NudgeOccurrence).where(NudgeOccurrence.nudge_id == nudge_id)
        .order_by(NudgeOccurrence.due_at.desc()).limit(1)
    )).scalar_one_or_none()


# -------------------------------------------------------- audit / operations

def audit(  # noqa: PLR0913 - one audit row's columns; 20+ call sites pass them positionally
    session: AsyncSession, user_id: uuid.UUID, event: str, actor: str,
    nudge_id: uuid.UUID | None = None, occurrence_id: uuid.UUID | None = None,
    before: str | None = None, after: str | None = None, detail: dict[str, Any] | None = None,
) -> None:
    session.add(NudgeAuditEvent(
        user_id=user_id, nudge_id=nudge_id, occurrence_id=occurrence_id, event=event, actor=actor,
        before_state=before, after_state=after, detail=detail,
    ))


@dataclass(frozen=True)
class OperationKey:
    """Identifies one idempotent operation: whose, from which inbound message,
    what kind, and the command's own key."""
    user_id: uuid.UUID
    inbound_message_id: str
    kind: str
    command_key: str


async def get_operation(session: AsyncSession, key: OperationKey) -> NudgeOperation | None:
    return (await session.execute(
        select(NudgeOperation).where(
            NudgeOperation.user_id == key.user_id, NudgeOperation.inbound_message_id == key.inbound_message_id,
            NudgeOperation.operation_kind == key.kind, NudgeOperation.command_key == key.command_key,
        )
    )).scalar_one_or_none()


def add_operation(session: AsyncSession, key: OperationKey, result: dict[str, Any]) -> None:
    session.add(NudgeOperation(
        user_id=key.user_id, inbound_message_id=key.inbound_message_id, operation_kind=key.kind,
        command_key=key.command_key, result=result,
    ))


# ----------------------------------------------------------------- snapshots

def add_snapshot(
    session: AsyncSession, user_id: uuid.UUID, kind: str, items: list[dict[str, Any]], expires_at: datetime,
) -> None:
    session.add(NudgeListSnapshot(user_id=user_id, kind=kind, items=items, expires_at=expires_at))


async def latest_snapshot(
    session: AsyncSession, user_id: uuid.UUID, kind: str, now: datetime,
) -> NudgeListSnapshot | None:
    return (await session.execute(
        select(NudgeListSnapshot).where(
            NudgeListSnapshot.user_id == user_id, NudgeListSnapshot.kind == kind,
            NudgeListSnapshot.expires_at > now,
        ).order_by(NudgeListSnapshot.created_at.desc()).limit(1)
    )).scalar_one_or_none()


# ----------------------------------------------------------- pending actions

def add_pending(
    session: AsyncSession, user_id: uuid.UUID, kind: str, payload: dict[str, Any], expires_at: datetime,
) -> PendingAgentAction:
    pending = PendingAgentAction(
        id=uuid.uuid4(), user_id=user_id, kind=kind, payload=payload,
        status=PendingActionStatus.PENDING, expires_at=expires_at,
    )
    session.add(pending)
    return pending


async def get_pending(session: AsyncSession, pending_id: uuid.UUID, for_update: bool = False) -> PendingAgentAction | None:
    stmt = select(PendingAgentAction).where(PendingAgentAction.id == pending_id)
    if for_update:
        stmt = stmt.with_for_update()
    return (await session.execute(stmt)).scalar_one_or_none()


async def live_pending(
    session: AsyncSession, user_id: uuid.UUID, now: datetime,
) -> list[PendingAgentAction]:
    """Every unexpired PENDING action across nudge AND email/calendar
    kinds, newest first - typed "yes"/"cancel it" is arbitrated over all
    of them (expiry filtered here, like _pending_actions._resolve_pending)."""
    rows = (await session.execute(
        select(PendingAgentAction).where(
            PendingAgentAction.user_id == user_id,
            PendingAgentAction.kind.in_([*NUDGE_PENDING_KINDS, *OTHER_PENDING_KINDS]),
            PendingAgentAction.status == PendingActionStatus.PENDING,
        ).order_by(PendingAgentAction.created_at.desc())
    )).scalars().all()
    return [row for row in rows if row.expires_at >= now]


async def supersede_pending(session: AsyncSession, user_id: uuid.UUID, kind: str, now: datetime) -> None:
    """A new pending of the same kind replaces older ones, so a typed
    "yes" can never resolve a stale question."""
    await session.execute(
        update(PendingAgentAction).where(
            PendingAgentAction.user_id == user_id, PendingAgentAction.kind == kind,
            PendingAgentAction.status == PendingActionStatus.PENDING,
        ).values(status=PendingActionStatus.CANCELLED)
    )


# ------------------------------------------------------------- worker queries

async def runtime_flag(session: AsyncSession, key: str) -> bool | None:
    return (await session.execute(
        select(NudgeRuntimeFlag.bool_value).where(NudgeRuntimeFlag.key == key)
    )).scalar_one_or_none()


async def set_runtime_flag(session: AsyncSession, key: str, value: bool) -> None:
    stmt = pg_insert(NudgeRuntimeFlag).values(key=key, bool_value=value)
    await session.execute(stmt.on_conflict_do_update(
        index_elements=[NudgeRuntimeFlag.key], set_={"bool_value": value, "updated_at": func.now()},
    ))


async def claim_due(  # noqa: PLR0913 - the claim's filters, passed by name
    session: AsyncSession, now: datetime, worker_id: str, lease_seconds: int, limit: int,
    *, due_before: datetime | None = None, occurrence_id: uuid.UUID | None = None,
) -> list[NudgeOccurrence]:
    """Claims due occurrences for this worker: FOR UPDATE SKIP LOCKED so two
    workers never take the same row, a lease so a crashed claim is
    reclaimable, and an attempt row (CLAIMED) written in the same
    transaction.

    due_before (default: now) limits the claim to occurrences due by then -
    the sweep uses it to leave the last minutes to their Cloud Tasks.
    occurrence_id claims just that one, if it is due (a Cloud Task firing)."""
    filters = [
        NudgeOccurrence.next_fire_at.is_not(None), NudgeOccurrence.next_fire_at <= (due_before or now),
        NudgeOccurrence.state.in_(FIREABLE),
        or_(NudgeOccurrence.lease_until.is_(None), NudgeOccurrence.lease_until < now),
    ]
    if occurrence_id is not None:
        filters.append(NudgeOccurrence.id == occurrence_id)
    rows = list((await session.execute(
        select(NudgeOccurrence).where(*filters)
        .order_by(NudgeOccurrence.next_fire_at).limit(limit).with_for_update(skip_locked=True)
    )).scalars().all())
    for occurrence in rows:
        occurrence.claimed_by = worker_id
        occurrence.lease_until = now + timedelta(seconds=lease_seconds)
    return rows


async def attempts_for(session: AsyncSession, occurrence_id: uuid.UUID) -> list[NudgeDeliveryAttempt]:
    return list((await session.execute(
        select(NudgeDeliveryAttempt).where(NudgeDeliveryAttempt.occurrence_id == occurrence_id)
        .order_by(NudgeDeliveryAttempt.attempt_no)
    )).scalars().all())


def new_attempt(
    session: AsyncSession, occurrence_id: uuid.UUID, attempt_no: int, channel: str,
    template_name: str | None,
) -> NudgeDeliveryAttempt:
    attempt = NudgeDeliveryAttempt(
        id=uuid.uuid4(), occurrence_id=occurrence_id, attempt_no=attempt_no, channel=channel,
        template_name=template_name, state="CLAIMED",
    )
    session.add(attempt)
    return attempt


async def expired_claims(session: AsyncSession, now: datetime, limit: int = 100) -> list[NudgeOccurrence]:
    return list((await session.execute(
        select(NudgeOccurrence).where(
            NudgeOccurrence.claimed_by.is_not(None), NudgeOccurrence.lease_until < now,
        ).limit(limit).with_for_update(skip_locked=True)
    )).scalars().all())


async def attempt_by_wamid(session: AsyncSession, wamid: str) -> NudgeDeliveryAttempt | None:
    return (await session.execute(
        select(NudgeDeliveryAttempt).where(NudgeDeliveryAttempt.wamid == wamid).with_for_update()
    )).scalar_one_or_none()


async def undisclosed_failures(
    session: AsyncSession, user_id: uuid.UUID,
) -> list[tuple[NudgeOccurrence, Nudge]]:
    rows = (await session.execute(
        select(NudgeOccurrence, Nudge).join(Nudge, Nudge.id == NudgeOccurrence.nudge_id).where(
            NudgeOccurrence.user_id == user_id, NudgeOccurrence.not_delivered.is_(True),
            NudgeOccurrence.disclosed_at.is_(None),
        ).order_by(NudgeOccurrence.due_at).with_for_update(of=NudgeOccurrence)
    )).all()
    return [(o, n) for o, n in rows]


async def recent_closed_any(
    session: AsyncSession, user_id: uuid.UUID, limit: int = 30,
) -> list[tuple[NudgeOccurrence, Nudge]]:
    """The user's most recently closed occurrences regardless of the undo
    window - the candidates for an explicit "reopen"."""
    rows = (await session.execute(
        select(NudgeOccurrence, Nudge).join(Nudge, Nudge.id == NudgeOccurrence.nudge_id).where(
            NudgeOccurrence.user_id == user_id,
            NudgeOccurrence.state.in_([
                OccurrenceState.DONE.value, OccurrenceState.ACKNOWLEDGED.value, OccurrenceState.CANCELLED.value,
                OccurrenceState.MISSED.value,
            ]),
        ).order_by(NudgeOccurrence.closed_at.desc().nulls_last()).limit(limit)
    )).all()
    return [(o, n) for o, n in rows]
