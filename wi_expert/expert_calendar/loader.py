"""Reads an expert's availability, days off, openings and bookings into the
plain values of slots.py, for the chat's booking and the screen's preview."""
import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import ExpertAvailability, ExpertConsultation, ExpertExtraOpening, ExpertTimeOff

from .slots import Availability, DateRange, Interval, Opening

# The furthest anyone can book, and so the window Google is read for.
MAX_HORIZON_DAYS = 31


def to_slots(row: ExpertAvailability) -> Availability:
    windows = None
    if row.windows is not None:
        windows = tuple(tuple((int(a), int(b)) for a, b in day) for day in row.windows)
    return Availability(
        weekdays=row.weekdays, start_minute=row.start_minute, end_minute=row.end_minute,
        max_per_day=row.max_per_day, min_notice_minutes=row.min_notice_minutes, timezone=row.timezone,
        windows=windows, gap_minutes=row.gap_minutes or 0, horizon_days=row.horizon_days or 14,
        paused=bool(row.paused),
    )


async def booked_intervals(session: AsyncSession, expert_id: uuid.UUID, now: datetime) -> list[Interval]:
    """Booked consultations in the window, plus a day back so today's earlier
    ones still count against `max_per_day`."""
    rows = (await session.execute(
        select(ExpertConsultation).where(
            ExpertConsultation.expert_id == expert_id,
            ExpertConsultation.status == "booked",
            ExpertConsultation.starts_at < now + timedelta(days=MAX_HORIZON_DAYS),
            ExpertConsultation.ends_at > now - timedelta(days=1),
        )
    )).scalars().all()
    return [Interval(row.starts_at, row.ends_at) for row in rows]


async def time_off(session: AsyncSession, expert_id: uuid.UUID, zone_name: str, now: datetime) -> list[DateRange]:
    first_day = now.astimezone(ZoneInfo(zone_name)).date()
    rows = (await session.execute(
        select(ExpertTimeOff).where(
            ExpertTimeOff.expert_id == expert_id,
            ExpertTimeOff.ends_on >= first_day,
            ExpertTimeOff.starts_on <= first_day + timedelta(days=MAX_HORIZON_DAYS),
        )
    )).scalars().all()
    return [DateRange(row.starts_on, row.ends_on) for row in rows]


async def openings(session: AsyncSession, expert_id: uuid.UUID, zone_name: str, now: datetime) -> list[Opening]:
    first_day = now.astimezone(ZoneInfo(zone_name)).date()
    rows = (await session.execute(
        select(ExpertExtraOpening).where(
            ExpertExtraOpening.expert_id == expert_id, ExpertExtraOpening.on_date >= first_day,
        )
    )).scalars().all()
    return [Opening(row.on_date, row.start_minute, row.end_minute) for row in rows]
