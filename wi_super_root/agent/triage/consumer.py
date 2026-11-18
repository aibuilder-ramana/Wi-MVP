"""Email triage: reads ingestion-events (Gmail only) and stores, per received
email, whether the user should ignore it, know about it, or reply.

Runs as a background task inside wi_super_root (server.py's lifespan), the
same way wi_personfinder's consumer does - no process of its own. Gated by
FeatureFlags.email_triage_consumer_enabled (off by default); turning it on
resumes from its consumer group's last commit.

Noise (newsletters, OTPs, marketing) never reaches this topic: the Gmail
connector already drops it. So this makes one small LLM call per real,
received email - mail the user sent is skipped without a call.
"""
import asyncio
import logging
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime, timedelta, timezone
from email.utils import parseaddr
from typing import Callable, Optional

from llm_gateway.budget import LLMBudgetExceeded
from wi_common.config import get_settings
from wi_common.db.models import SourceType
from wi_common.db.session import db_manager
from wi_common.events.log import INGESTION_EVENTS_TOPIC, run_kafka_consumer_loop, with_content

from . import classify as classify_module
from . import store

logger = logging.getLogger("wi_super_root.triage.consumer")

CONSUMER_NAME = "wi_triage"
SOURCE_TYPES = [SourceType.GMAIL_MESSAGE.value]
# Same window as the Gmail catch-up: anything older is not news to the user.
MAX_EMAIL_AGE = timedelta(days=3)


def _received_at(metadata: dict, now: datetime) -> datetime:
    raw = metadata.get("internal_date")
    if raw is None:
        return now
    try:
        return datetime.fromtimestamp(int(raw) / 1000, tz=UTC)
    except (TypeError, ValueError):
        return now


def build_handler(
    llm: classify_module.Complete = classify_module.complete,
    session_factory: Callable[[], AbstractAsyncContextManager] = db_manager.session,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
):
    async def handler(event, content: str) -> str:
        """Returns what happened (for logs and tests)."""
        meta = event.metadata or {}
        labels = meta.get("labels") or []
        if "SENT" in labels or "DRAFT" in labels:
            return "from_self"
        now = clock()
        received = _received_at(meta, now)
        if now - received > MAX_EMAIL_AGE:
            return "too_old"
        message_id = meta.get("message_id")
        if not message_id:
            return "no_message_id"

        async with session_factory() as session:
            if await store.already_triaged(session, event.user_id, event.source_id):
                return "duplicate_event"
            sender = parseaddr(meta.get("sender") or "")[1].strip().lower()
            if sender and sender in await store.own_addresses(session, event.user_id):
                return "from_self"
            name = await store.first_name(session, event.user_id)

        try:
            result = await classify_module.classify(content, name, llm)
        except LLMBudgetExceeded:
            # Today's LLM budget is spent: this email just isn't triaged.
            logger.warning("triage skipped, daily LLM budget reached event_id=%s", event.id)
            return "over_budget"

        async with session_factory() as session:
            await store.save(
                session, user_id=event.user_id, source_id=event.source_id, message_id=message_id,
                thread_id=meta.get("thread_id") or "", decision=result.decision, urgent=result.urgent,
                received_at=received, model=classify_module.model_name(),
                prompt_version=classify_module.PROMPT_VERSION, now=now,
            )
        logger.info(
            "triaged event_id=%s user_id=%s decision=%s urgent=%s",
            event.id, event.user_id, result.decision, result.urgent,
        )
        return result.decision

    return handler


async def run(stop: asyncio.Event | None = None) -> None:
    if not get_settings().feature_flags.email_triage_consumer_enabled:
        return
    problem = classify_module.config_problem()
    if problem:
        # Not started, so events stay unconsumed until it is fixed.
        logger.critical("email triage consumer NOT started: %s", problem)
        return
    handler = build_handler()

    async def _handle(event, content: str) -> None:
        await handler(event, content)

    await run_kafka_consumer_loop(
        INGESTION_EVENTS_TOPIC, CONSUMER_NAME, with_content(_handle), source_types=SOURCE_TYPES, stop=stop,
    )
