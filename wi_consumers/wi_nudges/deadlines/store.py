"""Every query on deadline_suggestions. Functions take an open session and
never commit - the caller owns the transaction, as in repository.py.
"""
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, List, Optional

from sqlalchemy import and_, delete, exists, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.expression import Executable

from wi_common.db.models import DeadlineIntakeStat, DeadlineSuggestion, Nudge, SuggestionDelivery, SuggestionStatus

from . import fingerprint

S = SuggestionStatus
D = SuggestionDelivery
# Rows that stand for a real deadline the user was (or will be) asked about.
# SUPPRESSED rows are bookkeeping and FAILED ones never reached the user, so
# neither blocks a later email about the same thing.
_COUNTS = (S.PENDING.value, S.OPEN.value, S.ACCEPTED.value, S.DECLINED.value, S.EXPIRED.value)


async def get(session: AsyncSession, suggestion_id: uuid.UUID, for_update: bool = False) -> DeadlineSuggestion | None:
    stmt = select(DeadlineSuggestion).where(DeadlineSuggestion.id == suggestion_id)
    if for_update:
        stmt = stmt.with_for_update()
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_by_nudge(session: AsyncSession, nudge_id: uuid.UUID) -> DeadlineSuggestion | None:
    return (await session.execute(
        select(DeadlineSuggestion).where(DeadlineSuggestion.nudge_id == nudge_id)
    )).scalar_one_or_none()


async def get_by_source(session: AsyncSession, user_id: uuid.UUID, source_id: uuid.UUID) -> DeadlineSuggestion | None:
    return (await session.execute(
        select(DeadlineSuggestion).where(DeadlineSuggestion.user_id == user_id, DeadlineSuggestion.source_id == source_id)
    )).scalar_one_or_none()


async def insert(session: AsyncSession, **fields: Any) -> DeadlineSuggestion | None:
    """Adds a row; None if (user, source) already has one - a Kafka
    redelivery that raced past the earlier check loses the unique
    constraint here instead of creating a second suggestion."""
    row = DeadlineSuggestion(**fields)
    try:
        async with session.begin_nested():
            session.add(row)
            await session.flush()
    except IntegrityError:
        return None
    return row


@dataclass(frozen=True)
class BillKey:
    """What identifies one bill across emails: whose it is, the sender's
    domain, the normalised amount and account, and the Gmail thread."""
    user_id: uuid.UUID
    domain: str | None
    amount_norm: str | None
    account_ref: str | None
    thread_id: str | None = None


async def find_same_deadline(session: AsyncSession, bill: BillKey, due: date) -> DeadlineSuggestion | None:
    """The existing suggestion for the same deadline (see
    fingerprint.same_deadline). Checked against every suggestion for this
    sender and due day, whatever its state, until the deadline passes."""
    user_id, domain, amount_norm, account_ref, thread_id = (
        bill.user_id, bill.domain, bill.amount_norm, bill.account_ref, bill.thread_id,
    )
    if domain is None:
        return None
    rows = (await session.execute(
        select(DeadlineSuggestion).where(
            DeadlineSuggestion.user_id == user_id, DeadlineSuggestion.sender_domain == domain,
            DeadlineSuggestion.due_date == due, DeadlineSuggestion.status.in_(_COUNTS),
        ).order_by(DeadlineSuggestion.created_at)
    )).scalars().all()
    for row in rows:
        if fingerprint.same_deadline(
            domain, due, amount_norm, account_ref, row.sender_domain, row.due_date, row.amount_norm, row.account_ref,
            same_thread=bool(thread_id) and thread_id == row.gmail_thread_id,
        ):
            return row
    return None


async def find_same_event(
    session: AsyncSession, bill: BillKey, kind: str, now: datetime, window_days: int,
) -> DeadlineSuggestion | None:
    """An act-now event (overdue / failed / due today) the user was already asked about, or
    already has a reminder for. Repeats of the same notice must not become new questions:
    the same sender and kind within `window_days` with a matching amount or account (or the
    same Gmail thread), or ANY still-pending reminder the user accepted for that same bill."""
    user_id, domain, amount_norm, account_ref, thread_id = (
        bill.user_id, bill.domain, bill.amount_norm, bill.account_ref, bill.thread_id,
    )
    if domain is None:
        return None
    rows = (await session.execute(
        select(DeadlineSuggestion).where(
            DeadlineSuggestion.user_id == user_id, DeadlineSuggestion.sender_domain == domain,
            DeadlineSuggestion.category == "deadline", DeadlineSuggestion.status.in_(_COUNTS),
            DeadlineSuggestion.created_at >= now - timedelta(days=window_days),
        ).order_by(DeadlineSuggestion.created_at)
    )).scalars().all()
    for row in rows:
        relations = (fingerprint._amounts(amount_norm, row.amount_norm), fingerprint._accounts(account_ref, row.account_ref))
        if "conflict" in relations:
            continue
        tied = "match" in relations or (bool(thread_id) and thread_id == row.gmail_thread_id)
        if not tied and not (amount_norm is None and account_ref is None and row.amount_norm is None and row.account_ref is None):
            continue
        accepted_live = row.status == S.ACCEPTED.value and row.remind_at is not None and row.remind_at > now
        if row.kind == kind or accepted_live:
            return row
    return None


async def lock_user(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Serialises claims for one user across workers, so "one open question
    at a time" and the daily cap hold even with two workers running."""
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"deadline:{user_id}"})


async def has_open(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> bool:
    return (await session.execute(
        select(DeadlineSuggestion.id).where(
            DeadlineSuggestion.user_id == user_id, DeadlineSuggestion.status == S.OPEN.value,
            DeadlineSuggestion.expires_at > now,
        ).limit(1)
    )).first() is not None


async def asked_since(session: AsyncSession, user_id: uuid.UUID, since: datetime, category: str = "deadline") -> int:
    """Questions of one type put in front of the user since `since` (a claim counts, so a
    question whose outcome is unknown still uses up the day's allowance). Each type has its own cap."""
    return (await session.execute(
        select(func.count()).select_from(DeadlineSuggestion).where(
            DeadlineSuggestion.user_id == user_id, DeadlineSuggestion.last_attempt_at >= since,
            DeadlineSuggestion.category == category,
            DeadlineSuggestion.delivery_state.in_([D.SENDING.value, D.SENT.value, D.UNKNOWN.value]),
        )
    )).scalar_one()


async def sendable_candidates(session: AsyncSession, now: datetime, limit: int = 50) -> list[DeadlineSuggestion]:
    """PENDING rows nobody is working on, soonest due first, whose retry backoff
    (if any) has elapsed. Per-user rules are applied when one is claimed."""
    return list((await session.execute(
        select(DeadlineSuggestion).where(
            DeadlineSuggestion.status == S.PENDING.value, DeadlineSuggestion.delivery_state == D.NOT_SENT.value,
            or_(DeadlineSuggestion.lease_until.is_(None), DeadlineSuggestion.lease_until < now),
        ).order_by(
            # act-now events (failed / overdue / due today) go before upcoming deadlines
            (DeadlineSuggestion.kind.in_(("failed", "overdue", "today"))).desc(),
            DeadlineSuggestion.due_date.asc().nulls_last(), DeadlineSuggestion.created_at,
        ).limit(limit)
    )).scalars().all())


async def sending_expired(session: AsyncSession, now: datetime) -> list[DeadlineSuggestion]:
    """Rows still SENDING after their lease ran out, whatever the user has
    since done with them."""
    return list((await session.execute(
        select(DeadlineSuggestion).where(
            DeadlineSuggestion.delivery_state == D.SENDING.value, DeadlineSuggestion.lease_until < now,
        ).with_for_update(skip_locked=True)
    )).scalars().all())


async def by_wamid(session: AsyncSession, wamid: str) -> DeadlineSuggestion | None:
    return (await session.execute(
        select(DeadlineSuggestion).where(DeadlineSuggestion.wamid == wamid)
    )).scalar_one_or_none()


async def due_for_expiry(session: AsyncSession, now: datetime) -> list[DeadlineSuggestion]:
    """OPEN questions past their lifetime, and PENDING ones whose due date
    is safely behind us in every time zone (anything finer is decided by
    the planner when the sender considers the row)."""
    return list((await session.execute(
        select(DeadlineSuggestion).where(
            or_(
                and_(DeadlineSuggestion.status == S.OPEN.value, DeadlineSuggestion.expires_at <= now),
                and_(DeadlineSuggestion.status == S.PENDING.value,
                     DeadlineSuggestion.due_date <= now.date() - timedelta(days=2)),
            )
        ).with_for_update(skip_locked=True).limit(200)
    )).scalars().all())


async def _run(session: AsyncSession, statement: Executable) -> CursorResult[Any]:
    return await session.execute(statement)   # type: ignore[return-value]  # DML always returns a CursorResult


async def purge(session: AsyncSession, today: date, now: datetime, retention_days: int, suppressed_days: int) -> int:
    """Retention. Rows go retention_days after their due date and suppressed
    bookkeeping rows suppressed_days after they were written - EXCEPT an
    accepted suggestion whose reminder still exists, which is the answer to
    "why did you remind me?": it keeps its sender and received date, and
    only the quote, amount and account are scrubbed. Returns rows removed or scrubbed."""
    cutoff = today - timedelta(days=retention_days)
    still_needed = and_(
        DeadlineSuggestion.status == S.ACCEPTED.value, DeadlineSuggestion.nudge_id.is_not(None),
        exists().where(Nudge.id == DeadlineSuggestion.nudge_id),
    )
    removed = (await _run(session, delete(DeadlineSuggestion).where(
        or_(
            and_(DeadlineSuggestion.due_date.is_not(None), DeadlineSuggestion.due_date < cutoff),
            and_(DeadlineSuggestion.status == S.SUPPRESSED.value,
                 DeadlineSuggestion.created_at < now - timedelta(days=suppressed_days)),
            and_(DeadlineSuggestion.due_date.is_(None),
                 DeadlineSuggestion.created_at < now - timedelta(days=retention_days)),
        ),
        ~still_needed,
    ))).rowcount or 0
    scrubbed = (await _run(session, update(DeadlineSuggestion).where(
        still_needed, DeadlineSuggestion.due_date < cutoff, DeadlineSuggestion.evidence.is_not(None),
    ).values(evidence=None, amount_text=None, amount_norm=None, account_ref=None, action=None, due_expression=None, subject=None))).rowcount or 0
    return removed + scrubbed


async def count_outcome(session: AsyncSession, day: date, outcome: str) -> None:
    await session.execute(
        pg_insert(DeadlineIntakeStat).values(day=day, outcome=outcome, count=1).on_conflict_do_update(
            index_elements=[DeadlineIntakeStat.day, DeadlineIntakeStat.outcome],
            set_={"count": DeadlineIntakeStat.count + 1},
        )
    )
