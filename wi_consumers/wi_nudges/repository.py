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
from datetime import datetime, timedelta
from typing import List, Optional, Tuple

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import (
    IngestionDocument, Nudge, NudgeAuditEvent, NudgeDeliveryAttempt, NudgeListSnapshot, NudgeOccurrence,
    NudgeOperation, NudgePreference, NudgeRuntimeFlag, NudgeState, OccurrenceState, PendingActionStatus,
    PendingAgentAction, SourceType, User,
)

from .state_machine import FIREABLE, LIVE
from .config import get_config
from wi_common.utils.timezones import PREF_KEY as TZ_PREF_KEY, SOURCE_KEY as TZ_SOURCE_KEY, e164, with_timezone

from .time_rules import phone_timezone, valid_timezone

NUDGE_PENDING_KINDS = ("nudge_cancel", "nudge_modify_series", "nudge_pending_create", "nudge_deadline_suggestion")
OTHER_PENDING_KINDS = ("send_email", "create_event")


# ------------------------------------------------------------- preferences

# The user's time zone lives on users.preferences (wi_common.utils.timezones):
# set from the phone at signup, from Google Calendar when connected, and by
# the user on the website or WhatsApp. Nudges follows it: every time the
# preferences are loaded, nudge_preferences.timezone is brought in line, so
# a change made anywhere applies to the next reminder. Nudges' own answers
# ("what time zone are you in?") are written back there with
# store_user_timezone.
_SOURCE_FROM_USER = {"user": "asked", "calendar": "calendar", "phone": "phone"}
_SOURCE_TO_USER = {"asked": "user", "explicit": "user", "stored": "user", "calendar": "calendar"}


async def user_timezone(session: AsyncSession, user_id: uuid.UUID) -> Tuple[Optional[str], Optional[str]]:
    prefs = (await session.execute(select(User.preferences).where(User.id == user_id))).scalar_one_or_none() or {}
    zone = prefs.get(TZ_PREF_KEY)
    if zone and valid_timezone(zone):
        return zone, prefs.get(TZ_SOURCE_KEY) or "user"
    return None, None


async def store_user_timezone(session: AsyncSession, user_id: uuid.UUID, zone: str, nudge_source: str) -> None:
    """Writes a zone Nudges learned onto the user's shared value."""
    user = await session.get(User, user_id)
    if user is None:
        return
    updated = with_timezone(user.preferences, zone, _SOURCE_TO_USER.get(nudge_source, "user"))
    if updated is not None:
        user.preferences = updated


async def _follow_user_timezone(session: AsyncSession, prefs: Optional[NudgePreference]) -> None:
    if prefs is None:
        return
    zone, source = await user_timezone(session, prefs.user_id)
    if zone is None:
        # An account from before the shared value: hand Nudges' own over.
        if prefs.timezone and valid_timezone(prefs.timezone):
            await store_user_timezone(session, prefs.user_id, prefs.timezone, prefs.timezone_source or "asked")
        return
    nudge_source = _SOURCE_FROM_USER.get(source, "asked")
    if prefs.timezone != zone or prefs.timezone_source != nudge_source:
        prefs.timezone, prefs.timezone_source = zone, nudge_source


async def get_preferences(session: AsyncSession, user_id: uuid.UUID) -> Optional[NudgePreference]:
    prefs = await session.get(NudgePreference, user_id)
    await _follow_user_timezone(session, prefs)
    return prefs


def reminders_on(prefs: Optional[NudgePreference]) -> bool:
    """May Wi message this user proactively? "Stop messaging me" always
    wins. Otherwise on by default (NUDGES_DEFAULT_OPT_IN), or - with the
    default off - only after an explicit opt-in."""
    if prefs is not None and prefs.opted_out_at is not None:
        return False
    if get_config().default_opt_in:
        return True
    return prefs is not None and prefs.opted_in_at is not None


async def effective_timezone(
    session: AsyncSession, user_id: uuid.UUID, prefs: Optional[NudgePreference], phone: Optional[str],
) -> Optional[str]:
    """The zone to read and schedule in: the user's own, else their
    Calendar's, else the one zone their phone's country uses (None for
    countries spanning several, e.g. +1 - those still have to be asked)."""
    shared, _ = await user_timezone(session, user_id)
    if shared:
        return shared
    if prefs is not None and prefs.timezone and valid_timezone(prefs.timezone):
        return prefs.timezone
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
    assert prefs is not None
    await _follow_user_timezone(session, prefs)
    return prefs


async def touch_inbound(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> None:
    """Starts/refreshes the 24h WhatsApp window for this user."""
    stmt = pg_insert(NudgePreference).values(
        user_id=user_id, privacy_mode="detailed", last_inbound_at=now,
    )
    await session.execute(stmt.on_conflict_do_update(
        index_elements=[NudgePreference.user_id], set_={"last_inbound_at": now},
    ))


async def calendar_timezone(session: AsyncSession, user_id: uuid.UUID) -> Optional[str]:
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


async def get_user_phone(session: AsyncSession, user_id: uuid.UUID) -> Optional[str]:
    return (await session.execute(select(User.phone_number).where(User.id == user_id))).scalar_one_or_none()


# --------------------------------------------------------------- nudges

async def create_nudge(
    session: AsyncSession, user_id: uuid.UUID, title: str, kind: str, tz: str,
    recurrence: Optional[dict], ends_on, privacy_mode: Optional[str] = None, source: str = "typed",
) -> Nudge:
    nudge = Nudge(
        user_id=user_id, title=title, kind=kind, tz=tz, recurrence=recurrence, ends_on=ends_on,
        privacy_mode=privacy_mode, state=NudgeState.ACTIVE.value, series_version=1, source=source,
    )
    session.add(nudge)
    await session.flush()
    return nudge


async def get_nudge(session: AsyncSession, nudge_id: uuid.UUID, for_update: bool = False) -> Optional[Nudge]:
    stmt = select(Nudge).where(Nudge.id == nudge_id)
    if for_update:
        stmt = stmt.with_for_update()
    return (await session.execute(stmt)).scalar_one_or_none()


async def create_occurrence(
    session: AsyncSession, nudge: Nudge, due_local: datetime, due_utc: datetime,
    state: str = OccurrenceState.SCHEDULED.value,
) -> Optional[NudgeOccurrence]:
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
) -> Optional[Tuple[NudgeOccurrence, Nudge]]:
    stmt = select(NudgeOccurrence, Nudge).join(Nudge, Nudge.id == NudgeOccurrence.nudge_id).where(
        NudgeOccurrence.id == occurrence_id
    )
    if for_update:
        stmt = stmt.with_for_update(of=NudgeOccurrence)
    row = (await session.execute(stmt)).first()
    return (row[0], row[1]) if row else None


async def live_occurrences(
    session: AsyncSession, user_id: uuid.UUID, limit: int = 100,
) -> List[Tuple[NudgeOccurrence, Nudge]]:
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


async def mark_earlier_missed(session: AsyncSession, occurrence: NudgeOccurrence, now: datetime) -> List[NudgeOccurrence]:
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
) -> Optional[Tuple[NudgeOccurrence, Nudge]]:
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
) -> List[NudgeOccurrence]:
    return list((await session.execute(
        select(NudgeOccurrence).where(
            NudgeOccurrence.nudge_id == nudge_id, NudgeOccurrence.closed_reason == "series_cancel",
            NudgeOccurrence.closed_at == closed_at,
        ).with_for_update()
    )).scalars().all())


async def nudges_without_future_occurrence(session: AsyncSession, limit: int = 100) -> List[Nudge]:
    """Active recurring series with no live occurrence - the worker's
    safety net for a missed next-occurrence insert."""
    live = select(NudgeOccurrence.nudge_id).where(NudgeOccurrence.state.in_(LIVE))
    return list((await session.execute(
        select(Nudge).where(
            Nudge.state == NudgeState.ACTIVE.value, Nudge.recurrence.is_not(None), Nudge.id.not_in(live),
        ).limit(limit)
    )).scalars().all())


async def latest_occurrence_of(session: AsyncSession, nudge_id: uuid.UUID) -> Optional[NudgeOccurrence]:
    return (await session.execute(
        select(NudgeOccurrence).where(NudgeOccurrence.nudge_id == nudge_id)
        .order_by(NudgeOccurrence.due_at.desc()).limit(1)
    )).scalar_one_or_none()


# -------------------------------------------------------- audit / operations

def audit(
    session: AsyncSession, user_id: uuid.UUID, event: str, actor: str, nudge_id=None, occurrence_id=None,
    before: Optional[str] = None, after: Optional[str] = None, detail: Optional[dict] = None,
) -> None:
    session.add(NudgeAuditEvent(
        user_id=user_id, nudge_id=nudge_id, occurrence_id=occurrence_id, event=event, actor=actor,
        before_state=before, after_state=after, detail=detail,
    ))


async def get_operation(
    session: AsyncSession, user_id: uuid.UUID, inbound_message_id: str, kind: str, command_key: str,
) -> Optional[NudgeOperation]:
    return (await session.execute(
        select(NudgeOperation).where(
            NudgeOperation.user_id == user_id, NudgeOperation.inbound_message_id == inbound_message_id,
            NudgeOperation.operation_kind == kind, NudgeOperation.command_key == command_key,
        )
    )).scalar_one_or_none()


def add_operation(
    session: AsyncSession, user_id: uuid.UUID, inbound_message_id: str, kind: str, command_key: str, result: dict,
) -> None:
    session.add(NudgeOperation(
        user_id=user_id, inbound_message_id=inbound_message_id, operation_kind=kind,
        command_key=command_key, result=result,
    ))


# ----------------------------------------------------------------- snapshots

def add_snapshot(
    session: AsyncSession, user_id: uuid.UUID, kind: str, items: list, expires_at: datetime,
) -> None:
    session.add(NudgeListSnapshot(user_id=user_id, kind=kind, items=items, expires_at=expires_at))


async def latest_snapshot(
    session: AsyncSession, user_id: uuid.UUID, kind: str, now: datetime,
) -> Optional[NudgeListSnapshot]:
    return (await session.execute(
        select(NudgeListSnapshot).where(
            NudgeListSnapshot.user_id == user_id, NudgeListSnapshot.kind == kind,
            NudgeListSnapshot.expires_at > now,
        ).order_by(NudgeListSnapshot.created_at.desc()).limit(1)
    )).scalar_one_or_none()


# ----------------------------------------------------------- pending actions

def add_pending(
    session: AsyncSession, user_id: uuid.UUID, kind: str, payload: dict, expires_at: datetime,
) -> PendingAgentAction:
    pending = PendingAgentAction(
        id=uuid.uuid4(), user_id=user_id, kind=kind, payload=payload,
        status=PendingActionStatus.PENDING, expires_at=expires_at,
    )
    session.add(pending)
    return pending


async def get_pending(session: AsyncSession, pending_id: uuid.UUID, for_update: bool = False) -> Optional[PendingAgentAction]:
    stmt = select(PendingAgentAction).where(PendingAgentAction.id == pending_id)
    if for_update:
        stmt = stmt.with_for_update()
    return (await session.execute(stmt)).scalar_one_or_none()


async def live_pending(
    session: AsyncSession, user_id: uuid.UUID, now: datetime,
) -> List[PendingAgentAction]:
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

async def runtime_flag(session: AsyncSession, key: str) -> Optional[bool]:
    return (await session.execute(
        select(NudgeRuntimeFlag.bool_value).where(NudgeRuntimeFlag.key == key)
    )).scalar_one_or_none()


async def set_runtime_flag(session: AsyncSession, key: str, value: bool) -> None:
    stmt = pg_insert(NudgeRuntimeFlag).values(key=key, bool_value=value)
    await session.execute(stmt.on_conflict_do_update(
        index_elements=[NudgeRuntimeFlag.key], set_={"bool_value": value, "updated_at": func.now()},
    ))


async def claim_due(
    session: AsyncSession, now: datetime, worker_id: str, lease_seconds: int, limit: int,
) -> List[NudgeOccurrence]:
    """Claims due occurrences for this worker: FOR UPDATE SKIP LOCKED so two
    workers never take the same row, a lease so a crashed claim is
    reclaimable, and an attempt row (CLAIMED) written in the same
    transaction."""
    rows = list((await session.execute(
        select(NudgeOccurrence).where(
            NudgeOccurrence.next_fire_at.is_not(None), NudgeOccurrence.next_fire_at <= now,
            NudgeOccurrence.state.in_(FIREABLE),
            or_(NudgeOccurrence.lease_until.is_(None), NudgeOccurrence.lease_until < now),
        ).order_by(NudgeOccurrence.next_fire_at).limit(limit).with_for_update(skip_locked=True)
    )).scalars().all())
    for occurrence in rows:
        occurrence.claimed_by = worker_id
        occurrence.lease_until = now + timedelta(seconds=lease_seconds)
    return rows


async def attempts_for(session: AsyncSession, occurrence_id: uuid.UUID) -> List[NudgeDeliveryAttempt]:
    return list((await session.execute(
        select(NudgeDeliveryAttempt).where(NudgeDeliveryAttempt.occurrence_id == occurrence_id)
        .order_by(NudgeDeliveryAttempt.attempt_no)
    )).scalars().all())


def new_attempt(
    session: AsyncSession, occurrence_id: uuid.UUID, attempt_no: int, channel: str,
    template_name: Optional[str],
) -> NudgeDeliveryAttempt:
    attempt = NudgeDeliveryAttempt(
        id=uuid.uuid4(), occurrence_id=occurrence_id, attempt_no=attempt_no, channel=channel,
        template_name=template_name, state="CLAIMED",
    )
    session.add(attempt)
    return attempt


async def expired_claims(session: AsyncSession, now: datetime, limit: int = 100) -> List[NudgeOccurrence]:
    return list((await session.execute(
        select(NudgeOccurrence).where(
            NudgeOccurrence.claimed_by.is_not(None), NudgeOccurrence.lease_until < now,
        ).limit(limit).with_for_update(skip_locked=True)
    )).scalars().all())


async def attempt_by_wamid(session: AsyncSession, wamid: str) -> Optional[NudgeDeliveryAttempt]:
    return (await session.execute(
        select(NudgeDeliveryAttempt).where(NudgeDeliveryAttempt.wamid == wamid).with_for_update()
    )).scalar_one_or_none()


async def undisclosed_failures(
    session: AsyncSession, user_id: uuid.UUID,
) -> List[Tuple[NudgeOccurrence, Nudge]]:
    rows = (await session.execute(
        select(NudgeOccurrence, Nudge).join(Nudge, Nudge.id == NudgeOccurrence.nudge_id).where(
            NudgeOccurrence.user_id == user_id, NudgeOccurrence.not_delivered.is_(True),
            NudgeOccurrence.disclosed_at.is_(None),
        ).order_by(NudgeOccurrence.due_at).with_for_update(of=NudgeOccurrence)
    )).all()
    return [(o, n) for o, n in rows]


async def recent_closed_any(
    session: AsyncSession, user_id: uuid.UUID, limit: int = 30,
) -> List[Tuple[NudgeOccurrence, Nudge]]:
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
