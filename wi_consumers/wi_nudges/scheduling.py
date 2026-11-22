"""Keeps every reminder's Google Cloud Task in step with Postgres, without
ever sending anything itself (only a Cloud Task firing sends).

1. A commit hook. Fire times are set in many places (create, snooze,
   reschedule, resume, reopen, a delivery retry, a series' next
   occurrence). install() registers SQLAlchemy session hooks so that,
   whichever code set it, once the change is committed:
   - a new fire time gets its task (cloud_tasks.schedule_fire), and the
     occurrence's cloud_task_key records which task it is;
   - the task it replaces is deleted (moved, or closed before it fired);
   - a rolled-back transaction changes nothing.
   It runs in the background, so a commit never waits on Google.

2. reconcile(), run every minute by wi-nudges-worker (worker.run_upkeep_forever).
   Never sends:
   - creates the task for every reminder due within the next 29 days whose
     cloud_task_key does not match its fire time (beyond 29 days Google
     refuses; never made; failed; the process died right after a commit);
   - re-creates a task, due now, for any reminder overdue by more than
     NUDGES_SWEEP_GRACE_SECONDS that nobody is sending (its task was
     dropped after Google's retries, or super-root was down);
   - takes back expired claims, applies WhatsApp status webhooks that
     arrived early, and repairs a repeating series with no next occurrence.
   Safe to run twice at once (e.g. two workers during a redeploy): task
   names make every create idempotent. If the worker is down, reminders
   whose tasks already exist still fire on time; only the repairs wait.

Installed by wi-super-root at startup when Cloud Tasks is configured
(NudgesConfig.cloud_tasks_enabled); wi-nudges-worker installs it too, for
fire times its intake sets.
"""
import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import BigInteger, String, cast, event, func, inspect, or_, select, update
from sqlalchemy.orm import Session

from wi_common.db.models import NudgeOccurrence, OccurrenceState
from wi_common.db.session import db_manager

from . import cloud_tasks, telemetry
from .config import get_config
from .state_machine import FIREABLE

logger = logging.getLogger("wi_nudges.scheduling")

# Google refuses a task more than 30 days ahead; a day of margin.
HORIZON = timedelta(days=29)
RECONCILE_BATCH = 500

_PENDING = "wi_nudges_task_changes"
_in_flight: set[asyncio.Task[None]] = set()
_installed = False


@dataclass(frozen=True)
class _Change:
    occurrence_id: uuid.UUID
    version: int
    fire_at: datetime | None        # None: closed before it fired - just delete the old task
    old_key: str | None


def _change_of(occurrence: NudgeOccurrence) -> _Change | None:
    history = inspect(occurrence).attrs.next_fire_at.history
    if not history.has_changes():
        return None
    if occurrence.next_fire_at is not None and occurrence.state in FIREABLE:
        return _Change(occurrence.id, occurrence.version, occurrence.next_fire_at, occurrence.cloud_task_key)
    # Fired (OPEN): its task is the one running now - leave it. Closed or
    # cancelled before firing: its task is outdated.
    if occurrence.cloud_task_key and occurrence.state not in FIREABLE and occurrence.state != OccurrenceState.OPEN.value:
        return _Change(occurrence.id, occurrence.version, None, occurrence.cloud_task_key)
    return None


def _after_flush(session: Session, _context: Any) -> None:
    pending: dict[uuid.UUID, _Change] = session.info.setdefault(_PENDING, {})
    for obj in (*session.new, *session.dirty):
        if isinstance(obj, NudgeOccurrence):
            change = _change_of(obj)
            if change is not None:
                pending[obj.id] = change


def _forget(session: Session, *_args: Any) -> None:
    session.info.pop(_PENDING, None)


def _after_commit(session: Session) -> None:
    pending: dict[uuid.UUID, _Change] = session.info.pop(_PENDING, {})
    if not pending:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.error("reminders committed outside an event loop; reconcile will schedule them",
                     extra={"count": len(pending)})
        return
    task = loop.create_task(_apply(list(pending.values())))
    _in_flight.add(task)
    task.add_done_callback(_in_flight.discard)


async def _store_key(occurrence_id: uuid.UUID, version: int, fire_at: datetime, key: str | None) -> None:
    """Records the task on the row - only if the row still has that schedule,
    so a slow write never labels a newer schedule with an older task."""
    async with db_manager.session() as session:
        await session.execute(
            update(NudgeOccurrence)
            .where(NudgeOccurrence.id == occurrence_id, NudgeOccurrence.version == version,
                   NudgeOccurrence.next_fire_at == fire_at)
            .values(cloud_task_key=key)
        )


async def _schedule(occurrence_id: uuid.UUID, version: int, fire_at: datetime, old_key: str | None) -> str:
    key = cloud_tasks.task_key(version, fire_at)
    if key == old_key:
        return "unchanged"
    outcome = await cloud_tasks.schedule_fire(occurrence_id, fire_at, key)
    if outcome == "scheduled":            # in every region; anything less, reconcile tries again
        await _store_key(occurrence_id, version, fire_at, key)
        if old_key:
            await cloud_tasks.delete_fire(occurrence_id, old_key)
    return outcome


async def _apply(changes: list[_Change]) -> None:
    horizon = datetime.now(UTC) + HORIZON
    for change in changes:
        try:
            if change.fire_at is None:
                if change.old_key:
                    await cloud_tasks.delete_fire(change.occurrence_id, change.old_key)
            elif change.fire_at <= horizon:
                await _schedule(change.occurrence_id, change.version, change.fire_at, change.old_key)
            # Beyond the horizon: reconcile makes the task once it is within 29 days.
        except Exception:
            logger.error("cloud task bookkeeping failed; reconcile will fix it", exc_info=True,
                         extra={"occurrence_id": str(change.occurrence_id)})


def _expected_key() -> Any:
    """task_key() in SQL: '<version>-<unix seconds of next_fire_at>'."""
    seconds = cast(func.floor(func.extract("epoch", NudgeOccurrence.next_fire_at)), BigInteger)
    return func.concat(cast(NudgeOccurrence.version, String), "-", cast(seconds, String))


async def reconcile(now: datetime | None = None) -> dict[str, int]:
    """See the module docstring. Returns what it did, for the response and logs."""
    from . import delivery

    now = now or datetime.now(UTC)
    telemetry.reconciles.add(1)
    done = {"reaped": await delivery.reap(now), "missing": 0, "overdue": 0}

    async with db_manager.session() as session:
        missing = (await session.execute(
            select(NudgeOccurrence.id, NudgeOccurrence.version, NudgeOccurrence.next_fire_at,
                   NudgeOccurrence.cloud_task_key)
            .where(
                NudgeOccurrence.next_fire_at.is_not(None), NudgeOccurrence.next_fire_at <= now + HORIZON,
                NudgeOccurrence.state.in_(FIREABLE),
                or_(NudgeOccurrence.cloud_task_key.is_(None), NudgeOccurrence.cloud_task_key != _expected_key()),
            )
            .order_by(NudgeOccurrence.next_fire_at).limit(RECONCILE_BATCH)
        )).all()
    handled: set[uuid.UUID] = set()
    for occurrence_id, version, fire_at, old_key in missing:
        if await _schedule(occurrence_id, version, fire_at, old_key) != "failed":
            done["missing"] += 1
        handled.add(occurrence_id)

    grace = timedelta(seconds=get_config().sweep_grace_seconds)
    async with db_manager.session() as session:
        overdue = (await session.execute(
            select(NudgeOccurrence.id, NudgeOccurrence.version)
            .where(
                NudgeOccurrence.next_fire_at.is_not(None), NudgeOccurrence.next_fire_at <= now - grace,
                NudgeOccurrence.state.in_(FIREABLE),
                or_(NudgeOccurrence.lease_until.is_(None), NudgeOccurrence.lease_until < now),
            )
            .order_by(NudgeOccurrence.next_fire_at).limit(RECONCILE_BATCH)
        )).all()
    minute = int(now.timestamp()) // 60
    for occurrence_id, version in overdue:
        if occurrence_id in handled:
            continue
        # Its task is gone (dropped after Google's retries, or super-root
        # was down): a fresh one due now. One name per minute, so two
        # reconcile runs in the same minute make one task between them.
        outcome = await cloud_tasks.schedule_fire(occurrence_id, now, f"{version}-r{minute}")
        if outcome != "failed":
            done["overdue"] += 1

    await delivery.apply_pending_status_events(now)
    await delivery.repair_series(now)
    for kind in ("missing", "overdue"):
        if done[kind]:
            telemetry.reconciled.add(done[kind], {"kind": kind})
    if done["missing"] or done["overdue"]:
        logger.warning("reconcile made cloud tasks", extra=done)
    return done


def install() -> bool:
    """Registers the hooks once, if Cloud Tasks is configured. True if active."""
    global _installed
    if _installed:
        return True
    if not get_config().cloud_tasks_enabled:
        return False
    event.listen(Session, "after_flush", _after_flush)
    event.listen(Session, "after_commit", _after_commit)
    event.listen(Session, "after_rollback", _forget)
    _installed = True
    logger.info("reminders are scheduled with Cloud Tasks")
    return True


def uninstall() -> None:
    """For tests."""
    global _installed
    if not _installed:
        return
    event.remove(Session, "after_flush", _after_flush)
    event.remove(Session, "after_commit", _after_commit)
    event.remove(Session, "after_rollback", _forget)
    _installed = False


async def drain() -> None:
    """Waits for task bookkeeping already started (tests, clean shutdown)."""
    while _in_flight:
        await asyncio.gather(*list(_in_flight), return_exceptions=True)
