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
from datetime import datetime, time, timedelta, timezone
from typing import Awaitable, Callable, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select

from wi_common.config import get_settings
from wi_common.db.models import (
    GoogleConnection, GoogleConnectionStatus, IngestionDocument, SourceType, SuggestionDelivery, SuggestionStatus, User,
)
from wi_common.db.session import db_manager

from .. import repository as repo
from ..config import get_config
from ..deadlines import eligibility, store as dl_store
from ..deadlines.intake import _received_at
from ..deadlines.plan import plan_reminder
from ..time_rules import localize, to_local, valid_timezone
from . import detect, people, store, texts

logger = logging.getLogger("wi_nudges.commitments.intake")

S = SuggestionStatus
LlmComplete = detect.LlmComplete

# Outcomes that say nothing about promises (most mail is simply not ours to read).
_UNCOUNTED = ("not_gmail", "flag_off", "not_opted_in", "not_sent_mail", "suppressed_category")


async def handle(
    event, content: str, llm_complete: LlmComplete, model_name: str = "", now: Optional[datetime] = None,
) -> str:
    now = now or datetime.now(timezone.utc)
    try:
        outcome = await _handle(event, content, llm_complete, model_name, now)
    except detect.ExtractionError as error:
        await _count(now, f"extract_failed:{error.kind}")
        logger.error("commitment extraction failed event_id=%s user_id=%s kind=%s", event.id, event.user_id, error.kind)
        raise
    log = logger.debug if outcome in _UNCOUNTED else logger.info
    log("commitment intake event_id=%s user_id=%s outcome=%s", event.id, event.user_id, outcome)
    if outcome not in _UNCOUNTED:
        await _count(now, outcome)
    return outcome


async def _count(now: datetime, outcome: str) -> None:
    """Never lets bookkeeping break the handler: a missed count is a small gap in a funnel,
    a raised error would retry (and re-bill) the email."""
    try:
        async with db_manager.session() as session:
            await dl_store.count_outcome(session, now.date(), f"cm:{outcome}"[:64])
    except Exception:
        logger.warning("could not count commitment outcome %s", outcome, exc_info=True)


def _thread_key(thread_id: Optional[str], due) -> str:
    return hashlib.sha1(f"{thread_id or ''}|{due.isoformat()}".encode()).hexdigest()[:40]


async def _handle(event, content: str, llm_complete: LlmComplete, model_name: str, now: datetime) -> str:
    cfg = get_config()
    if event.source_type != SourceType.GMAIL_MESSAGE.value:
        return "not_gmail"

    # ---- gates that only read (and the follow-up marking, which writes)
    async with db_manager.session() as session:
        user = await session.get(User, event.user_id)
        if user is None or not get_settings().feature_flags.nudges_commitments_enabled_for(user.phone_number or ""):
            return "flag_off"
        prefs = await repo.get_preferences(session, event.user_id)
        if prefs is None or prefs.opted_in_at is None or prefs.opted_out_at is not None:
            return "not_opted_in"
        if await store.is_suppressed(session, event.user_id, store.CATEGORY):
            return "suppressed_category"

        doc = (await session.execute(
            select(IngestionDocument).where(
                IngestionDocument.source_type == event.source_type, IngestionDocument.source_id == event.source_id,
            )
        )).scalar_one_or_none()
        if doc is None:
            return "no_document"
        if doc.user_id != event.user_id or doc.content_hash != event.content_hash:
            return "document_mismatch"
        connections = list((await session.execute(
            select(GoogleConnection).where(GoogleConnection.user_id == event.user_id)
        )).scalars().all())
        connection = await eligibility._connection_for(session, doc)
        if connection is None or connection.user_id != event.user_id or connection.status != GoogleConnectionStatus.ACTIVE:
            return "source_mismatch"

        meta = doc.doc_metadata or {}
        headers, body = people.split_message(content)
        own = [c.google_email for c in connections if c.google_email]
        labels = meta.get("labels") or []
        sent_by_me = "SENT" in labels or (not labels and people.sender_address(headers) in {e.lower() for e in own})
        if not sent_by_me:
            return "not_sent_mail"

        received = _received_at(doc)
        if not await eligibility.received_after_discovery_started(session, doc, received):
            return "before_discovery"
        if (now - received).days >= cfg.commitment_max_age_days:
            return "too_old"
        recipients = people.recipients(headers, own)
        if not recipients:
            return "self_only"

        thread_id = meta.get("thread_id") or None
        if thread_id:
            withdrawn = await store.mark_followed_up(
                session, event.user_id, thread_id, [p.address for p in recipients], event.source_id, now,
            )
            if withdrawn:
                logger.info("commitment suggestions followed up user_id=%s count=%d", event.user_id, withdrawn)
        if await dl_store.get_by_source(session, event.user_id, event.source_id) is not None:
            return "duplicate_event"

        authored = people.authored_text(body)
        if not detect.looks_like_commitment(authored):
            return "no_commitment_cue"
        tz_name = prefs.timezone if prefs.timezone and valid_timezone(prefs.timezone) else None
        tz_name = tz_name or await repo.calendar_timezone(session, event.user_id)
        if tz_name is None:
            return "no_timezone"
        sent_day = to_local(received, tz_name).date()
        header_text = content.partition("\n\n")[0]

    # ---- the one model call, with no transaction held open. A timeout, a failed call or a
    # reply that is not the JSON we asked for RAISES (the consumer retries, then dead-letters).
    items = await detect.extract(header_text, authored, sent_day, tz_name, llm_complete, cfg)
    result = detect.validate(items, headers, body, authored, sent_day, cfg)
    if isinstance(result, str):
        return "no_commitment" if result == "no_commitment" else f"rejected:{result}"

    person = people.pick_recipient(result.recipient_hint, recipients)
    counterparty = (person.name if person else None)
    subject = (headers.get("subject") or "").strip()[:300] or None
    found = {
        "user_id": event.user_id, "source_type": event.source_type, "source_id": event.source_id,
        "gmail_thread_id": thread_id, "content_hash": event.content_hash, "content_location": event.content_location,
        "email_received_at": received, "extractor_version": detect.EXTRACTOR_VERSION, "model_name": model_name or None,
        "tz": tz_name, "category": store.CATEGORY, "kind": "promise",
        "action": texts.title_base(counterparty, subject), "counterparty_display": (counterparty or None) and counterparty[:320],
        "counterparty_address": person.address[:320] if person else None, "subject": subject,
        "due_expression": result.due_expression[:300], "date_assumption": result.resolved.phrase,
        "sensitive": detect.looks_sensitive(result.evidence, subject), "evidence": result.evidence,
        "confidence": result.confidence, "due_date": result.resolved.due,
        "deadline_key": _thread_key(thread_id, result.resolved.due),
    }
    due = result.resolved.due

    # ---- write
    async with db_manager.session() as session:
        if await dl_store.get_by_source(session, event.user_id, event.source_id) is not None:
            return "duplicate_event"
        replaced = []
        if thread_id:
            for row in await store.thread_rows(session, event.user_id, thread_id):
                if row.due_date == due:
                    await dl_store.insert(session, status=S.SUPPRESSED.value, suppressed_reason="same_commitment", **found)
                    return "same_commitment"
            for row in await store.thread_rows(session, event.user_id, thread_id):
                if row.status == S.ACCEPTED.value:
                    # The user accepted the earlier promise; reading a later email against it overlaps Phase 3.
                    await dl_store.insert(session, status=S.SUPPRESSED.value, suppressed_reason="possible_update", **found)
                    return "possible_source_update"
                if row.status == S.DECLINED.value:
                    await dl_store.insert(session, status=S.SUPPRESSED.value, suppressed_reason="declined_before", **found)
                    return "declined_before"
                if row.status in (S.PENDING.value, S.OPEN.value):
                    replaced.append(row)

        zone = ZoneInfo(tz_name)
        span_start = localize(datetime.combine(due - timedelta(days=1), time(0)), zone)
        span_end = localize(datetime.combine(due + timedelta(days=1), time(0)), zone)
        if await store.already_tracked(session, event.user_id, counterparty, due, span_start, span_end):
            await dl_store.insert(session, status=S.SUPPRESSED.value, suppressed_reason="already_tracked", **found)
            return "already_tracked"

        plan = plan_reminder(due, now, tz_name, cfg)
        if plan is None:
            await dl_store.insert(session, status=S.EXPIRED.value, last_error_code="no_time_left", answered_at=now, **found)
            return "no_time_left"
        row = await dl_store.insert(
            session, status=S.PENDING.value, delivery_state=SuggestionDelivery.NOT_SENT.value, remind_at=plan.remind_at, **found,
        )
        if row is None:
            return "duplicate_event"
        for old in replaced:               # only once the new one exists, and whether or not the old one was asked
            await store.withdraw(session, old, "replaced", now)
        return "stored"


def make_handler(
    llm_complete: LlmComplete, model_name: str = "", clock: Optional[Callable[[], datetime]] = None,
) -> Callable[[object, str], Awaitable[None]]:
    """The ContentHandler the Kafka consumer loop calls. `clock` pins "now" for tests."""
    async def handler(event, content: str) -> None:
        await handle(event, content, llm_complete, model_name, clock() if clock else None)
    return handler
