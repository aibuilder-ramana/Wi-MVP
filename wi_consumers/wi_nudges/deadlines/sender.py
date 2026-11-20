"""Asks the user the one question, safely. The order is what makes it
crash-safe:

  1. claim    pick a row, check the user-level rules, create the pending
              action (what a "yes" resolves) and mark the row OPEN/SENDING
  2. commit   - only now does anything leave the building
  3. send     call Meta
  4. record   SENT + message id, or the failure

A crash after step 2 leaves a row OPEN/SENDING whose pending action
exists, so a "yes" to a message that DID arrive still works. When the
lease runs out the outcome is UNKNOWN and the question is never resent.
A definite rejection cancels the pending action and, if Meta says the
24-hour window is closed, puts the row back to wait for the user's next
message.
"""
import asyncio
import logging
import time as time_module
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Protocol, TypedDict
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.config import get_settings
from wi_common.db.models import (
    DeadlineSuggestion,
    NudgePreference,
    PendingActionStatus,
    PendingAgentAction,
    SuggestionDelivery,
    SuggestionStatus,
    User,
)
from wi_common.db.session import db_manager
from wi_meta import Rejected, SendResult, Sent, Unknown

from .. import delivery, payloads
from .. import repository as repo
from ..commitments import store as commit_store
from ..commitments import texts as commit_texts
from ..config import NudgesConfig, get_config
from ..time_rules import localize, to_local
from . import eligibility, store, texts
from .plan import ReminderPlan, plan_for, zone_is_confirmed, zone_label

logger = logging.getLogger("wi_nudges.deadlines.sender")

S = SuggestionStatus
D = SuggestionDelivery
COMMITMENT = "commitment"


def _enabled_for(category: str, phone: str) -> bool:
    flags = get_settings().feature_flags
    if category == COMMITMENT:
        return flags.nudges_commitments_enabled_for(phone) and flags.nudges_commitments_send_enabled
    return flags.nudges_deadlines_enabled_for(phone) and flags.nudges_deadlines_send_enabled


def _daily_cap(category: str) -> int:
    cfg = get_config()
    return cfg.commitment_daily_cap if category == COMMITMENT else cfg.deadline_daily_cap


class Sender(Protocol):
    def send_text_checked(self, to_number: str, body: str) -> SendResult: ...
    def send_template(
        self, to_number: str, name: str, language: str, body_params: list[str], button_payloads: list[str] | None = None,
    ) -> SendResult: ...


class SendPlan(TypedDict):
    """What _prepare hands to the send step, after committing the claim."""

    id: uuid.UUID
    channel: str  # "session" | "template"
    to: str  # digits only
    body: str
    pending_id: str
    params: list[str]
    category: str
    sensitive: bool
    disclose: bool


@dataclass
class SendStats:
    considered: int = 0
    sent: int = 0
    held: int = 0
    held_reasons: dict[str, int] = field(default_factory=dict)
    expired: int = 0
    retried: int = 0
    failed: int = 0
    unknown: int = 0


def _utcnow() -> datetime:
    return datetime.now(UTC)


_HOLD_LOG_EVERY = 600.0
_hold_logged: dict[tuple[uuid.UUID, str], float] = {}


def _hold(stats: SendStats, row: DeadlineSuggestion, reason: str, detail: str = "") -> None:
    """A suggestion that is waiting, and why. Holding is normal (outside the send
    hours, the daily limit, the 24-hour window), but silent holds made "why was I
    not asked?" impossible to answer from the logs, so each distinct reason is
    logged once per row every ten minutes. Ids and reasons only, never content."""
    stats.held += 1
    stats.held_reasons[reason] = stats.held_reasons.get(reason, 0) + 1
    key = (row.id, reason)
    now = time_module.monotonic()
    if now - _hold_logged.get(key, float("-inf")) >= _HOLD_LOG_EVERY:
        _hold_logged[key] = now
        logger.info("deadline suggestion held id=%s user_id=%s reason=%s %s", row.id, row.user_id, reason, detail)


def _cancel_pending(session: AsyncSession, pending: PendingAgentAction | None) -> None:
    if pending is not None and pending.status == PendingActionStatus.PENDING:
        pending.status = PendingActionStatus.CANCELLED


async def _pending_for(session: AsyncSession, row: DeadlineSuggestion) -> PendingAgentAction | None:
    return await session.get(PendingAgentAction, row.pending_action_id) if row.pending_action_id else None


def _back_to_waiting(row: DeadlineSuggestion) -> None:
    row.status, row.delivery_state = S.PENDING.value, D.NOT_SENT.value
    row.claimed_by = row.lease_until = row.pending_action_id = row.expires_at = None
    row.version += 1


# ------------------------------------------------------------------ claim

@dataclass(frozen=True)
class _Claim:
    """One suggestion being claimed for sending, with what every check on it reads."""
    session: AsyncSession
    row: DeadlineSuggestion
    prefs: NudgePreference
    user_id: uuid.UUID
    now: datetime
    stats: SendStats
    cfg: NudgesConfig


async def _may_ask(claim: _Claim, user: User | None) -> bool:
    """Whether this suggestion may be asked at all. When not, the row is
    held (stays PENDING) or closed, and False is returned."""
    session, row, prefs, user_id, now, stats, cfg = (
        claim.session, claim.row, claim.prefs, claim.user_id, claim.now, claim.stats, claim.cfg,
    )
    if user is None or not user.phone_number or not _enabled_for(row.category, user.phone_number):
        _hold(stats, row, "not_enabled_for_user", "flags or allowlist")
        return False
    if not repo.reminders_on(prefs):
        _hold(stats, row, "not_opted_in")
        return False
    if not await commit_store.has_active_connection(session, user_id):
        # Gmail needs re-authorising (a disconnected account was already withdrawn by the sweep):
        # freeze - nothing is asked about mail we can no longer vouch for, and nothing is lost.
        _hold(stats, row, "source_needs_reauth")
        return False
    if await commit_store.is_suppressed(session, user_id, row.category):
        row.status, row.suppressed_reason, row.answered_at = S.SUPPRESSED.value, "category_off", now
        row.version += 1
        return False
    if row.category == COMMITMENT and row.email_received_at is not None and (
        now - row.email_received_at >= timedelta(days=cfg.commitment_max_age_days)
    ):
        row.status, row.last_error_code, row.answered_at = S.EXPIRED.value, "stale", now
        row.version += 1
        stats.expired += 1
        return False
    # No receive time recorded: it can't be shown to be new mail, so it
    # is treated like the initial backfill and never sent.
    if row.email_received_at is None or not await eligibility.source_received_after_discovery_started(
        session, row.user_id, row.source_id, row.email_received_at,
    ):
        row.status = S.SUPPRESSED.value
        row.suppressed_reason = "before_discovery"
        row.answered_at = now
        row.version += 1
        logger.info(
            "deadline suggestion suppressed id=%s user_id=%s reason=before_discovery",
            row.id, row.user_id,
        )
        return False
    return True


async def _good_time(claim: _Claim, tz_name: str) -> bool:
    """Whether now is a good moment to ask: inside send hours, no other open
    question, not mid-conversation, under the daily cap. When not, the row
    is held and False is returned."""
    session, row, prefs, user_id, now, stats, cfg = (
        claim.session, claim.row, claim.prefs, claim.user_id, claim.now, claim.stats, claim.cfg,
    )
    local = to_local(now, tz_name)
    confirmed = zone_is_confirmed(prefs, tz_name)
    start_hour, end_hour = (
        (cfg.deadline_send_start_hour, cfg.deadline_send_end_hour) if confirmed
        else (cfg.deadline_unconfirmed_tz_start_hour, cfg.deadline_unconfirmed_tz_end_hour)
    )
    if not (start_hour <= local.hour < end_hour):
        _hold(stats, row, "outside_send_hours", f"local_time={local:%H:%M} tz={tz_name} tz_confirmed={confirmed} allowed={start_hour}-{end_hour}")
        return False
    if await store.has_open(session, user_id, now) or await repo.live_pending(session, user_id, now):
        # One open question per user, across types and across everything else Wi may be waiting on
        # (an email draft, a reminder confirmation): a bare "yes" must mean exactly one thing.
        _hold(stats, row, "another_question_open")
        return False
    idle = cfg.deadline_conversation_idle_seconds
    if idle and prefs.last_inbound_at is not None and 0 <= (now - prefs.last_inbound_at).total_seconds() < idle:
        # They are in the middle of a conversation with Wi: wait for a gap, never cut in.
        _hold(stats, row, "conversation_active", f"seconds_since_their_message={(now - prefs.last_inbound_at).total_seconds():.0f}")
        return False
    day_start = localize(datetime.combine(local.date(), time(0)), ZoneInfo(tz_name))
    cap = _daily_cap(row.category)
    if await store.asked_since(session, user_id, day_start, row.category) >= cap:
        _hold(stats, row, "daily_limit", f"category={row.category} cap={cap}")
        return False
    return True


async def _compose(claim: _Claim, due: date, plan: ReminderPlan, tz_name: str) -> tuple[str, list[str], bool, bool]:
    """(question, template params, templates usable, disclose) for this row."""
    session, row, prefs, user_id, cfg = claim.session, claim.row, claim.prefs, claim.user_id, claim.cfg
    zone = zone_label(prefs, tz_name)
    commitment = row.category == COMMITMENT
    disclose = commitment and await commit_store.needs_disclosure(session, user_id, COMMITMENT)
    if commitment:
        parts: dict[str, Any] = dict(
            sent=commit_texts.sent_day(row.email_received_at, tz_name), counterparty=row.counterparty_display,
            subject=row.subject, evidence=row.evidence, due=due, plan=plan, zone=zone, sensitive=row.sensitive,
        )
        question = commit_texts.question(phrase=row.date_assumption, disclose=disclose, **parts)
        params = commit_texts.template_params(**parts)
        templates_ok = cfg.commitment_templates_approved
    else:
        alt = texts.parse_alt(row.due_expression)
        if alt is not None:
            # Ambiguous numeric date: asked as "1 or 2" in a plain session message only (a
            # template has no wording for it), so a closed 24h window holds it.
            question = texts.choose_question(row.kind, row.date_assumption, min(due, alt), max(due, alt), row.sender_display, row.amount_text)
            params, templates_ok = [], False
        else:
            question = texts.question(row.kind, due, plan, zone, row.date_assumption, row.sender_display, row.amount_text)
            params = texts.template_params(row.kind, due, plan, zone)
            templates_ok = cfg.deadline_templates_approved
    return question, params, templates_ok, disclose


async def _prepare(suggestion_id: uuid.UUID, user_id: uuid.UUID, worker_id: str, now: datetime, stats: SendStats) -> SendPlan | None:
    """Step 1-2. Returns the send plan after COMMITTING the claim, or None
    (the row stays PENDING and waits, or was closed)."""
    cfg = get_config()
    async with db_manager.session() as session:
        await store.lock_user(session, user_id)
        row = await store.get(session, suggestion_id, for_update=True)
        if row is None or row.status != S.PENDING.value or row.delivery_state != D.NOT_SENT.value:
            return None

        if row.attempt_count and row.last_attempt_at:
            backoff = cfg.deadline_retry_backoff_seconds
            wait = backoff[min(row.attempt_count, len(backoff)) - 1] if backoff else 0
            if now < row.last_attempt_at + timedelta(seconds=wait) and row.last_error_code not in delivery.WINDOW_CLOSED_CODES:
                _hold(stats, row, "retry_backoff", f"attempts={row.attempt_count}")
                return None

        user = await session.get(User, user_id)
        prefs = await repo.get_or_create_preferences(session, user_id)
        claim = _Claim(session, row, prefs, user_id, now, stats, cfg)
        if not await _may_ask(claim, user):
            return None
        if user is None or not user.phone_number:      # _may_ask held the row otherwise
            raise RuntimeError("_may_ask passed a deadline for a user with no phone number")

        due, tz_name = row.due_date, row.tz or prefs.timezone
        plan = plan_for(row.kind, due, now, tz_name, cfg) if due and tz_name else None
        if plan is None or due is None or tz_name is None:
            row.status, row.last_error_code, row.answered_at = S.EXPIRED.value, "no_time_left", now
            row.version += 1
            stats.expired += 1
            return None

        if not await _good_time(claim, tz_name):
            return None

        window_rejected = (
            row.last_error_code in delivery.WINDOW_CLOSED_CODES
            and (prefs.last_inbound_at is None or (row.last_attempt_at is not None and prefs.last_inbound_at <= row.last_attempt_at))
        )
        question, params, templates_ok, disclose = await _compose(claim, due, plan, tz_name)
        if delivery.session_window_open(prefs, now, window_rejected):
            channel = "session"
        elif templates_ok:
            channel = "template"
        else:
            last = f"{prefs.last_inbound_at:%Y-%m-%d %H:%MZ}" if prefs.last_inbound_at else "never"
            _hold(stats, row, "whatsapp_window_closed", f"last_message_from_user={last}")
            return None

        expires_at = now + timedelta(hours=cfg.deadline_suggestion_ttl_hours)
        pending = repo.add_pending(
            session, user_id, texts.NUDGE_PENDING_KIND,
            {"suggestion_id": str(row.id), "label": "reminder", "question": question}, expires_at,
        )
        await session.flush()
        row.status, row.delivery_state = S.OPEN.value, D.SENDING.value
        row.claimed_by, row.lease_until = worker_id, now + timedelta(seconds=cfg.deadline_lease_seconds)
        row.attempt_count += 1
        row.last_attempt_at, row.expires_at = now, expires_at
        row.pending_action_id, row.remind_at = pending.id, plan.remind_at
        row.version += 1
        plan_out: SendPlan = {
            "id": row.id, "channel": channel, "to": "".join(c for c in user.phone_number if c.isdigit()),
            "body": question, "pending_id": str(pending.id), "params": params, "category": row.category,
            "sensitive": row.sensitive, "disclose": disclose,
        }
    return plan_out


def _send(sender: Sender, plan: SendPlan) -> SendResult:
    cfg = get_config()
    try:
        if plan["channel"] == "session":
            return sender.send_text_checked(plan["to"], plan["body"])
        if plan["category"] == COMMITMENT:
            # Quick replies: Yes, remind me / No thanks / Don't suggest again.
            buttons = [payloads.encode("cf", plan["pending_id"], arg) for arg in ("y", "n", "s")]
            name = cfg.template_commitment_generic if plan["sensitive"] else cfg.template_commitment_suggestion
        else:
            buttons = [payloads.encode("cf", plan["pending_id"], arg) for arg in ("y", "n", "d")]
            name = cfg.template_deadline_suggestion
        return sender.send_template(plan["to"], name, cfg.template_language, plan["params"], buttons)
    except ValueError as error:           # our own pre-send validation: never reached Meta
        return Rejected(None, "invalid_message", str(error)[:200], False)
    except Exception as error:  # noqa: BLE001 - we cannot tell whether it went out
        return Unknown(type(error).__name__)


# ----------------------------------------------------------------- record

async def _record(suggestion_id: uuid.UUID, result: SendResult, now: datetime) -> str | None:
    cfg = get_config()
    async with db_manager.session() as session:
        row = await store.get(session, suggestion_id, for_update=True)
        if row is None:
            return None
        if isinstance(result, Sent):
            row.delivery_state, row.wamid, row.sent_at = D.SENT.value, result.wamid, now
            row.claimed_by = row.lease_until = None
            row.last_error_code = row.last_error_message = None
            row.version += 1
            return "sent"
        if row.status != S.OPEN.value:
            # The user answered while the send was still in flight, so the
            # question demonstrably reached them: settle the delivery state and
            # leave the answer alone (a failure here must not undo an acceptance).
            row.delivery_state = D.SENT.value
            row.claimed_by = row.lease_until = None
            row.version += 1
            return None
        if isinstance(result, Unknown):
            # Never resent: the message may have arrived, and the pending action stays so a reply still works.
            row.delivery_state, row.last_error_code, row.last_error_message = D.UNKNOWN.value, "unknown", result.reason
            row.claimed_by = row.lease_until = None
            row.version += 1
            return "unknown"
        row.last_error_code, row.last_error_message = result.code, result.message[:500]
        _cancel_pending(session, await _pending_for(session, row))
        if result.code in delivery.WINDOW_CLOSED_CODES:
            _back_to_waiting(row)               # waits for the user's next message
            return "retried"
        if result.retryable and row.attempt_count <= len(cfg.deadline_retry_backoff_seconds):
            _back_to_waiting(row)               # backoff is enforced from last_attempt_at
            return "retried"
        row.status, row.delivery_state, row.claimed_by, row.lease_until = S.FAILED.value, D.FAILED.value, None, None
        row.version += 1
        return "failed"


_RECORD_RETRY_DELAYS = (0.2, 1.0)


async def _record_with_retry(
    suggestion_id: uuid.UUID, result: SendResult, clock: Callable[[], datetime], stats: SendStats,
) -> None:
    last_error: BaseException | None = None
    for delay in (0.0, *_RECORD_RETRY_DELAYS):
        if delay:
            await asyncio.sleep(delay)
        try:
            outcome = await _record(suggestion_id, result, clock())
        except Exception as error:
            last_error = error
            logger.warning("recording a suggestion send failed - retrying", exc_info=True)
            continue
        if outcome:
            setattr(stats, outcome, getattr(stats, outcome) + 1)
        return
    # Still unrecorded: the row stays SENDING and the reaper makes it UNKNOWN when the lease expires.
    logger.error(
        "deadline suggestion send outcome could not be recorded", exc_info=last_error,
        extra={"suggestion_id": str(suggestion_id), "wamid": result.wamid if isinstance(result, Sent) else None},
    )


async def deliver_one(sender: Sender, candidate: DeadlineSuggestion, worker_id: str, clock: Callable[[], datetime], stats: SendStats) -> None:
    stats.considered += 1
    plan = await _prepare(candidate.id, candidate.user_id, worker_id, clock(), stats)
    if plan is None:
        return
    result = await asyncio.to_thread(_send, sender, plan)
    await _record_with_retry(plan["id"], result, clock, stats)
    if plan["disclose"] and isinstance(result, (Sent, Unknown)):
        # The one-time "I noticed this in an email you sent" line went out (or may have): never repeat it.
        try:
            async with db_manager.session() as session:
                await commit_store.mark_disclosed(session, candidate.user_id, COMMITMENT, clock())
        except Exception:
            logger.warning("could not record the commitment disclosure", exc_info=True)


# ------------------------------------------------------------------ sweeps

async def reap(now: datetime) -> int:
    """Rows still SENDING after their lease ran out: the worker died between
    committing the claim and recording the outcome. A question nobody answered
    is UNKNOWN (never resent; its pending action stays so a reply still works);
    one that was answered obviously arrived."""
    reaped = 0
    async with db_manager.session() as session:
        for row in await store.sending_expired(session, now):
            if row.status == S.OPEN.value:
                row.delivery_state, row.last_error_code = D.UNKNOWN.value, "lease_expired"
            else:
                row.delivery_state = D.SENT.value
            row.claimed_by = row.lease_until = None
            row.version += 1
            reaped += 1
    return reaped


async def expire(now: datetime) -> int:
    """Questions past their lifetime, and rows whose deadline has passed.
    The pending action expires with the suggestion."""
    expired = 0
    async with db_manager.session() as session:
        for row in await store.due_for_expiry(session, now):
            pending = await _pending_for(session, row)
            if pending is not None and pending.status == PendingActionStatus.PENDING:
                pending.status = PendingActionStatus.EXPIRED
            row.status, row.answered_at = S.EXPIRED.value, now
            row.last_error_code = row.last_error_code or ("no_reply" if row.expires_at else "deadline_passed")
            row.version += 1
            expired += 1
        await commit_store.withdraw_disconnected(session, now)
    return expired


_STATUS_RANK = {"sent": 1, "delivered": 2, "read": 3}


async def apply_status(session: AsyncSession, event: delivery.StatusEvent) -> bool:
    """A Meta delivery status for a suggestion's message. Monotonic, like
    reminders: sent < delivered < read, and a `failed` that arrives after
    `delivered`/`read` changes nothing. A failure for a question the user has
    not answered means it did not reach them, so it is cancelled and either
    waits for the window or fails for good. Returns False for a wamid that
    isn't a suggestion's."""
    status, error_code = event.status, event.error_code
    row = await store.by_wamid(session, event.wamid)
    if row is None:
        return False
    row = await store.get(session, row.id, for_update=True)
    if row is None:
        return False
    if status != "failed":
        rank = _STATUS_RANK.get(status)
        if rank is not None and rank > _STATUS_RANK.get(row.wa_status or "", 0):
            row.wa_status = status
        if rank is not None and rank >= 2 and row.delivery_state in (D.SENDING.value, D.UNKNOWN.value):
            row.delivery_state = D.SENT.value
        return True
    if row.wa_status in ("delivered", "read"):
        return True                      # it arrived; a late or out-of-order failure is noise
    if row.status != S.OPEN.value:
        return True                      # already answered, or already closed: it did arrive
    row.wa_status = "failed"
    row.last_error_code = str(error_code) if error_code else "meta_failed"
    row.last_error_message = event.error_message
    _cancel_pending(session, await _pending_for(session, row))
    if row.last_error_code in delivery.WINDOW_CLOSED_CODES:
        _back_to_waiting(row)
    else:
        row.status, row.delivery_state = S.FAILED.value, D.FAILED.value
        row.version += 1
    return True


# -------------------------------------------------------------------- pass

async def run_once(sender: Sender, worker_id: str, now: datetime | None = None) -> SendStats:
    """One pass: sweeps run whenever the nudges plumbing is on; new questions
    go out only with the deadlines and send switches on (off = shadow mode)
    and delivery not paused."""
    stats = SendStats()
    clock: Callable[[], datetime] = (lambda: now) if now is not None else _utcnow
    flags = get_settings().feature_flags
    if not flags.nudges_plumbing_enabled:
        return stats
    # Housekeeping for questions already asked never depends on the creation or
    # send switches: turning those off must not strand a question in flight.
    await reap(clock())
    stats.expired += await expire(clock())
    if not ((flags.nudges_deadlines_enabled and flags.nudges_deadlines_send_enabled)
            or (flags.nudges_commitments_enabled and flags.nudges_commitments_send_enabled)):
        return stats
    async with db_manager.session() as session:
        if not await delivery.delivery_enabled(session):
            return stats
        candidates = await store.sendable_candidates(session, clock())
    for candidate in candidates:
        await deliver_one(sender, candidate, worker_id, clock, stats)
    return stats


async def purge(now: datetime | None = None) -> int:
    cfg = get_config()
    now = now or _utcnow()
    async with db_manager.session() as session:
        return await store.purge(session, now.date(), now, cfg.deadline_retention_days, cfg.deadline_suppressed_retention_days)
