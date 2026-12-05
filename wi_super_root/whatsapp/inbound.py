"""Inbound WhatsApp webhook plumbing that is not nudge-specific:
durable duplicate-delivery protection, delivery-status parsing, and
normalising both kinds of button tap into one shape.
"""
import contextlib
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, List, Optional

from sqlalchemy import and_, or_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from wi_common.db.models import InboundMessage
from wi_common.db.session import db_manager

logger = logging.getLogger("wi_super_root.whatsapp.inbound")

# A RECEIVED row older than this is a previous attempt that never finished
# (the process died mid-way) and is reprocessed; younger ones are a
# duplicate delivery of something still in flight.
RECLAIM_AFTER = timedelta(seconds=120)


# ------------------------------------------------------------- durable dedupe

async def claim_inbound(wamid: str, from_number: str, now: datetime | None = None) -> bool:
    """True if this process should handle `wamid`: first sighting, a
    previous attempt that FAILED (its handler raised), or one that never
    finished (RECEIVED and older than RECLAIM_AFTER). False for a duplicate
    of a finished or in-flight message. Survives restarts and works across
    replicas - the in-memory guard it replaces did neither. Effects stay
    single even on a reclaim because they carry their own idempotency
    keys (wi_nudges' nudge_operations)."""
    now = now or datetime.now(UTC)
    async with db_manager.session() as session:
        inserted = (await session.execute(
            pg_insert(InboundMessage).values(wamid=wamid, from_number=from_number, status="RECEIVED", received_at=now)
            .on_conflict_do_nothing().returning(InboundMessage.wamid)
        )).first()
        if inserted:
            return True
        reclaimed = (await session.execute(
            update(InboundMessage).where(
                InboundMessage.wamid == wamid,
                or_(
                    InboundMessage.status == "FAILED",
                    and_(InboundMessage.status == "RECEIVED", InboundMessage.received_at < now - RECLAIM_AFTER),
                ),
            ).values(status="RECEIVED", received_at=now).returning(InboundMessage.wamid)
        )).first()
        return reclaimed is not None


async def mark_replied(wamid: str) -> None:
    """The reply has gone out; what is left of the turn (the demo cards,
    the log) is not worth an apology if a restart cuts it off. REPLIED is
    neither RECEIVED nor FAILED, so it is never reclaimed or recovered;
    finish_inbound still sets DONE at the end."""
    async with db_manager.session() as session:
        await session.execute(
            update(InboundMessage).where(InboundMessage.wamid == wamid, InboundMessage.status == "RECEIVED")
            .values(status="REPLIED")
        )


async def finish_inbound(wamid: str, now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    async with db_manager.session() as session:
        await session.execute(
            update(InboundMessage).where(InboundMessage.wamid == wamid).values(status="DONE", done_at=now)
        )


async def fail_inbound(wamid: str, now: datetime | None = None) -> None:
    """The handler raised: record that, so a redelivery is processed again
    instead of being suppressed as a finished message."""
    now = now or datetime.now(UTC)
    async with db_manager.session() as session:
        await session.execute(
            update(InboundMessage).where(InboundMessage.wamid == wamid).values(status="FAILED", done_at=now)
        )


# ---------------------------------------------------------------- statuses

@dataclass(frozen=True)
class StatusEvent:
    wamid: str
    status: str
    timestamp: datetime | None
    error_code: str | None
    error_message: str | None


def parse_statuses(value: dict[str, Any]) -> list[StatusEvent]:
    """Delivery-status events from a webhook `value` (value["statuses"])."""
    events = []
    for raw in value.get("statuses", []) or []:
        wamid, status = raw.get("id"), raw.get("status")
        if not wamid or not status:
            continue
        timestamp = None
        with contextlib.suppress(KeyError, ValueError, TypeError):
            timestamp = datetime.fromtimestamp(int(raw["timestamp"]), tz=UTC)
        errors = raw.get("errors") or []
        first = errors[0] if errors else {}
        code = first.get("code")
        events.append(StatusEvent(
            wamid=wamid, status=status, timestamp=timestamp,
            error_code=str(code) if code is not None else None,
            error_message=first.get("message") or first.get("title"),
        ))
    return events


# -------------------------------------------------------------------- taps

@dataclass(frozen=True)
class InboundTap:
    payload: str
    title: str


def normalize_tap(message: dict[str, Any]) -> InboundTap | None:
    """A button tap in either shape Meta delivers it:
      - template quick reply: message.type == "button",
        message.button.{payload, text}
      - session reply buttons / list: message.type == "interactive",
        message.interactive.button_reply|list_reply.{id, title}
    Returns None for anything that isn't a tap with a usable payload.
    """
    kind = message.get("type")
    if kind == "button":
        button = message.get("button") or {}
        payload = button.get("payload")
        return InboundTap(payload, button.get("text", "")) if payload else None
    if kind == "interactive":
        interactive = message.get("interactive") or {}
        reply = interactive.get("button_reply") or interactive.get("list_reply") or {}
        identifier = reply.get("id")
        return InboundTap(identifier, reply.get("title", "")) if identifier else None
    return None
