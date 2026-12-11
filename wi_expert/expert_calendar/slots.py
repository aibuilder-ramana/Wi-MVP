"""Free slots from the expert's availability (N04).

A pure function: no database, no settings. The caller loads the availability,
the days off and the busy intervals (Wi consultations, plus Google's in block
C) and gets back UTC start times. The one rule that matters: Wi only offers
times the expert said yes to, with their notice, their daily cap and their
days off, and never on top of something already booked.
"""
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

STEP_MINUTES = 30


@dataclass(frozen=True)
class Availability:
    """One weekly range, in the expert's saved time zone (minutes from midnight)."""
    weekdays: int          # Monday = 1 … Sunday = 64
    start_minute: int
    end_minute: int        # 1440 = midnight at the end of the day
    max_per_day: int
    min_notice_minutes: int
    timezone: str


@dataclass(frozen=True)
class DateRange:
    starts_on: date
    ends_on: date          # inclusive


@dataclass(frozen=True)
class Interval:
    starts_at: datetime
    ends_at: datetime


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("free_slots needs timezone-aware datetimes")
    return value.astimezone(UTC)


def _exists(moment: datetime, zone: ZoneInfo) -> bool:
    """False for a wall-clock time the zone skips (spring forward)."""
    back = moment.astimezone(UTC).astimezone(zone)
    return back.replace(tzinfo=None) == moment.replace(tzinfo=None)


def free_slots(  # noqa: C901, PLR0913 - the plan's signature; the loop reads better in one place
    *,
    availability: Availability,
    time_off: list[DateRange],
    busy: list[Interval],
    duration_minutes: int,
    now: datetime,
    horizon_days: int = 14,
    want: int = 3,
    booked: list[Interval] | None = None,
) -> list[datetime]:
    """Up to `want` UTC starts, preferring one per day.

    `busy` blocks a candidate (Wi consultations and, later, Google Calendar);
    `booked` counts against `max_per_day` (defaults to `busy`, which is the
    same list until Google arrives).
    """
    if want <= 0 or duration_minutes <= 0 or horizon_days <= 0:
        return []
    try:
        zone = ZoneInfo(availability.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return []
    now_utc = _utc(now)
    earliest = now_utc + timedelta(minutes=availability.min_notice_minutes)
    first_day = now_utc.astimezone(zone).date()
    busy_utc = [(_utc(item.starts_at), _utc(item.ends_at)) for item in busy]
    booked_utc = busy_utc if booked is None else [(_utc(item.starts_at), _utc(item.ends_at)) for item in booked]
    if availability.end_minute - duration_minutes < availability.start_minute:
        return []

    by_day: list[list[datetime]] = []
    for offset in range(horizon_days):
        day = first_day + timedelta(days=offset)
        if not availability.weekdays & (1 << day.weekday()):
            continue
        if any(item.starts_on <= day <= item.ends_on for item in time_off):
            continue
        booked_today = sum(1 for start, _ in booked_utc if start.astimezone(zone).date() == day)
        if booked_today >= availability.max_per_day:
            continue
        candidates: list[datetime] = []
        for minute in range(availability.start_minute, availability.end_minute - duration_minutes + 1, STEP_MINUTES):
            hour, rest = divmod(minute, 60)
            moment = datetime.combine(day, time(hour, rest), tzinfo=zone)
            if not _exists(moment, zone):
                continue
            start = moment.astimezone(UTC)
            end = start + timedelta(minutes=duration_minutes)
            if start < earliest:
                continue
            if any(start < busy_end and busy_start < end for busy_start, busy_end in busy_utc):
                continue
            candidates.append(start)
        if candidates:
            by_day.append(candidates)

    chosen: list[datetime] = []
    # One per day first (the first free time of each day), in day order.
    for candidates in by_day:
        if len(chosen) >= want:
            break
        chosen.append(candidates[0])
    # Not enough days: fill with the next free times of the same days.
    index = 1
    while len(chosen) < want and any(index < len(candidates) for candidates in by_day):
        for candidates in by_day:
            if len(chosen) >= want:
                break
            if index < len(candidates):
                chosen.append(candidates[index])
        index += 1
    return sorted(chosen)
