"""Repair missing watches and first checkpoints, including quiet mailboxes.

Retries are hints, scoped to this worker. A fresh scan reconstructs outstanding
work after a restart. Only subscriptions and idempotent syncs are retried.
"""
import asyncio
import logging
import random
import time
import uuid
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, or_, select

from wi_common.db.models import ConnectorSyncState, GoogleConnection, GoogleConnectionStatus
from wi_common.db.session import db_manager
from wi_common.google.oauth import token_scope
from wi_common.google.permissions import CALENDAR_READ, GMAIL_READ
from wi_common.telemetry import get_meter
from wi_connectors.config import get_settings
from wi_connectors.core.kafka import publish
from wi_connectors.core.lock import sync_lock

from . import CALENDAR_PUSH_TOPIC, GMAIL_PUSH_TOPIC, calendar_watch, watch

logger = logging.getLogger(__name__)
_outcomes = get_meter("wi.google").create_counter("wi.google.watch", unit="{attempt}")
DELAYS = (30, 120, 600, 1800)
SCAN_SECONDS = 1800
_retries: dict[tuple[uuid.UUID, str], tuple[float, int]] = {}


def _retry(user: uuid.UUID, source: str, minimum: float = 0) -> None:
    key = (user, source)
    attempt = _retries.get(key, (0, 0))[1]
    delay = DELAYS[min(attempt, len(DELAYS) - 1)]
    jitter = random.uniform(0, delay * 0.1)  # noqa: S311 - scheduling only
    _retries[key] = time.monotonic() + max(minimum, delay + jitter), attempt + 1


async def register(user: uuid.UUID, source: str) -> dict[str, Any]:
    """Isolate Gmail and Calendar failures and inspect the application result."""
    handler = watch.register_watch if source == "gmail" else calendar_watch.register_watch
    minimum = 0.0
    try:
        result = await asyncio.wait_for(handler(user), timeout=25)
    except Exception as error:  # noqa: BLE001 - one source must not block the other
        headers = getattr(error, "resp", None)
        delay = str(headers.get("retry-after", "")) if headers is not None else ""
        if delay.isdecimal():
            minimum = float(delay)
        logger.warning("Google watch unavailable source=%s reason=%s", source, type(error).__name__)
        result = {"status": "retry_later"}
    status = result["status"]
    _outcomes.add(1, {"source": source, "status": status, "recovery": (user, source) in _retries})
    if status == "retry_later":
        _retry(user, source, minimum)
    else:
        _retries.pop((user, source), None)
    return result


async def _due(source: str) -> list[tuple[uuid.UUID, bool]]:
    """Return user IDs and whether the subscription itself needs renewal."""
    grant, state = GoogleConnection, ConnectorSyncState
    scopes = GMAIL_READ if source == "gmail" else CALENDAR_READ
    due = or_(state.channel_expiration_at.is_(None),
              state.channel_expiration_at <= datetime.now(UTC) + timedelta(days=2))
    if source == "calendar":
        due = or_(due, state.channel_id.is_(None))
    stmt = (select(grant.user_id, due).outerjoin(state, and_(
        state.connection_id == grant.id, state.connector_type == source, state.resource_key == "",
    )).where(grant.status == GoogleConnectionStatus.ACTIVE, grant.granted_scopes.overlap(list(scopes)),
             or_(due, state.sync_token.is_(None), state.sync_token == "", state.sync_status == "FAILED")))
    async with db_manager.session() as session:
        return [(user_id, bool(renew)) for user_id, renew in await session.execute(stmt)]


async def reconcile(stop: asyncio.Event) -> None:
    """Use one scan across replicas. Existing sync locks protect catch-up jobs."""
    app = get_settings().app
    async with sync_lock(uuid.UUID(int=0), "google-watch-scan") as acquired:
        if not acquired:
            return
        for source, enabled in (("gmail", app.gmail_pubsub_topic), ("calendar", app.calendar_webhook_url)):
            if not enabled:
                continue
            for user, renew in await _due(source):
                if stop.is_set():
                    return
                if (user, source) in _retries:
                    continue
                if renew:
                    await register(user, source)
                else:
                    # The watch exists but a sync is missing or failed.
                    topic = GMAIL_PUSH_TOPIC if source == "gmail" else CALENDAR_PUSH_TOPIC
                    try:
                        await publish(topic, key=str(user), payload={
                            "user_id": str(user), "reason": "catch_up",
                            "received_at": datetime.now(UTC).isoformat(),
                        })
                    except Exception as error:  # noqa: BLE001 - retain the checkpoint for the next scan
                        logger.warning("Google catch-up failed source=%s reason=%s", source, type(error).__name__)
                        _outcomes.add(1, {"source": source, "status": "publish_failed"})
                    else:
                        _outcomes.add(1, {"source": source, "status": "catch_up"})


@token_scope()
async def register_both(user: uuid.UUID) -> dict[str, Any]:
    gmail, calendar = await asyncio.gather(register(user, "gmail"), register(user, "calendar"))
    return {**gmail, "calendar": calendar}


async def run(stop: asyncio.Event) -> None:
    next_scan = 0.0
    while not stop.is_set():
        try:
            for (user, source), (due, _) in list(_retries.items()):
                if stop.is_set():
                    return
                if due <= time.monotonic():
                    await register(user, source)
            if time.monotonic() >= next_scan:
                next_scan = time.monotonic() + SCAN_SECONDS
                await reconcile(stop)
        except Exception as error:  # noqa: BLE001 - never lose the recovery loop
            logger.warning("Google watch recovery failed (%s)", type(error).__name__)
            next_scan = time.monotonic() + DELAYS[0]
        with suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=10)
