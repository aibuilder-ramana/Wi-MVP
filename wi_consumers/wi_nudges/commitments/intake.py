"""The Kafka handler for promises in SENT mail: gates from "is this even for us"
down to a stored suggestion, cheapest first, so the one model call runs on a
small fraction of mail. Reads Postgres (metadata) and the content the consumer
already fetched; never calls Gmail. Mirror image of deadlines/intake.py, which
ignores SENT mail.

Returns the outcome name (also logged, ids only, and counted in
deadline_intake_stats with a `cm:` prefix) - the tests assert on it.
"""
import hashlib
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any, Awaitable, Callable, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.config import get_settings
from wi_common.db.models import (
    DeadlineSuggestion,
    GoogleConnection,
    GoogleConnectionStatus,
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
from ..config import NudgesConfig, get_config
from ..deadlines import eligibility
from ..deadlines import store as dl_store
from ..deadlines.detect import ExtractionError, LlmComplete
from ..deadlines.intake import _received_at, matching_document, timing_refusal
from ..deadlines.plan import plan_reminder
from ..time_rules import localize, to_local
from . import detect, people, store, texts

logger = logging.getLogger("wi_nudges.commitments.intake")

S = SuggestionStatus

# Outcomes that say nothing about promises (most mail is simply not ours to read).
_UNCOUNTED = ("not_gmail", "flag_off", "not_opted_in", "not_sent_mail", "suppressed_category")


async def handle(
    event: ConsumedEvent, content: str, llm_complete: LlmComplete, model_name: str = "", now: datetime | None = None,
) -> str:
    now = now or datetime.now(UTC)
    try:
        outcome = await _handle(event, content, llm_complete, model_name, now)
    except ExtractionError as error:
        await _count(now, f"extract_failed:{error.kind}")
        logger.error("commitment extraction failed event_id=%s user_id=%s kind=%s", event.id, event.user_id, error.kind)
        raise
    log = logger.debug if outcome in _UNCOUNTED else logger.info
    log("commitment intake event_id=%s user_id=%s outcome=%s", event.id, event.user_id, outcome)
    if outcome not in _UNCOUNTED:
        await _count(now, outcome)
    return outcome


async def _count(now: datetime, outcome: str) -> None:
    telemetry.intake.add(1, {"kind": "commitment", "outcome": outcome[:64]})
    """Never lets bookkeeping break the handler: a missed count is a small gap in a funnel,
    a raised error would retry (and re-bill) the email."""
    try:
        async with db_manager.session() as session:
            await dl_store.count_outcome(session, now.date(), f"cm:{outcome}"[:64])
    except Exception:
        logger.warning("could not count commitment outcome %s", outcome, exc_info=True)


def _thread_key(thread_id: str | None, due: date) -> str:
    return hashlib.sha1(f"{thread_id or ''}|{due.isoformat()}".encode(), usedforsecurity=False).hexdigest()[:40]


@dataclass
class _Ready:
    """What the read-only gates established, for the model call and the write."""
    headers: dict[str, str]
    body: str
    authored: str
    recipients: list[people.Person]
    received: datetime
    tz_name: str
    sent_day: date
    header_text: str
    thread_id: str | None


async def _user_and_prefs(
    session: AsyncSession, event: ConsumedEvent,
) -> str | tuple[User, NudgePreference | None]:
    """The user and their preferences, or why their mail is not read for promises."""
    user = await session.get(User, event.user_id)
    if user is None or not get_settings().feature_flags.nudges_commitments_enabled_for(user.phone_number or ""):
        return "flag_off"
    prefs = await repo.get_preferences(session, event.user_id)
    if not repo.reminders_on(prefs):
        return "not_opted_in"
    if await store.is_suppressed(session, event.user_id, store.CATEGORY):
        return "suppressed_category"
    return user, prefs


async def _matching_source(
    session: AsyncSession, event: ConsumedEvent,
) -> str | tuple[IngestionDocument, list[GoogleConnection]]:
    """The document row and the user's Google connections, or why they do not match."""
    doc = await matching_document(session, event)
    if isinstance(doc, str):
        return doc
    connections = list((await session.execute(
        select(GoogleConnection).where(GoogleConnection.user_id == event.user_id)
    )).scalars().all())
    connection = await eligibility._connection_for(session, doc)
    if connection is None or connection.user_id != event.user_id or connection.status != GoogleConnectionStatus.ACTIVE:
        return "source_mismatch"
    return doc, connections


def _sent_by_me(meta: dict[str, Any], headers: dict[str, str], own: list[str]) -> bool:
    labels = meta.get("labels") or []
    return "SENT" in labels or (not labels and people.sender_address(headers) in {e.lower() for e in own})


async def _mark_followed_up(
    session: AsyncSession, event: ConsumedEvent, thread_id: str, recipients: list[people.Person], now: datetime,
) -> None:
    """A new mail to the same people in the thread follows up the earlier promises."""
    withdrawn = await store.mark_followed_up(
        session, event.user_id, store.FollowUp(thread_id, [p.address for p in recipients], event.source_id), now,
    )
    if withdrawn:
        logger.info("commitment suggestions followed up user_id=%s count=%d", event.user_id, withdrawn)


async def _gates(event: ConsumedEvent, content: str, now: datetime, cfg: NudgesConfig) -> str | _Ready:
    """The gates that only read (plus marking earlier promises followed up,
    which writes): an outcome string to stop with, or what the rest needs."""
    async with db_manager.session() as session:
        opened = await _user_and_prefs(session, event)
        if isinstance(opened, str):
            return opened
        user, prefs = opened
        source = await _matching_source(session, event)
        if isinstance(source, str):
            return source
        doc, connections = source

        # The row keeps ids only; labels etc. come with the event.
        meta = {**(doc.doc_metadata or {}), **getattr(event, "metadata", {})}
        headers, body = people.split_message(content)
        own = [c.google_email for c in connections if c.google_email]
        if not _sent_by_me(meta, headers, own):
            return "not_sent_mail"

        received = _received_at(doc)
        stop = await timing_refusal(session, doc, received, now, cfg.commitment_max_age_days)
        if stop:
            return stop
        recipients = people.recipients(headers, own)
        if not recipients:
            return "self_only"

        thread_id = meta.get("thread_id") or None
        if thread_id:
            await _mark_followed_up(session, event, thread_id, recipients, now)
        if await dl_store.get_by_source(session, event.user_id, event.source_id) is not None:
            return "duplicate_event"

        authored = people.authored_text(body)
        if not detect.looks_like_commitment(authored):
            return "no_commitment_cue"
        tz_name = await repo.effective_timezone(session, event.user_id, prefs, user.phone_number)
        if tz_name is None:
            return "no_timezone"
        sent_day = to_local(received, tz_name).date()
        header_text = content.partition("\n\n")[0]
    return _Ready(headers, body, authored, recipients, received, tz_name, sent_day, header_text, thread_id)


@dataclass(frozen=True)
class _Found:
    """The suggestion row to store, who it is to, and the day it is due."""
    row: dict[str, Any]  # DeadlineSuggestion column values, splatted into dl_store.insert
    counterparty: str | None
    due: date


def _found(event: ConsumedEvent, result: detect.Accepted, ready: _Ready, model_name: str) -> _Found:
    """The suggestion row's fields, the counterparty's display name, and the due day."""
    person = people.pick_recipient(result.recipient_hint, ready.recipients)
    counterparty = (person.name if person else None)
    subject = (ready.headers.get("subject") or "").strip()[:300] or None
    found = {
        "user_id": event.user_id, "source_type": event.source_type, "source_id": event.source_id,
        "gmail_thread_id": ready.thread_id, "content_hash": event.content_hash,
        "email_received_at": ready.received, "extractor_version": detect.EXTRACTOR_VERSION, "model_name": model_name or None,
        "tz": ready.tz_name, "category": store.CATEGORY, "kind": "promise",
        "action": texts.title_base(counterparty, subject), "counterparty_display": (counterparty or None) and counterparty[:320],
        "counterparty_address": person.address[:320] if person else None, "subject": subject,
        "due_expression": result.due_expression[:300], "date_assumption": result.resolved.phrase,
        "sensitive": detect.looks_sensitive(result.evidence, subject), "evidence": result.evidence,
        "confidence": result.confidence, "due_date": result.resolved.due,
        "deadline_key": _thread_key(ready.thread_id, result.resolved.due),
    }
    return _Found(found, counterparty, result.resolved.due)


async def _thread_conflict(
    session: AsyncSession, event: ConsumedEvent, thread_id: str | None, found: _Found,
) -> str | list[DeadlineSuggestion]:
    """Earlier suggestions in the same thread: an outcome (after storing a suppressed
    row) when one blocks this suggestion, else the open ones it replaces."""
    replaced: list[DeadlineSuggestion] = []
    if not thread_id:
        return replaced
    for row in await store.thread_rows(session, event.user_id, thread_id):
        if row.due_date == found.due:
            await dl_store.insert(session, status=S.SUPPRESSED.value, suppressed_reason="same_commitment", **found.row)
            return "same_commitment"
    for row in await store.thread_rows(session, event.user_id, thread_id):
        if row.status == S.ACCEPTED.value:
            # The user accepted the earlier promise; reading a later email against it overlaps Phase 3.
            await dl_store.insert(session, status=S.SUPPRESSED.value, suppressed_reason="possible_update", **found.row)
            return "possible_source_update"
        if row.status == S.DECLINED.value:
            await dl_store.insert(session, status=S.SUPPRESSED.value, suppressed_reason="declined_before", **found.row)
            return "declined_before"
        if row.status in (S.PENDING.value, S.OPEN.value):
            replaced.append(row)
    return replaced


async def _write(event: ConsumedEvent, ready: _Ready, found: _Found, now: datetime, cfg: NudgesConfig) -> str:
    """Stores the suggestion - or a suppressed/expired row explaining why not."""
    due, tz_name = found.due, ready.tz_name
    async with db_manager.session() as session:
        if await dl_store.get_by_source(session, event.user_id, event.source_id) is not None:
            return "duplicate_event"
        replaced = await _thread_conflict(session, event, ready.thread_id, found)
        if isinstance(replaced, str):
            return replaced

        zone = ZoneInfo(tz_name)
        span_start = localize(datetime.combine(due - timedelta(days=1), time(0)), zone)
        span_end = localize(datetime.combine(due + timedelta(days=1), time(0)), zone)
        if await store.already_tracked(session, event.user_id, found.counterparty, due, (span_start, span_end)):
            await dl_store.insert(session, status=S.SUPPRESSED.value, suppressed_reason="already_tracked", **found.row)
            return "already_tracked"

        plan = plan_reminder(due, now, tz_name, cfg)
        if plan is None:
            await dl_store.insert(session, status=S.EXPIRED.value, last_error_code="no_time_left", answered_at=now, **found.row)
            return "no_time_left"
        stored = await dl_store.insert(
            session, status=S.PENDING.value, delivery_state=SuggestionDelivery.NOT_SENT.value, remind_at=plan.remind_at, **found.row,
        )
        if stored is None:
            return "duplicate_event"
        for old in replaced:               # only once the new one exists, and whether or not the old one was asked
            await store.withdraw(session, old, "replaced", now)
        return "stored"


async def _handle(event: ConsumedEvent, content: str, llm_complete: LlmComplete, model_name: str, now: datetime) -> str:
    cfg = get_config()
    if event.source_type != SourceType.GMAIL_MESSAGE.value:
        return "not_gmail"
    ready = await _gates(event, content, now, cfg)
    if isinstance(ready, str):
        return ready
    # The one model call, with no transaction held open. A timeout, a failed call or a
    # reply that is not the JSON we asked for RAISES (the consumer retries, then dead-letters).
    items = await detect.extract(
        ready.header_text, ready.authored, ready.sent_day, ready.tz_name, llm_complete, cfg, user_id=event.user_id,
    )
    result = detect.validate(items, ready.headers, ready.body, ready.authored, ready.sent_day, cfg)
    if isinstance(result, str):
        return "no_commitment" if result == "no_commitment" else f"rejected:{result}"
    return await _write(event, ready, _found(event, result, ready, model_name), now, cfg)


def make_handler(
    llm_complete: LlmComplete, model_name: str = "", clock: Callable[[], datetime] | None = None,
) -> ContentHandler:
    """The ContentHandler the Kafka consumer loop calls. `clock` pins "now" for tests."""
    async def handler(event: ConsumedEvent, content: str) -> None:
        await handle(event, content, llm_complete, model_name, clock() if clock else None)
    return handler
