"""Delivery: firing due occurrences over WhatsApp. One pass of the worker
is reap -> claim -> (per occurrence) decide channel -> mark attempt
SENDING -> send -> record outcome.

The guarantees, and where each comes from:
  * two workers never send the same occurrence - FOR UPDATE SKIP LOCKED
    plus a lease (repository.claim_due);
  * a crash before the send starts is safe to retry - no attempt row
    exists yet, the reaper just clears the lease;
  * a crash/timeout AFTER the send started is never blindly resent - the
    attempt row is committed as SENDING before the HTTP call, so the
    reaper (or an Unknown result) flags it not_delivered/"unknown" and
    the user is told on their next message instead;
  * reminders already promised survive a delivery pause - paused sends
    claim nothing and drop nothing.
"""
import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from typing import Callable, List, NotRequired, Optional, Protocol, Sequence, Tuple, TypedDict

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.config import get_settings
from wi_common.db.models import Nudge, NudgeDeliveryAttempt, NudgeOccurrence, NudgePreference, NudgeStatusEvent
from wi_common.db.session import db_manager
from wi_meta import Rejected, ReplyButton, SendResult, Sent, Unknown

from . import presentation, telemetry
from . import repository as repo
from .config import get_config
from .lifecycle import ensure_next_occurrence
from .schemas import ButtonSpec
from .state_machine import FIREABLE, Event, apply

logger = logging.getLogger("wi_nudges.delivery")

# Meta's "re-engagement" error: a free-form message outside the 24h
# window. The next attempt must use a template.
WINDOW_CLOSED_CODES = frozenset({"131047"})
_RANK = {"sent": 1, "delivered": 2, "read": 3}


class Sender(Protocol):
    def send_reply_buttons(self, to_number: str, body: str, buttons: list[ReplyButton]) -> SendResult: ...
    def send_text_checked(self, to_number: str, body: str) -> SendResult: ...
    def send_template(
        self, to_number: str, name: str, language: str, body_params: list[str], button_payloads: list[str] | None = None,
    ) -> SendResult: ...


# A reminder fired more than this long after it was due is worth a warning
# (the worker is behind, or a send is stuck).
LAG_WARNING_SECONDS = 60


class SendPlan(TypedDict):
    """What _prepare decided for one claimed occurrence. outcome "silent" /
    "not_delivered" carry nothing else; "send" carries the rest, plus body
    (session channel) or params (template channel)."""

    outcome: str
    attempt_id: NotRequired[uuid.UUID]
    channel: NotRequired[str]
    template: NotRequired[str | None]
    to: NotRequired[str]
    buttons: NotRequired[list[ButtonSpec]]
    body: NotRequired[str]
    params: NotRequired[list[str]]
    # channel "agent" (a scheduled task): who it is for and what to ask.
    user_id: NotRequired[str]
    prompt: NotRequired[str]


@dataclass
class RunStats:
    paused: bool = False
    claimed: int = 0
    sent: int = 0
    retried: int = 0
    not_delivered: int = 0
    reaped: int = 0
    max_lag_seconds: float = 0.0


# ---------------------------------------------------------------- decisions

def _last_fire_attempt_no(attempts: Sequence[NudgeDeliveryAttempt]) -> int:
    return max((a.attempt_no for a in attempts if a.state in ("SENT", "UNKNOWN")), default=0)


def rejections_in_cycle(attempts: Sequence[NudgeDeliveryAttempt]) -> int:
    """Retryable rejections since the last attempt that actually fired -
    window-closed rejections don't count (they switch channel, not retry)."""
    last_fire = _last_fire_attempt_no(attempts)
    return sum(
        1 for a in attempts
        if a.state == "REJECTED" and a.attempt_no > last_fire and a.error_code not in WINDOW_CLOSED_CODES
    )


def session_window_open(prefs: NudgePreference, now: datetime, window_rejected: bool = False) -> bool:
    """Whether a free-form message can go out: the user messaged us less
    than the window length ago (less a safety margin) and Meta has not just
    refused a free-form send since. The one definition of the WhatsApp
    24-hour window - reminders and deadline suggestions both use it."""
    cfg = get_config()
    margin = timedelta(minutes=cfg.window_margin_minutes)
    window_open = (
        prefs.last_inbound_at is not None
        and now - prefs.last_inbound_at < timedelta(hours=cfg.window_hours) - margin
    )
    return window_open and not window_rejected


def choose_channel(
    prefs: NudgePreference, now: datetime, attempts: Sequence[NudgeDeliveryAttempt], kind: str,
) -> tuple[str | None, str | None]:
    """session (free-form buttons) inside the 24h window, an approved
    template outside it, or (None, None) when neither is possible."""
    cfg = get_config()
    last_fire = _last_fire_attempt_no(attempts)
    window_rejected = any(
        a.state == "REJECTED" and a.channel == "session" and a.attempt_no > last_fire
        and a.error_code in WINDOW_CLOSED_CODES for a in attempts
    )
    if session_window_open(prefs, now, window_rejected):
        return "session", None
    if cfg.templates_approved:
        return "template", cfg.template_event if kind == "event" else cfg.template_todo
    return None, None


async def delivery_enabled(session: AsyncSession) -> bool:
    """Env baseline AND no DB pause override - the override flips in
    seconds, without a redeploy."""
    if await repo.runtime_flag(session, "delivery_paused") is True:
        return False
    return get_settings().feature_flags.nudges_delivery_enabled


# ------------------------------------------------------------- fire records

async def mark_fired(
    session: AsyncSession, occurrence: NudgeOccurrence, nudge: Nudge, now: datetime,
    not_delivered_reason: str | None = None,
) -> None:
    """The occurrence has fired (delivered, or attempted-and-failed): it is
    OPEN until the user acts. Earlier unanswered occurrences of the same
    series become MISSED and the series' next occurrence is queued."""
    await _fire(session, (occurrence, nudge), now, not_delivered_reason, count_fire=True)


async def mark_fired_uncounted(session: AsyncSession, occurrence: NudgeOccurrence, nudge: Nudge, now: datetime) -> None:
    """mark_fired for a reminder that was never sent (the user turned
    proactive messages off): it opens without counting as a fire."""
    await _fire(session, (occurrence, nudge), now, None, count_fire=False)


async def _fire(
    session: AsyncSession, found: tuple[NudgeOccurrence, Nudge], now: datetime,
    not_delivered_reason: str | None, count_fire: bool,
) -> None:
    occurrence, nudge = found
    if occurrence.state not in FIREABLE:
        # The user closed or moved it while the send was in flight - the
        # attempt is still recorded by the caller, but there is nothing
        # left to fire.
        occurrence.claimed_by = None
        occurrence.lease_until = None
        return
    before = occurrence.state
    occurrence.state = apply(before, Event.FIRE)
    occurrence.fired_at = now
    if count_fire:
        occurrence.fire_count += 1
    occurrence.next_fire_at = None
    occurrence.claimed_by = None
    occurrence.lease_until = None
    if not_delivered_reason:
        occurrence.not_delivered = True
        occurrence.not_delivered_reason = not_delivered_reason
        occurrence.disclosed_at = None
    occurrence.version += 1
    await repo.mark_earlier_missed(session, occurrence, now)
    repo.audit(
        session, occurrence.user_id, "fired" if not not_delivered_reason else "fire_not_delivered", "worker",
        nudge.id, occurrence.id, before, occurrence.state, {"reason": not_delivered_reason} if not_delivered_reason else None,
    )
    if nudge.recurrence:
        await ensure_next_occurrence(session, nudge, occurrence, now)


# ---------------------------------------------------------------- worker pass

def _utcnow() -> datetime:
    return datetime.now(UTC)


def _digits(phone: str) -> str:
    return "".join(c for c in phone if c.isdigit())


async def reap(now: datetime) -> int:
    """Takes back claims whose lease expired (the worker crashed). If no
    send had started the occurrence is simply requeued; if one had, it is
    flagged "unknown" and never resent automatically."""
    reaped = 0
    async with db_manager.session() as session:
        for occurrence in await repo.expired_claims(session, now):
            attempts = await repo.attempts_for(session, occurrence.id)
            latest = attempts[-1] if attempts else None
            if latest is not None and latest.state == "SENDING":
                latest.state = "UNKNOWN"
                latest.error_code = "lease_expired"
                found = await repo.get_occurrence(session, occurrence.id, for_update=True)
                if found is not None:
                    await mark_fired(session, found[0], found[1], now, not_delivered_reason="unknown")
            else:
                occurrence.claimed_by = None
                occurrence.lease_until = None
            reaped += 1
    return reaped


async def claim(
    now: datetime, worker_id: str, lags: list[float] | None = None, *,
    due_before: datetime | None = None, occurrence_id: uuid.UUID | None = None,
) -> list[uuid.UUID]:
    """Claims due occurrences (see repository.claim_due for due_before and
    occurrence_id). If `lags` is given, each claimed occurrence's lateness
    (seconds past its scheduled fire time) is appended to it."""
    cfg = get_config()
    async with db_manager.session() as session:
        rows = await repo.claim_due(
            session, now, worker_id, cfg.lease_seconds, cfg.claim_batch_size,
            due_before=due_before, occurrence_id=occurrence_id,
        )
        late = [max((now - o.next_fire_at).total_seconds(), 0.0) for o in rows if o.next_fire_at]
        for seconds in late:
            telemetry.lateness.record(seconds)
        if lags is not None:
            lags.extend(late)
        return [o.id for o in rows]


async def _prepare(
    session: AsyncSession, occurrence_id: uuid.UUID, worker_id: str, now: datetime,
) -> SendPlan | None:
    """Decides what to send for one claimed occurrence and commits the
    attempt as SENDING. Returns the send plan, or None when there is
    nothing to send (already handled, or resolved without a send)."""
    cfg = get_config()
    found = await repo.get_occurrence(session, occurrence_id, for_update=True)
    if found is None:
        return None
    occurrence, nudge = found
    if occurrence.claimed_by != worker_id or occurrence.state not in FIREABLE:
        return None

    prefs = await repo.get_or_create_preferences(session, occurrence.user_id)
    if not repo.reminders_on(prefs):
        # Global opt-out blocks every proactive send; the reminder stays
        # open and visible in the list.
        await mark_fired_uncounted(session, occurrence, nudge, now)
        return {"outcome": "silent"}
    phone = await repo.get_user_phone(session, occurrence.user_id)
    if not phone:
        await mark_fired(session, occurrence, nudge, now, not_delivered_reason="no_phone")
        return {"outcome": "not_delivered"}

    attempts = await repo.attempts_for(session, occurrence.id)
    channel, template = choose_channel(prefs, now, attempts, nudge.kind)
    if channel is None:
        await mark_fired(session, occurrence, nudge, now, not_delivered_reason="template_unavailable")
        return {"outcome": "not_delivered"}

    privacy = nudge.privacy_mode or prefs.privacy_mode
    refire = occurrence.fire_count > 0
    late = now - occurrence.due_at > timedelta(minutes=cfg.late_label_after_minutes)
    due_text = presentation.format_when(occurrence.due_at, nudge.tz, now, zone=False) if (refire or late) else None
    buttons: list[ButtonSpec] = presentation.fire_buttons(nudge.kind, str(occurrence.id))
    attempt = repo.new_attempt(session, occurrence.id, len(attempts) + 1, channel, template)
    attempt.state = "SENDING"
    await session.flush()
    plan: SendPlan = {
        "outcome": "send", "attempt_id": attempt.id, "channel": channel, "template": template,
        "to": _digits(phone), "buttons": buttons,
    }
    if channel == "session" and nudge.kind == "task":
        # A scheduled task: wi-super-root runs the agent with the task's
        # text and sends the answer itself.
        plan["channel"], plan["user_id"], plan["prompt"] = "agent", str(occurrence.user_id), nudge.title
    elif channel == "session":
        plan["body"] = presentation.reminder_body(nudge.title, nudge.kind, privacy, due_text, refire or late)
    else:
        params = presentation.template_params(nudge.title, privacy)
        plan["params"] = params
    return plan


def run_agent_task(plan: SendPlan) -> SendResult:
    """Asks wi-super-root to run the agent for a scheduled task and send
    the answer. Same promises as a message send: a clear refusal is
    Rejected; anything uncertain (timeout, 5xx - the answer may have gone
    out) is Unknown, which is never blindly retried."""
    import httpx

    from wi_common.security.service_auth import service_headers

    cfg = get_config()
    try:
        response = httpx.post(
            f"{cfg.super_root_url}/internal/agent/run",
            json={"user_id": plan["user_id"], "prompt": plan["prompt"], "run_id": str(plan["attempt_id"])},
            headers=service_headers(), timeout=cfg.agent_task_timeout_seconds,
        )
    except httpx.TimeoutException:
        return Unknown("agent_timeout")
    except httpx.HTTPError as error:       # never connected: nothing ran
        return Rejected(None, "agent_unreachable", str(error)[:200], True)
    if response.status_code == 200:
        return Sent(response.json().get("wamid") or f"agent:{plan['attempt_id']}")
    if 400 <= response.status_code < 500:
        return Rejected(response.status_code, "agent_rejected", response.text[:200], False)
    return Unknown(f"agent_http_{response.status_code}")


def _send(sender: Sender, plan: SendPlan) -> SendResult:
    try:
        if plan["channel"] == "agent":
            return run_agent_task(plan)
        if plan["channel"] == "session":
            return sender.send_reply_buttons(plan["to"], plan["body"], [{"id": b.id, "title": b.title} for b in plan["buttons"]])
        cfg = get_config()
        template = plan["template"]
        if template is None:       # choose_channel always names one for "template"
            raise ValueError("template channel without a template name")
        return sender.send_template(plan["to"], template, cfg.template_language, plan["params"], [b.id for b in plan["buttons"]])
    except ValueError as error:           # our own pre-send validation: never reached Meta
        return Rejected(None, "invalid_message", str(error)[:200], False)
    except Exception as error:            # unexpected: we cannot tell whether it went out
        logger.warning("send failed unexpectedly; recorded as unknown", exc_info=True)
        return Unknown(type(error).__name__)


async def _record(
    occurrence_id: uuid.UUID, attempt_id: uuid.UUID, result: SendResult, now: datetime,
) -> str | None:
    """Writes one send outcome. Returns "sent", "retried", "not_delivered"
    (or None if the rows are gone) so the caller can count it AFTER the
    transaction committed. Idempotent: safe to run again after an
    uncertain failure (mark_fired is a no-op once the occurrence left
    SCHEDULED/SNOOZED, and the attempt fields are simply reassigned)."""
    cfg = get_config()
    async with db_manager.session() as session:
        found = await repo.get_occurrence(session, occurrence_id, for_update=True)
        attempt = await session.get(NudgeDeliveryAttempt, attempt_id)
        if found is None or attempt is None:
            return None
        occurrence, nudge = found
        if isinstance(result, Sent):
            attempt.state, attempt.wamid, attempt.sent_at = "SENT", result.wamid, now
            await mark_fired(session, occurrence, nudge, now)
            return "sent"
        if isinstance(result, Unknown):
            attempt.state, attempt.error_code, attempt.error_message = "UNKNOWN", "unknown", result.reason
            await mark_fired(session, occurrence, nudge, now, not_delivered_reason="unknown")
            return "not_delivered"
        attempt.state, attempt.error_code = "REJECTED", result.code
        attempt.error_message, attempt.retryable = result.message[:500], result.retryable
        await session.flush()
        attempts = await repo.attempts_for(session, occurrence.id)
        if result.code in WINDOW_CLOSED_CODES:
            occurrence.claimed_by, occurrence.lease_until, occurrence.next_fire_at = None, None, now
            return "retried"
        used = rejections_in_cycle(attempts)
        if result.retryable and used <= len(cfg.retry_backoff_seconds):
            occurrence.claimed_by, occurrence.lease_until = None, None
            occurrence.next_fire_at = now + timedelta(seconds=cfg.retry_backoff_seconds[used - 1])
            return "retried"
        await mark_fired(session, occurrence, nudge, now, not_delivered_reason=f"rejected:{result.code}")
        return "not_delivered"


# Pauses between attempts to record a send's outcome. The message id is only
# in memory once Meta has accepted the send, so a database blip right then
# must not be allowed to turn a delivered reminder into a false "unknown".
_RECORD_RETRY_DELAYS = (0.2, 1.0)


async def _record_with_retry(
    occurrence_id: uuid.UUID, attempt_id: uuid.UUID, result: SendResult, clock: Callable[[], datetime],
    stats: RunStats,
) -> None:
    last_error: BaseException | None = None
    for delay in (0.0, *_RECORD_RETRY_DELAYS):
        if delay:
            await asyncio.sleep(delay)
        try:
            outcome = await _record(occurrence_id, attempt_id, result, clock())
        except Exception as error:
            last_error = error
            logger.warning("recording a send outcome failed - retrying", exc_info=True,
                           extra={"occurrence_id": str(occurrence_id)})
            continue
        if outcome:
            setattr(stats, outcome, getattr(stats, outcome) + 1)
            telemetry.sends.add(1, {"outcome": outcome})
        return
    telemetry.sends.add(1, {"outcome": "unrecorded"})
    # Still unrecorded: the attempt stays SENDING, so the reaper will flag
    # it "unknown" when its lease expires. The wamid is logged so a person
    # can reconcile it.
    logger.error(
        "nudge send outcome could not be recorded",
        exc_info=last_error,
        extra={"occurrence_id": str(occurrence_id),
               "wamid": result.wamid if isinstance(result, Sent) else None,
               "outcome": type(result).__name__},
    )


async def deliver_one(
    sender: Sender, occurrence_id: uuid.UUID, worker_id: str, clock: Callable[[], datetime], stats: RunStats,
) -> None:
    async with db_manager.session() as session:
        plan = await _prepare(session, occurrence_id, worker_id, clock())
    if plan is None:
        return
    if plan["outcome"] == "silent":
        return
    if plan["outcome"] == "not_delivered":
        stats.not_delivered += 1
        return
    result = await asyncio.to_thread(_send, sender, plan)
    await _record_with_retry(occurrence_id, plan["attempt_id"], result, clock, stats)


async def run_once(
    sender: Sender, worker_id: str, now: datetime | None = None, *, grace_seconds: float = 0.0,
) -> RunStats:
    """One worker pass. Skips everything while delivery is paused.

    grace_seconds > 0 makes it a sweep (Cloud Tasks mode): only reminders
    due more than that long ago are claimed, the rest belong to their tasks.

    `now` pins the clock for tests; in production every timestamp is read
    fresh when it is written, so a long pass doesn't skew fired_at or the
    retry backoff. Sends within the claimed batch run concurrently (bounded
    by NUDGES_SEND_CONCURRENCY) - sequential sends at real Meta latency
    cannot meet the "100 due together, p95 under 60s" target.
    """
    clock: Callable[[], datetime] = (lambda: now) if now is not None else _utcnow
    pass_start = clock()
    stats = RunStats()
    async with db_manager.session() as session:
        if not await delivery_enabled(session):
            stats.paused = True
            return stats
    stats.reaped = await reap(pass_start)
    lags: list[float] = []
    due_before = pass_start - timedelta(seconds=grace_seconds) if grace_seconds else None
    ids = await claim(pass_start, worker_id, lags, due_before=due_before)
    stats.claimed = len(ids)
    if lags:
        stats.max_lag_seconds = max(lags)
        if stats.max_lag_seconds > LAG_WARNING_SECONDS:
            logger.warning(
                "nudge delivery is running late",
                extra={"worker_id": worker_id, "max_lag_seconds": round(stats.max_lag_seconds), "claimed": len(ids)},
            )
    semaphore = asyncio.Semaphore(get_config().send_concurrency)

    async def one(occurrence_id: uuid.UUID) -> None:
        async with semaphore:
            try:
                await deliver_one(sender, occurrence_id, worker_id, clock, stats)
            except Exception:
                # The lease will expire and the reaper requeues it; one bad
                # row must not stop the rest of the batch.
                logger.error("nudge delivery failed unexpectedly", exc_info=True,
                             extra={"occurrence_id": str(occurrence_id)})

    await asyncio.gather(*(one(occurrence_id) for occurrence_id in ids))
    return stats


async def fire_occurrence(sender: Sender, occurrence_id: uuid.UUID, now: datetime | None = None) -> str:
    """A Cloud Task says this occurrence is due: send it if it really is.

    Same claim-once path as the worker, so a duplicate or stale task (moved,
    snoozed, already sent, being sent by the sweep) changes nothing.
    Returns the outcome for the response and the wi.nudges.fires metric:
    "paused", "not_due", or delivery's own "sent" / "retried" /
    "not_delivered" / "silent". Raises on an unexpected error so Cloud
    Tasks retries; the claim's lease keeps a retry from sending twice."""
    clock: Callable[[], datetime] = (lambda: now) if now is not None else _utcnow
    async with db_manager.session() as session:
        if not await delivery_enabled(session):
            outcome = "paused"            # stays due; the sweep sends it after the pause
            telemetry.fires.add(1, {"outcome": outcome})
            return outcome
    worker_id = f"cloud-task:{occurrence_id.hex[:12]}"
    ids = await claim(clock(), worker_id, occurrence_id=occurrence_id)
    if not ids:
        outcome = "not_due"
        telemetry.fires.add(1, {"outcome": outcome})
        return outcome
    stats = RunStats()
    await deliver_one(sender, occurrence_id, worker_id, clock, stats)
    outcome = next((name for name in ("sent", "retried", "not_delivered") if getattr(stats, name)), "silent")
    telemetry.fires.add(1, {"outcome": outcome})
    return outcome


async def repair_series(now: datetime | None = None) -> int:
    """Safety net: an active recurring series with no live occurrence gets
    its next one (a missed insert must never silently end a series)."""
    now = now or _utcnow()
    repaired = 0
    async with db_manager.session() as session:
        for nudge in await repo.nudges_without_future_occurrence(session):
            latest = await repo.latest_occurrence_of(session, nudge.id)
            if latest is not None and await ensure_next_occurrence(session, nudge, latest, now) is not None:
                repaired += 1
    return repaired


# ------------------------------------------------------------ status webhooks

async def apply_status(
    wamid: str, status: str, timestamp: datetime | None, error_code: str | None = None,
    error_message: str | None = None,
) -> bool:
    """Applies a Meta delivery-status event. Monotonic: sent < delivered <
    read, and a stale or duplicate event never moves an attempt backward.
    `failed` is recorded unless the message was already delivered, and
    marks the occurrence not_delivered so it is disclosed to the user.
    Returns False for a wamid that isn't a nudge or deadline-suggestion send."""
    async with db_manager.session() as session:
        attempt = await repo.attempt_by_wamid(session, wamid)
        if attempt is None:
            return await _apply_suggestion_status(session, StatusEvent(wamid, status, timestamp, error_code, error_message))
        if status == "failed":
            if attempt.wa_status in ("delivered", "read"):
                return True
            attempt.wa_status, attempt.wa_status_at = "failed", timestamp
            attempt.error_code = attempt.error_code or (str(error_code) if error_code else None)
            attempt.error_message = attempt.error_message or error_message
            found = await repo.get_occurrence(session, attempt.occurrence_id, for_update=True)
            if found is not None and not found[0].not_delivered:
                occurrence = found[0]
                occurrence.not_delivered = True
                occurrence.not_delivered_reason = f"meta_failed:{error_code}" if error_code else "meta_failed"
                occurrence.disclosed_at = None
                occurrence.version += 1
                repo.audit(session, occurrence.user_id, "status_failed", "system", occurrence.nudge_id, occurrence.id)
            return True
        rank = _RANK.get(status)
        if rank is None:
            return True
        if rank > _RANK.get(attempt.wa_status or "", 0):
            attempt.wa_status, attempt.wa_status_at = status, timestamp
        return True


_last_lookup_warning = float("-inf")


@dataclass(frozen=True)
class StatusEvent:
    """One Meta delivery-status event for a message Wi sent."""
    wamid: str
    status: str
    timestamp: datetime | None
    error_code: str | None = None
    error_message: str | None = None


async def _apply_suggestion_status(session: AsyncSession, event: StatusEvent) -> bool:
    """A message id that is not a reminder may be a deadline suggestion's.
    Always checked (a question already in flight must be reconciled even after
    the feature is switched off), but isolated in a savepoint so a database
    that lacks the table can never break status handling for reminders."""
    from .deadlines import sender as deadline_sender

    try:
        async with session.begin_nested():
            return await deadline_sender.apply_status(session, event)
    except DBAPIError:
        # Most likely the migration has not run yet. Every delivery status of every
        # message comes through here, so say it once a minute, without a traceback.
        global _last_lookup_warning
        if time.monotonic() - _last_lookup_warning > 60:
            _last_lookup_warning = time.monotonic()
            logger.warning("could not look up a deadline suggestion for a delivery status - has the migration run?")
        return False


# Failed-status events are kept this long, applied or not, then pruned.
STATUS_EVENT_RETENTION = timedelta(days=3)


async def record_status(
    wamid: str, status: str, timestamp: datetime | None, error_code: str | None = None,
    error_message: str | None = None,
) -> bool:
    """Entry point for a delivery-status webhook.

    sent/delivered/read are cosmetic and applied directly. `failed` is what
    marks a reminder not delivered (and gets it disclosed), so it is stored
    BEFORE it is applied: if applying fails, or the status raced ahead of
    the worker committing the message id, the event is not lost - the
    worker's sweep (apply_pending_status_events) applies it once its
    attempt exists. Returns whether a nudge attempt was matched now.
    """
    if status != "failed":
        return await apply_status(wamid, status, timestamp, error_code, error_message)
    async with db_manager.session() as session:
        await session.execute(
            pg_insert(NudgeStatusEvent).values(
                wamid=wamid, status="failed", error_code=error_code, error_message=error_message, occurred_at=timestamp,
            ).on_conflict_do_nothing(constraint="uq_nudge_status_event")
        )
    applied = await apply_status(wamid, status, timestamp, error_code, error_message)
    if applied:
        async with db_manager.session() as session:
            await session.execute(
                update(NudgeStatusEvent).where(
                    NudgeStatusEvent.wamid == wamid, NudgeStatusEvent.status == "failed",
                    NudgeStatusEvent.applied_at.is_(None),
                ).values(applied_at=_utcnow())
            )
    return applied


async def apply_pending_status_events(now: datetime | None = None, limit: int = 100) -> int:
    """The sweep: applies stored failed-status events that haven't matched
    an attempt yet, and prunes old ones. Returns how many it applied."""
    now = now or _utcnow()
    async with db_manager.session() as session:
        pending = (await session.execute(
            select(NudgeStatusEvent).where(NudgeStatusEvent.applied_at.is_(None))
            .order_by(NudgeStatusEvent.received_at).limit(limit)
        )).scalars().all()
        events = [(e.id, e.wamid, e.occurred_at, e.error_code, e.error_message) for e in pending]
    applied = 0
    for event_id, wamid, occurred_at, error_code, error_message in events:
        try:
            if await apply_status(wamid, "failed", occurred_at, error_code, error_message):
                async with db_manager.session() as session:
                    await session.execute(
                        update(NudgeStatusEvent).where(NudgeStatusEvent.id == event_id).values(applied_at=now)
                    )
                applied += 1
        except Exception:
            logger.error("applying a stored status event failed", exc_info=True, extra={"wamid": wamid})
    async with db_manager.session() as session:
        await session.execute(delete(NudgeStatusEvent).where(NudgeStatusEvent.received_at < now - STATUS_EVENT_RETENTION))
    return applied

