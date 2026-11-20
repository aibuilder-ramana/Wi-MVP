"""The Kafka handler for a document-ready event: the gates from "is this
even for us" down to a stored suggestion. Cheap checks first, so the one
model call runs on a small fraction of mail. Reads Postgres (metadata) and
the content the consumer already fetched from S3; never calls Gmail.

Returns the outcome name (also logged, ids only) - the tests assert on it,
and the log line is what a shadow-week review counts.
"""
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timezone
from email.utils import parseaddr
from typing import Any, Awaitable, Callable, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.config import get_settings
from wi_common.db.models import (
    GoogleConnection,
    IngestionDocument,
    NudgePreference,
    SourceType,
    SuggestionDelivery,
    SuggestionStatus,
    User,
)
from wi_common.db.session import db_manager
from wi_common.events.log import ConsumedEvent, ContentHandler

from .. import repository as repo
from .. import telemetry
from ..commitments import store as commit_store
from ..config import NudgesConfig, get_config
from ..time_rules import to_local
from . import dates, detect, eligibility, fingerprint, gates, store, texts
from .plan import plan_for

logger = logging.getLogger("wi_nudges.deadlines.intake")

S = SuggestionStatus
LlmComplete = detect.LlmComplete


def _received_at(doc: IngestionDocument) -> datetime:
    raw = (doc.doc_metadata or {}).get("internal_date")
    try:
        parsed = datetime.fromisoformat(str(raw))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except ValueError:
        created = doc.created_at
        return created if created.tzinfo else created.replace(tzinfo=UTC)


def _sender_display(sender_header: str) -> str | None:
    name, address = parseaddr(sender_header or "")
    value = name or address
    return value[:320] if value else None


# Outcomes that say nothing about deadlines (most of all mail is simply not ours to read).
_UNCOUNTED = ("not_gmail", "flag_off", "not_opted_in", "suppressed_category")


async def handle(
    event: ConsumedEvent, content: str, llm_complete: LlmComplete, model_name: str = "", now: datetime | None = None,
) -> str:
    now = now or datetime.now(UTC)
    try:
        outcome = await _handle(event, content, llm_complete, model_name, now)
    except detect.ExtractionError as error:
        await _count(now, f"extract_failed:{error.kind}")
        logger.error("deadline extraction failed event_id=%s user_id=%s kind=%s", event.id, event.user_id, error.kind)
        raise
    log = logger.debug if outcome in _UNCOUNTED else logger.info
    log("deadline intake event_id=%s user_id=%s outcome=%s", event.id, event.user_id, outcome)
    if outcome not in _UNCOUNTED:
        await _count(now, outcome)
    return outcome


async def _count(now: datetime, outcome: str) -> None:
    telemetry.intake.add(1, {"kind": "deadline", "outcome": outcome[:64]})
    """Never lets bookkeeping break the handler: a missed count is a small
    gap in a funnel, a raised error would retry (and re-bill) the email."""
    try:
        async with db_manager.session() as session:
            await store.count_outcome(session, now.date(), outcome[:64])
    except Exception:
        logger.warning("could not count deadline outcome %s", outcome, exc_info=True)


@dataclass
class _Ready:
    """What the read-only gates established, for the model call and the write."""
    content: str
    received: datetime
    sender: str
    tz_name: str
    today: date
    user_convention: str | None
    thread_id: str | None
    domain: str | None
    # The DeadlineSuggestion keyword arguments every row for this email shares.
    identity: dict[str, Any]


async def _user_and_prefs(
    session: AsyncSession, event: ConsumedEvent,
) -> str | tuple[User, NudgePreference | None]:
    """The user and their preferences, or why their mail is not read for deadlines."""
    user = await session.get(User, event.user_id)
    if user is None or not get_settings().feature_flags.nudges_deadlines_enabled_for(user.phone_number or ""):
        return "flag_off"
    prefs = await repo.get_preferences(session, event.user_id)
    if not repo.reminders_on(prefs):
        return "not_opted_in"
    if await commit_store.is_suppressed(session, event.user_id, "deadline"):
        return "suppressed_category"          # the user said "stop suggesting deadlines"
    return user, prefs


async def matching_document(session: AsyncSession, event: ConsumedEvent) -> str | IngestionDocument:
    """The stored document row the event is about, or why it does not match."""
    doc = (await session.execute(
        select(IngestionDocument).where(
            IngestionDocument.source_type == event.source_type, IngestionDocument.source_id == event.source_id,
        )
    )).scalar_one_or_none()
    if doc is None:
        return "no_document"
    if doc.user_id != event.user_id or doc.content_hash != event.content_hash:
        return "document_mismatch"
    return doc


async def _from_self(session: AsyncSession, user_id: uuid.UUID, sender: str, labels: list[str]) -> bool:
    """SENT mail, or (with no labels) mail from one of the user's own addresses."""
    if "SENT" in labels:
        return True
    if labels:
        return False
    own = (await session.execute(
        select(GoogleConnection.google_email).where(GoogleConnection.user_id == user_id)
    )).scalars().all()
    return fingerprint.sender_address(sender) in {e.lower() for e in own}


async def timing_refusal(
    session: AsyncSession, doc: IngestionDocument, received: datetime, now: datetime, max_age_days: int,
) -> str | None:
    """Mail from before discovery started, or older than `max_age_days`."""
    if not await eligibility.received_after_discovery_started(session, doc, received):
        return "before_discovery"
    if (now - received).days >= max_age_days:
        return "too_old"
    return None


def _content_refusal(content: str, meta: dict[str, Any], received: datetime, cfg: NudgesConfig) -> str | None:
    """The free checks on the email's own words, before any model call."""
    if not detect.looks_like_deadline(content, received.date()):
        return "no_keywords"
    return gates.before_model(
        content, meta.get("labels") or [], received.date(), cfg.deadline_max_email_age_days,
        sender=meta.get("sender") or "", reply_to=str(meta.get("reply_to") or ""),
        auth=str(meta.get("authentication_results") or ""),
    ) or None


def _identity(
    event: ConsumedEvent, meta: dict[str, Any], received: datetime, model_name: str, tz_name: str,
) -> dict[str, Any]:
    """The fields every row written for this email carries."""
    sender = meta.get("sender") or ""
    return {
        "user_id": event.user_id, "source_type": event.source_type, "source_id": event.source_id,
        "gmail_thread_id": meta.get("thread_id") or None, "content_hash": event.content_hash,
        "email_received_at": received, "sender_domain": fingerprint.sender_domain(sender), "sender_display": _sender_display(sender),
        "extractor_version": detect.EXTRACTOR_VERSION, "model_name": model_name or None, "tz": tz_name,
    }


async def _gates(event: ConsumedEvent, content: str, model_name: str, now: datetime, cfg: NudgesConfig) -> str | _Ready:
    """The gates that only read: an outcome string to stop with, or what the
    rest of the intake needs."""
    async with db_manager.session() as session:
        opened = await _user_and_prefs(session, event)
        if isinstance(opened, str):
            return opened
        user, prefs = opened
        doc = await matching_document(session, event)
        if isinstance(doc, str):
            return doc

        # The row keeps ids only; sender, labels etc. come with the event.
        meta = {**(doc.doc_metadata or {}), **getattr(event, "metadata", {})}
        sender = meta.get("sender") or ""
        if await _from_self(session, event.user_id, sender, meta.get("labels") or []):
            return "from_self"
        received = _received_at(doc)
        stop = await timing_refusal(session, doc, received, now, cfg.deadline_max_email_age_days)
        if stop:
            return stop
        if await store.get_by_source(session, event.user_id, event.source_id) is not None:
            return "duplicate_event"

        # Read only the email's own words, never its quoted or forwarded history.
        content = gates.top_level(content)
        stop = _content_refusal(content, meta, received, cfg)
        if stop:
            return stop
        tz_name = await repo.effective_timezone(session, event.user_id, prefs, user.phone_number)
        if tz_name is None:
            return "no_timezone"
        today = to_local(now, tz_name).date()
        # Where the user is, for reading a numeric date: only a time zone they confirmed counts.
        user_convention = dates.user_convention(
            tz_name if prefs is not None and tz_name == prefs.timezone else None,
            prefs.timezone_source if prefs is not None else None, user.phone_number,
        )
        identity = _identity(event, meta, received, model_name, tz_name)
    return _Ready(
        content, received, sender, tz_name, today, user_convention,
        identity["gmail_thread_id"], identity["sender_domain"], identity,
    )


def _after_model(result: detect.Extraction, ready: _Ready, now: datetime, cfg: NudgesConfig) -> str | None:
    """Checks on what the model found: an outcome string to stop with, or None."""
    if result.already_handled:
        return "already_handled"
    settled = gates.settled(ready.content, result.event)
    if settled:
        return settled
    age = now - ready.received
    if result.event == "due_today" and to_local(ready.received, ready.tz_name).date() != ready.today:
        return "stale_due_today"              # it said "today" on a day that is not today any more
    if result.event in detect.URGENT_EVENTS and age.days >= cfg.urgent_max_email_age_days:
        return "urgent_too_old"
    return None


async def _write(event: ConsumedEvent, result: detect.Extraction, ready: _Ready, now: datetime, cfg: NudgesConfig) -> str:
    """Stores the suggestion - or a suppressed/expired row explaining why not."""
    amount_norm = fingerprint.normalize_amount(result.amount)
    account_ref = fingerprint.normalize_account_ref(result.account_ref)
    found = {
        **ready.identity, "kind": result.kind, "action": texts.title_base(result.kind, ready.identity["sender_display"]),
        "amount_text": result.amount, "amount_norm": amount_norm, "account_ref": account_ref,
        "due_date": result.due_date, "evidence": result.evidence, "date_assumption": result.date_assumption,
        # An ambiguous numeric date the user must settle: the LATER reading, as an ISO date
        # (due_date holds the earlier). due_expression is otherwise only used by commitments.
        "due_expression": result.alt_date.isoformat() if result.alt_date else None, "confidence": result.confidence,
        "deadline_key": fingerprint.deadline_key(ready.domain, result.due_date, amount_norm, account_ref),
    }
    async with db_manager.session() as session:
        if await store.get_by_source(session, event.user_id, event.source_id) is not None:
            return "duplicate_event"
        bill = store.BillKey(event.user_id, ready.domain, amount_norm, account_ref, ready.thread_id)
        if result.event in detect.URGENT_EVENTS:
            repeat = await store.find_same_event(session, bill, result.kind, now, cfg.urgent_dedupe_days)
        else:
            repeat = await store.find_same_deadline(session, bill, result.due_date)
        if repeat:
            await store.insert(session, status=S.SUPPRESSED.value, suppressed_reason="same_deadline", **found)
            return "same_deadline"
        if result.confidence != "high":
            await store.insert(session, status=S.SUPPRESSED.value, suppressed_reason="low_confidence", **found)
            return "low_confidence"
        plan = plan_for(result.kind, result.due_date, now, ready.tz_name, cfg)
        if plan is None:
            await store.insert(
                session, status=S.EXPIRED.value, last_error_code="no_time_left", answered_at=now, **found,
            )
            return "no_time_left"
        row = await store.insert(
            session, status=S.PENDING.value, delivery_state=SuggestionDelivery.NOT_SENT.value,
            remind_at=plan.remind_at, **found,
        )
        return "stored" if row is not None else "duplicate_event"


async def _handle(event: ConsumedEvent, content: str, llm_complete: LlmComplete, model_name: str, now: datetime) -> str:
    cfg = get_config()
    if event.source_type != SourceType.GMAIL_MESSAGE.value:
        return "not_gmail"
    ready = await _gates(event, content, model_name, now, cfg)
    if isinstance(ready, str):
        return ready
    # The one model call, with no transaction held open. A timeout, a failed
    # call or a reply that is not the JSON we asked for RAISES (the consumer
    # retries, then dead-letters) - it is never recorded as "no deadline".
    raw = await detect.extract(
        ready.content, ready.received, ready.today, ready.tz_name, llm_complete, cfg, user_id=event.user_id,
    )
    if raw is None:
        return "no_deadline"
    result = detect.validate(raw, ready.content, ready.received, cfg, ready.tz_name, ready.sender, ready.user_convention)
    if isinstance(result, str):
        return f"{'review' if result in detect.REVIEW_REASONS else 'rejected'}:{result}"
    stop = _after_model(result, ready, now, cfg)
    if stop:
        return stop
    return await _write(event, result, ready, now, cfg)


def make_handler(
    llm_complete: LlmComplete, model_name: str = "", clock: Callable[[], datetime] | None = None,
) -> ContentHandler:
    """The ContentHandler the Kafka consumer loop calls. `clock` pins "now" for tests."""
    async def handler(event: ConsumedEvent, content: str) -> None:
        await handle(event, content, llm_complete, model_name, clock() if clock else None)
    return handler
