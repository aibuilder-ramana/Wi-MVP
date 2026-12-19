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
# With per-day hours, starts sit on a quarter hour and follow each other: call + gap apart.
QUARTER = 15
DAY_MINUTES = 1440


@dataclass(frozen=True)
class Availability:
    """The weekly hours, in the expert's saved time zone (minutes from midnight).

    Without `windows` the one range applies to every day in `weekdays` and
    starts are every half hour. With `windows` (seven tuples of (start, end),
    Monday first) each day has its own ranges and starts are packed: call +
    gap apart from the beginning of each free stretch.
    """
    weekdays: int          # Monday = 1 … Sunday = 64
    start_minute: int
    end_minute: int        # 1440 = midnight at the end of the day
    max_per_day: int | None            # None = no daily limit
    min_notice_minutes: int
    timezone: str
    windows: tuple[tuple[tuple[int, int], ...], ...] | None = None
    gap_minutes: int = 0
    horizon_days: int = 14
    paused: bool = False


@dataclass(frozen=True)
class DateRange:
    starts_on: date
    ends_on: date          # inclusive


@dataclass(frozen=True)
class Interval:
    starts_at: datetime
    ends_at: datetime


@dataclass(frozen=True)
class Opening:
    """A one-off window on one date, on top of the weekly hours."""
    on_date: date
    start_minute: int
    end_minute: int


@dataclass(frozen=True)
class DayPlan:
    """One day: the free starts, or why there are none."""
    day: date
    starts: list[datetime]
    reason: str | None     # paused | away | off | full | busy


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("free_slots needs timezone-aware datetimes")
    return value.astimezone(UTC)


def _exists(moment: datetime, zone: ZoneInfo) -> bool:
    """False for a wall-clock time the zone skips (spring forward)."""
    back = moment.astimezone(UTC).astimezone(zone)
    return back.replace(tzinfo=None) == moment.replace(tzinfo=None)


def merge(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Sorted, with overlapping and touching ranges joined."""
    out: list[tuple[int, int]] = []
    for start, end in sorted(ranges):
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def day_ranges(availability: Availability, day: date, openings: list[Opening]) -> list[tuple[int, int]]:
    """The minutes open on `day`, before anything busy: weekly hours plus that date's openings."""
    if availability.windows is not None:
        weekly = list(availability.windows[day.weekday()])
    elif availability.weekdays & (1 << day.weekday()):
        weekly = [(availability.start_minute, availability.end_minute)]
    else:
        weekly = []
    return merge(weekly + [(o.start_minute, o.end_minute) for o in openings if o.on_date == day])


def _moment(day: date, minute: int, zone: ZoneInfo) -> datetime:
    day, minute = day + timedelta(days=minute // DAY_MINUTES), minute % DAY_MINUTES
    hour, rest = divmod(minute, 60)
    return datetime.combine(day, time(hour, rest), tzinfo=zone)


def utc_ranges(ranges: list[tuple[int, int]], day: date, zone: ZoneInfo) -> list[tuple[datetime, datetime]]:
    """A day's local ranges as real UTC intervals (a range that crosses a clock change is
    as long as it really is). Offering and checking both measure against these."""
    return [(_moment(day, first, zone).astimezone(UTC), _moment(day, last, zone).astimezone(UTC))
            for first, last in ranges]


def _ceil_quarter(moment: datetime) -> datetime:
    floor = moment.replace(minute=moment.minute - moment.minute % QUARTER, second=0, microsecond=0)
    return floor if floor == moment else floor + timedelta(minutes=QUARTER)


@dataclass(frozen=True)
class _Taken:
    """Everything that blocks time: `blocked` as is, `booked` also counts against the day's cap."""
    blocked: list[tuple[datetime, datetime]]
    booked: list[tuple[datetime, datetime]]


def _taken(availability: Availability, busy: list[Interval], booked: list[Interval] | None) -> _Taken:
    gap = timedelta(minutes=availability.gap_minutes)
    busy_utc = [(_utc(i.starts_at), _utc(i.ends_at)) for i in busy]
    booked_utc = busy_utc if booked is None else [(_utc(i.starts_at), _utc(i.ends_at)) for i in booked]
    # The gap is kept on both sides of a call booked through Wi.
    padded = [(start - gap, end + gap) for start, end in booked_utc] if booked is not None and gap else []
    return _Taken(blocked=busy_utc + padded, booked=booked_utc)


def _is_free(start: datetime, end: datetime, taken: _Taken) -> bool:
    return not any(start < busy_end and busy_start < end for busy_start, busy_end in taken.blocked)


def _closed_reason(availability: Availability, day: date, zone: ZoneInfo, time_off: list[DateRange],
                   taken: _Taken) -> str | None:
    if availability.paused:
        return "paused"
    if any(item.starts_on <= day <= item.ends_on for item in time_off):
        return "away"
    cap = availability.max_per_day
    if cap is not None and sum(1 for start, _ in taken.booked if start.astimezone(zone).date() == day) >= cap:
        return "full"
    return None


@dataclass(frozen=True)
class _Ask:
    """One day's question: where, how long a call, and not before when."""
    day: date
    zone: ZoneInfo
    duration: timedelta
    earliest: datetime


def _half_hour_starts(ranges: list[tuple[int, int]], ask: _Ask, taken: _Taken) -> list[datetime]:
    """The single-range rule: every half hour (wall clock) from the range's start."""
    day, zone, duration, earliest = ask.day, ask.zone, ask.duration, ask.earliest
    found: list[datetime] = []
    for (first, last), (_, high) in zip(ranges, utc_ranges(ranges, day, zone), strict=True):
        for minute in range(first, last, STEP_MINUTES):
            moment = _moment(day, minute, zone)
            start = moment.astimezone(UTC)
            if (_exists(moment, zone) and start >= earliest and start + duration <= high
                    and _is_free(start, start + duration, taken)):
                found.append(start)
    return found


def _packed_starts(ranges: list[tuple[int, int]], ask: _Ask, taken: _Taken, gap_minutes: int) -> list[datetime]:
    """Per-day hours: cut the busy time out, then fill each free stretch from its start."""
    day, zone, duration, earliest = ask.day, ask.zone, ask.duration, ask.earliest
    minutes = int(duration.total_seconds() // 60)
    step = timedelta(minutes=-(-(minutes + gap_minutes) // QUARTER) * QUARTER)
    found: list[datetime] = []
    for low, high in utc_ranges(ranges, day, zone):
        stretches = [(low, high)]
        for busy_start, busy_end in taken.blocked:
            stretches = [
                piece for start, end in stretches
                for piece in ([(start, end)] if busy_end <= start or busy_start >= end
                              else [(start, busy_start), (busy_end, end)])
                if piece[1] > piece[0]
            ]
        for start, end in sorted(stretches):
            at = _ceil_quarter(start)
            while at + duration <= end:
                if at >= earliest:
                    found.append(at)
                at += step
    return found


def plan_days(  # noqa: PLR0913 - everything that decides a day, passed by name
    *,
    availability: Availability,
    time_off: list[DateRange],
    busy: list[Interval],
    duration_minutes: int,
    now: datetime,
    days: int,
    booked: list[Interval] | None = None,
    openings: list[Opening] | None = None,
) -> list[DayPlan]:
    """The next `days` days from the expert's today. The one place the rules live:
    the chat's offers, the booking re-check and the screen's preview all use it."""
    try:
        zone = ZoneInfo(availability.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return []
    now_utc = _utc(now)
    earliest = now_utc + timedelta(minutes=availability.min_notice_minutes)
    first_day = now_utc.astimezone(zone).date()
    taken = _taken(availability, busy, booked)
    duration = timedelta(minutes=duration_minutes)
    openings = openings or []
    out: list[DayPlan] = []
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        reason = _closed_reason(availability, day, zone, time_off, taken)
        ranges = day_ranges(availability, day, openings)
        if reason is None and not ranges:
            reason = "off"
        if reason is not None:
            out.append(DayPlan(day, [], reason))
            continue
        ask = _Ask(day, zone, duration, earliest)
        if availability.windows is None and not any(o.on_date == day for o in openings):
            starts = _half_hour_starts(ranges, ask, taken)
        else:
            starts = _packed_starts(ranges, ask, taken, availability.gap_minutes)
        out.append(DayPlan(day, starts, None if starts else "busy"))
    return out


def is_open(  # noqa: PLR0913 - everything that decides a time, passed by name
    *,
    availability: Availability,
    time_off: list[DateRange],
    busy: list[Interval],
    starts_at: datetime,
    duration_minutes: int,
    now: datetime,
    booked: list[Interval] | None = None,
    openings: list[Opening] | None = None,
) -> bool:
    """Can a call still start at `starts_at`? Inside an open range and horizon, after
    the notice, on a day that isn't closed and clear of everything taken. It does
    not require the time to be one of the packed starts: an earlier booking can
    shift those after a time was offered."""
    try:
        zone = ZoneInfo(availability.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return False
    start, now_utc = _utc(starts_at), _utc(now)
    # The same boundary as offering: not before now plus the notice.
    if start < now_utc + timedelta(minutes=availability.min_notice_minutes):
        return False
    local = start.astimezone(zone)
    day = local.date()
    if (day - now_utc.astimezone(zone).date()).days >= availability.horizon_days:
        return False
    taken = _taken(availability, busy, booked)
    if _closed_reason(availability, day, zone, time_off, taken) is not None:
        return False
    end = start + timedelta(minutes=duration_minutes)
    ranges = day_ranges(availability, day, openings or [])
    inside = any(low <= start and end <= high for low, high in utc_ranges(ranges, day, zone))
    return inside and _is_free(start, end, taken)


def free_slots(  # noqa: PLR0913 - the plan's signature
    *,
    availability: Availability,
    time_off: list[DateRange],
    busy: list[Interval],
    duration_minutes: int,
    now: datetime,
    horizon_days: int = 14,
    want: int = 3,
    booked: list[Interval] | None = None,
    openings: list[Opening] | None = None,
) -> list[datetime]:
    """Up to `want` UTC starts, preferring one per day.

    `busy` blocks a candidate (Wi consultations and Google Calendar); `booked`
    counts against `max_per_day` and keeps the gap (defaults to `busy`).
    """
    if want <= 0 or duration_minutes <= 0 or horizon_days <= 0:
        return []
    plans = plan_days(availability=availability, time_off=time_off, busy=busy, duration_minutes=duration_minutes,
                      now=now, days=horizon_days, booked=booked, openings=openings)
    by_day = [plan.starts for plan in plans if plan.starts]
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
