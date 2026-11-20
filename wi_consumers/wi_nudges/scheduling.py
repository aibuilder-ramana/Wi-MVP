"""Turns "this reminder's fire time was set" into a Cloud Task, wherever in
the code it happened.

Fire times are set in many places (create, snooze, reschedule, resume,
reopen, a delivery retry, a repeating series' next occurrence). Instead of
a call at each one - and a silently lost reminder when a new one forgets -
install() registers two SQLAlchemy session hooks:

- after_flush notes every NudgeOccurrence inserted or updated with a new,
  non-null next_fire_at while still fireable;
- after_commit creates their tasks (cloud_tasks.schedule_fire), only once
  the change is durable. A rolled-back transaction schedules nothing.

Creating tasks happens in the background so a commit never waits on
Google; a failure is logged and counted, and the worker's sweep sends that
reminder anyway (late by at most NUDGES_SWEEP_INTERVAL_SECONDS).

Installed at startup by wi-super-root and wi-nudges-worker, and only when
Cloud Tasks is configured (NudgesConfig.cloud_tasks_enabled).
"""
import asyncio
import logging
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from wi_common.db.models import NudgeOccurrence

from .config import get_config
from .state_machine import FIREABLE

logger = logging.getLogger("wi_nudges.scheduling")

_PENDING = "wi_nudges_fire_times"
_in_flight: set[asyncio.Task[None]] = set()
_installed = False


def _new_fire_time(occurrence: NudgeOccurrence) -> datetime | None:
    """The next_fire_at this flush wrote, if it is one worth a task."""
    if occurrence.next_fire_at is None or occurrence.state not in FIREABLE:
        return None
    history = inspect(occurrence).attrs.next_fire_at.history
    return occurrence.next_fire_at if history.added else None


def _after_flush(session: Session, _context: Any) -> None:
    pending: dict[uuid.UUID, datetime] = session.info.setdefault(_PENDING, {})
    for obj in (*session.new, *session.dirty):
        if isinstance(obj, NudgeOccurrence):
            fire_at = _new_fire_time(obj)
            if fire_at is not None:
                pending[obj.id] = fire_at


def _forget(session: Session, *_args: Any) -> None:
    session.info.pop(_PENDING, None)


def _after_commit(session: Session) -> None:
    pending: dict[uuid.UUID, datetime] = session.info.pop(_PENDING, {})
    if not pending:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        logger.error("committed reminders outside an event loop; the sweep will send them",
                     extra={"count": len(pending)})
        return
    task = loop.create_task(_schedule_all(pending))
    _in_flight.add(task)
    task.add_done_callback(_in_flight.discard)


async def _schedule_all(pending: dict[uuid.UUID, datetime]) -> None:
    from .cloud_tasks import schedule_fire

    for occurrence_id, fire_at in pending.items():
        await schedule_fire(occurrence_id, fire_at)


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


async def backfill() -> int:
    """Creates a task for every reminder already scheduled. The worker runs
    this at startup in Cloud Tasks mode: it covers reminders scheduled
    before the switch and any task Google lost. Task names are per
    (occurrence, fire time), so a repeat run creates nothing twice.
    Returns how many were sent to Google."""
    from sqlalchemy import select

    from wi_common.db.session import db_manager

    from .cloud_tasks import schedule_fire

    async with db_manager.session() as session:
        rows = (await session.execute(
            select(NudgeOccurrence.id, NudgeOccurrence.next_fire_at).where(
                NudgeOccurrence.next_fire_at.is_not(None), NudgeOccurrence.state.in_(FIREABLE),
            )
        )).all()
    for occurrence_id, fire_at in rows:
        await schedule_fire(occurrence_id, fire_at)
    logger.info("cloud tasks backfill done", extra={"reminders": len(rows)})
    return len(rows)


async def drain() -> None:
    """Waits for task creation already started (tests, clean shutdown)."""
    while _in_flight:
        await asyncio.gather(*list(_in_flight), return_exceptions=True)
