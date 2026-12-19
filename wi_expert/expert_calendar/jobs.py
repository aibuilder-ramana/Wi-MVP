"""The steps after a booking or a cancel, kept in Postgres until done.

A booking saves five jobs in its own transaction; a cancel saves two:

    expert_event    the call in the expert's Google Calendar
    client_event    the call in the client's own Google Calendar (if they connected one)
    meet_link       the Meet link, when Google made it later, into both events
    notify_client   WhatsApp to the client   } after the three above, so they say
    notify_expert   WhatsApp to the expert   } what really happened
    delete_expert_event / delete_client_event   after a cancel

One row per call and kind, so no step can run into a second event or a second
message. The worker runs right after the booking (kick) and every 30 seconds
(run_loop), claims due rows with SKIP LOCKED, and runs each step on its own:
one failing never holds up another. A failure is retried with a growing wait
and given up after MAX_ATTEMPTS. A row left "running" by a restart is picked
up again after STALE. A WhatsApp message refused outside the 24-hour window is
recorded, not retried (retrying can't help until templates are approved)."""
import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Expert, ExpertBookingJob, ExpertConsultation
from wi_common.db.session import db_manager

from . import booked, details, google

logger = logging.getLogger("wi_expert.expert_calendar.jobs")

BOOKING = ("expert_event", "client_event", "meet_link", "notify_client", "notify_expert")
CANCEL = ("delete_expert_event", "delete_client_event")
MAX_ATTEMPTS = 6
FIRST_RETRY = timedelta(seconds=30)
LONGEST_RETRY = timedelta(minutes=30)
WAIT = timedelta(seconds=10)
STALE = timedelta(minutes=5)
EVERY_SECONDS = 30
BATCH = 20
_TASKS: set[asyncio.Task[None]] = set()


@dataclass(frozen=True)
class Done:
    result: str


@dataclass(frozen=True)
class Later:
    """Done for now; run once more after `delay` (not an attempt)."""
    delay: timedelta
    result: str


@dataclass(frozen=True)
class Wait:
    """Another step must finish first: not an attempt."""


async def add(session: AsyncSession, consultation_id: uuid.UUID, kinds: tuple[str, ...]) -> None:
    """In the caller's transaction: the steps exist exactly when the booking or cancel does."""
    now = datetime.now(UTC)
    for kind in kinds:
        await session.execute(insert(ExpertBookingJob).values(
            id=uuid.uuid4(), consultation_id=consultation_id, kind=kind, status="pending", attempts=0,
            next_at=now, created_at=now, updated_at=now,
        ).on_conflict_do_nothing(index_elements=["consultation_id", "kind"]))


async def _waits_for(consultation_id: uuid.UUID, kinds: tuple[str, ...], this: str) -> bool:
    """True while one of `kinds` is on its first try. After that it no longer holds
    the others up: a failing calendar can't delay the client's event or the notices
    (they say what is true at the time)."""
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(ExpertBookingJob.kind, ExpertBookingJob.status, ExpertBookingJob.attempts).where(
                ExpertBookingJob.consultation_id == consultation_id))).all()
    return any(kind in kinds and kind != this and (status == "running" or (status == "pending" and attempts == 0))
               for kind, status, attempts in rows)


async def _status(consultation_id: uuid.UUID, kind: str) -> str | None:
    async with db_manager.session() as session:
        return (await session.execute(select(ExpertBookingJob.status).where(
            ExpertBookingJob.consultation_id == consultation_id, ExpertBookingJob.kind == kind))).scalar_one_or_none()


async def _meet_link(consultation_id: uuid.UUID) -> Done | Wait:
    # Not just the first try: a Meet link needs the expert's event, so this waits until
    # that step is done for good (made, skipped or given up), then never skips too early.
    if await _status(consultation_id, "expert_event") in ("pending", "running"):
        return Wait()
    if await _waits_for(consultation_id, ("client_event",), "meet_link"):
        return Wait()
    async with db_manager.session() as session:
        row = await session.get(ExpertConsultation, consultation_id)
        if row is None or row.status != "booked" or not row.google_event_id:
            return Done("skipped")
        url = row.meet_url
    if url is None:
        url = await google.read_meet_url(consultation_id)
        if url is None:
            raise RuntimeError("meet link still pending")
        await google.save_meet_url(consultation_id, url)
    await google.refresh_event_texts(consultation_id)
    return Done("linked")


async def _notify(consultation_id: uuid.UUID, kind: str) -> Done | Wait:
    # The Meet link holds the notices up only once the expert's event is settled: a
    # failing expert calendar must not keep both people waiting for their message.
    expert_settled = await _status(consultation_id, "expert_event") not in ("pending", "running")
    upstream = ("expert_event", "client_event", "meet_link") if expert_settled else ("expert_event", "client_event")
    if await _waits_for(consultation_id, upstream, kind):
        return Wait()
    async with db_manager.session() as session:
        row = await session.get(ExpertConsultation, consultation_id)
        expert = await session.get(Expert, row.expert_id) if row else None
        if row is None or expert is None or row.status != "booked":
            return Done("skipped")
        found = await details.load(session, row)
        meet = bool(row.meet_url)
        if kind == "notify_client":
            to, text = row.user_id, details.client_notice(found, bool(row.client_google_event_id), meet)
        else:
            to, text = expert.user_id, details.expert_notice(found, bool(row.google_event_id), meet)
    if not await _claim_send(consultation_id, kind):
        # Another worker is sending it, or a send was started and never recorded (a
        # crash, or no answer): it may have gone out, so it is not sent again.
        return Done("unknown")
    try:
        sent = await booked.notify([(to, text)])
    except (httpx.ConnectError, httpx.ConnectTimeout):
        await _set_result(consultation_id, kind, None)   # never reached wi-super-root: safe to retry
        raise
    except Exception:  # noqa: BLE001 - it may or may not have gone out: never twice
        logger.warning("booking notice outcome unknown", extra={"kind": kind, "consultation_id": str(consultation_id)})
        return Done("unknown")
    return Done("delivered" if sent[0] else "not delivered")


SENDING = "sending"


async def _claim_send(consultation_id: uuid.UUID, kind: str) -> bool:
    """Atomically mark the notice as being sent. False when it already was: two
    workers can never both get past this."""
    async with db_manager.session() as session:
        claimed = (await session.execute(update(ExpertBookingJob).where(
            ExpertBookingJob.consultation_id == consultation_id, ExpertBookingJob.kind == kind,
            ExpertBookingJob.result.is_(None),
        ).values(result=SENDING, updated_at=datetime.now(UTC)).returning(ExpertBookingJob.id))).first()
    return claimed is not None


async def _set_result(consultation_id: uuid.UUID, kind: str, value: str | None) -> None:
    """Committed before the send, so a crash after it leaves the mark behind."""
    async with db_manager.session() as session:
        await session.execute(update(ExpertBookingJob).where(
            ExpertBookingJob.consultation_id == consultation_id, ExpertBookingJob.kind == kind,
        ).values(result=value, updated_at=datetime.now(UTC)))


async def _run(kind: str, consultation_id: uuid.UUID) -> Done | Wait | Later:
    if kind == "expert_event":
        return Done(await google.create_event_for_consultation(consultation_id))
    if kind == "client_event":
        # After the expert's event, so the client's carries its Meet link when Google had one.
        if await _waits_for(consultation_id, ("expert_event",), kind):
            return Wait()
        return Done(await google.create_client_event(consultation_id))
    if kind == "meet_link":
        return await _meet_link(consultation_id)
    if kind in ("notify_client", "notify_expert"):
        return await _notify(consultation_id, kind)
    if kind in ("delete_expert_event", "delete_client_event"):
        return await _delete(consultation_id, kind)
    raise ValueError(kind)


RECHECK_AFTER = timedelta(minutes=5)
RECHECK = "recheck"


async def _delete(consultation_id: uuid.UUID, kind: str) -> Done | Later | Wait:
    """Delete by the fixed id, then once more a few minutes later: a create that timed
    out on our side can still finish at Google after the cancel (its thread runs on)."""
    create = "expert_event" if kind == "delete_expert_event" else "client_event"
    if await _status(consultation_id, create) == "running":
        return Wait()
    delete = google.delete_event_for_consultation if kind == "delete_expert_event" else google.delete_client_event
    outcome = await delete(consultation_id)
    async with db_manager.session() as session:
        first = (await session.execute(select(ExpertBookingJob.result).where(
            ExpertBookingJob.consultation_id == consultation_id, ExpertBookingJob.kind == kind))).scalar_one_or_none()
    if outcome != "skipped" and first != RECHECK:
        return Later(RECHECK_AFTER, RECHECK)
    return Done(outcome)


Runner = Callable[[str, uuid.UUID], Awaitable[Done | Wait | Later]]


async def _claim(now: datetime) -> list[tuple[uuid.UUID, str, uuid.UUID, int]]:
    async with db_manager.session() as session:
        # A step left running by a restart.
        await session.execute(update(ExpertBookingJob).where(
            ExpertBookingJob.status == "running", ExpertBookingJob.updated_at < now - STALE,
        ).values(status="pending", next_at=now, updated_at=now))
        rows = list((await session.execute(
            select(ExpertBookingJob).where(ExpertBookingJob.status == "pending", ExpertBookingJob.next_at <= now)
            .order_by(ExpertBookingJob.next_at).limit(BATCH).with_for_update(skip_locked=True)
        )).scalars())
        for row in rows:
            row.status, row.updated_at = "running", now
        return [(row.id, row.kind, row.consultation_id, row.attempts) for row in rows]


async def _finish(job_id: uuid.UUID, **values: object) -> None:
    async with db_manager.session() as session:
        await session.execute(update(ExpertBookingJob).where(ExpertBookingJob.id == job_id)
                              .values(updated_at=datetime.now(UTC), **values))


async def _one(job_id: uuid.UUID, kind: str, consultation_id: uuid.UUID, attempts: int, runner: Runner) -> None:
    try:
        outcome = await runner(kind, consultation_id)
    except Exception as error:  # noqa: BLE001 - recorded on the row and retried
        tries = attempts + 1
        gave_up = tries >= MAX_ATTEMPTS
        wait = min(FIRST_RETRY * 2 ** (tries - 1), LONGEST_RETRY)
        await _finish(job_id, status="failed" if gave_up else "pending", attempts=tries,
                      next_at=datetime.now(UTC) + wait, last_error=f"{type(error).__name__}: {error}"[:200])
        (logger.error if gave_up else logger.warning)(
            "booking step failed", extra={"kind": kind, "consultation_id": str(consultation_id),
                                          "attempt": tries, "gave_up": gave_up, "error": type(error).__name__})
        return
    if isinstance(outcome, Wait):
        await _finish(job_id, status="pending", next_at=datetime.now(UTC) + WAIT)
        return
    if isinstance(outcome, Later):
        await _finish(job_id, status="pending", next_at=datetime.now(UTC) + outcome.delay, result=outcome.result)
        return
    status = "skipped" if outcome.result == "skipped" else "done"
    await _finish(job_id, status=status, attempts=attempts + 1, result=outcome.result[:200])
    logger.info("booking step done", extra={"kind": kind, "consultation_id": str(consultation_id),
                                            "result": outcome.result if kind.startswith("notify") else status})


async def run_once(runner: Runner = _run) -> int:
    """Run every due step once; returns how many ran."""
    claimed = await _claim(datetime.now(UTC))
    await asyncio.gather(*(_one(*job, runner) for job in claimed))
    return len(claimed)


async def drain(rounds: int = 8) -> None:
    """Run until nothing is due now (a booking's steps wait for each other)."""
    for _ in range(rounds):
        if not await run_once():
            async with db_manager.session() as session:
                waiting = (await session.execute(select(ExpertBookingJob.id).where(
                    ExpertBookingJob.status == "pending",
                    ExpertBookingJob.next_at <= datetime.now(UTC) + WAIT).limit(1))).first()
            if waiting is None:
                return
            await asyncio.sleep(WAIT.total_seconds())


def _done(task: asyncio.Task[None]) -> None:
    _TASKS.discard(task)
    if not task.cancelled() and task.exception() is not None:
        logger.error("booking steps round failed", exc_info=task.exception())


def kick() -> None:
    """Right after a booking or cancel commits: start now instead of at the next round."""
    task = asyncio.create_task(drain())
    _TASKS.add(task)
    task.add_done_callback(_done)


async def run_loop() -> None:
    while True:
        await asyncio.sleep(EVERY_SECONDS)
        try:
            await run_once()
        except Exception:  # noqa: BLE001 - the loop outlives a bad round
            logger.error("booking steps round failed", exc_info=True)
