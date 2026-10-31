"""Operational numbers for Nudges - what the plan's "metrics and
operational dashboard" milestone reads. Ids and counts only, never
reminder text.

    python -m wi_nudges.metrics --hours 24
"""
import argparse
import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, select

from wi_data_access.models import NudgeAuditEvent, NudgeDeliveryAttempt, NudgeOccurrence
from wi_data_access.utils.database import db_manager

from .state_machine import FIREABLE


async def collect(session, since: datetime, now: Optional[datetime] = None) -> dict:
    now = now or datetime.now(timezone.utc)

    events = dict((await session.execute(
        select(NudgeAuditEvent.event, func.count()).where(NudgeAuditEvent.created_at >= since)
        .group_by(NudgeAuditEvent.event)
    )).all())

    attempts = {
        f"{channel}/{state}": count for channel, state, count in (await session.execute(
            select(NudgeDeliveryAttempt.channel, NudgeDeliveryAttempt.state, func.count())
            .where(NudgeDeliveryAttempt.created_at >= since)
            .group_by(NudgeDeliveryAttempt.channel, NudgeDeliveryAttempt.state)
        )).all()
    }
    statuses = {
        status: count for status, count in (await session.execute(
            select(NudgeDeliveryAttempt.wa_status, func.count())
            .where(NudgeDeliveryAttempt.created_at >= since, NudgeDeliveryAttempt.wa_status.is_not(None))
            .group_by(NudgeDeliveryAttempt.wa_status)
        )).all()
    }

    states = dict((await session.execute(
        select(NudgeOccurrence.state, func.count()).group_by(NudgeOccurrence.state)
    )).all())

    overdue = (await session.execute(
        select(func.count()).select_from(NudgeOccurrence).where(
            NudgeOccurrence.next_fire_at.is_not(None), NudgeOccurrence.next_fire_at < now - timedelta(seconds=60),
            NudgeOccurrence.state.in_(FIREABLE),
        )
    )).scalar_one()

    undisclosed = (await session.execute(
        select(func.count()).select_from(NudgeOccurrence).where(
            NudgeOccurrence.not_delivered.is_(True), NudgeOccurrence.disclosed_at.is_(None))
    )).scalar_one()

    # Lag of first fires (never snoozed or rescheduled): fired_at - due_at.
    lag = (await session.execute(
        select(
            func.percentile_cont(0.5).within_group(func.extract("epoch", NudgeOccurrence.fired_at - NudgeOccurrence.due_at)),
            func.percentile_cont(0.95).within_group(func.extract("epoch", NudgeOccurrence.fired_at - NudgeOccurrence.due_at)),
        ).where(NudgeOccurrence.fired_at >= since, NudgeOccurrence.fire_count == 1)
    )).one()

    return {
        "since": since.isoformat(),
        "events": events,                      # created, fired, closed_done, closed_ack, snoozed, ...
        "delivery_attempts": attempts,         # channel/state counts
        "whatsapp_statuses": statuses,         # sent / delivered / read / failed
        "occurrences_by_state": states,
        "overdue_unsent": overdue,             # due >60s ago and not yet claimed: the worker is behind
        "undisclosed_failures": undisclosed,
        "fire_lag_seconds": {"p50": lag[0], "p95": lag[1]},
    }


async def _main(hours: float) -> None:
    now = datetime.now(timezone.utc)
    async with db_manager.session() as session:
        print(json.dumps(await collect(session, now - timedelta(hours=hours), now), indent=2, default=str))
    await db_manager.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Nudges operational metrics")
    parser.add_argument("--hours", type=float, default=24)
    asyncio.run(_main(parser.parse_args().hours))
