"""Recurrence expansion - purpose-built rather than dateutil.rrule because
the spec's rules for a month without the 31st (use the last day, or skip
the month) and wall-clock anchoring across DST are not things rrule
implements. Everything works on naive wall-clock datetimes; time_rules
turns each result into a UTC instant for the nudge's timezone, so the
local time of day never drifts across a DST change.

A rule is the storable dict held in Nudge.recurrence:
    {"freq": "daily"|"weekly"|"monthly", "interval": 1,
     "byday": [0-6, Monday=0]            # weekly
     "month_day": 1-31 | "last",         # monthly
     "month_end": "last_day"|"skip"}     # monthly, day 29-31 only
"""
import calendar
from datetime import date, datetime, time, timedelta
from typing import Any, Iterator, List, Optional

# The storable rule dict described above (JSONB on Nudge.recurrence).
RecurrenceRule = dict[str, Any]

_DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_MAX_STEPS = 400  # safety bound - a valid rule always yields within a few cycles


def rule_needs_month_end_policy(rule: RecurrenceRule) -> bool:
    """A monthly rule on the 29th-31st must say what to do in shorter months."""
    return (
        rule.get("freq") == "monthly"
        and isinstance(rule.get("month_day"), int)
        and rule["month_day"] >= 29
        and "month_end" not in rule
    )


def _days_in_month(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _add_months(year: int, month: int, count: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + count
    return index // 12, index % 12 + 1


def _daily_dates(rule: RecurrenceRule, anchor: date, interval: int) -> Iterator[date]:
    for step in range(_MAX_STEPS):
        yield anchor + timedelta(days=interval * step)


def _weekly_dates(rule: RecurrenceRule, anchor: date, interval: int) -> Iterator[date]:
    byday = sorted(rule.get("byday") or [anchor.weekday()])
    week_start = anchor - timedelta(days=anchor.weekday())
    for cycle in range(_MAX_STEPS):
        base = week_start + timedelta(weeks=interval * cycle)
        for weekday in byday:
            candidate = base + timedelta(days=weekday)
            if candidate >= anchor:
                yield candidate


def _monthly_dates(rule: RecurrenceRule, anchor: date, interval: int) -> Iterator[date]:
    month_day = rule.get("month_day", anchor.day)
    policy = rule.get("month_end", "last_day")
    year, month = anchor.year, anchor.month
    for cycle in range(_MAX_STEPS):
        y, m = _add_months(year, month, interval * cycle)
        last = _days_in_month(y, m)
        if month_day == "last":
            day = last
        elif month_day <= last:
            day = month_day
        elif policy == "skip":
            continue
        else:
            day = last
        candidate = date(y, m, day)
        if candidate >= anchor:
            yield candidate


_BY_FREQ = {"daily": _daily_dates, "weekly": _weekly_dates, "monthly": _monthly_dates}


def _dates(rule: RecurrenceRule, anchor: date) -> Iterator[date]:
    """Candidate dates in ascending order, the cycle anchored at `anchor`
    (the first cycle includes `anchor` itself if it matches)."""
    interval = max(1, int(rule.get("interval", 1)))
    freq = rule["freq"]
    by_freq = _BY_FREQ.get(freq)
    if by_freq is None:
        raise ValueError(f"unknown recurrence freq {freq!r}")
    yield from by_freq(rule, anchor, interval)


def first_on_or_after(
    rule: RecurrenceRule, start_floor: datetime, clock_time: time, strictly_after: datetime,
) -> datetime | None:
    """The first occurrence at `clock_time` on/after start_floor's date and
    strictly later than `strictly_after`."""
    for day in _dates(rule, start_floor.date()):
        candidate = datetime.combine(day, clock_time)
        if candidate >= start_floor.replace(second=0, microsecond=0) and candidate > strictly_after:
            return candidate
    return None


def next_after(rule: RecurrenceRule, previous_due_local: datetime, ends_on: date | None = None) -> datetime | None:
    """The occurrence after `previous_due_local`, same wall-clock time of
    day, or None once the series has run past ends_on."""
    clock_time = previous_due_local.time()
    for day in _dates(rule, previous_due_local.date()):
        candidate = datetime.combine(day, clock_time)
        if candidate <= previous_due_local:
            continue
        if ends_on is not None and candidate.date() > ends_on:
            return None
        return candidate
    return None


def describe(rule: RecurrenceRule | None) -> str:
    if not rule:
        return ""
    interval = int(rule.get("interval", 1))
    freq = rule["freq"]
    if freq == "daily":
        return "every day" if interval == 1 else f"every {interval} days"
    if freq == "weekly":
        byday: list[int] = sorted(rule.get("byday") or [])
        if byday == [0, 1, 2, 3, 4]:
            return "every weekday"
        if byday == [5, 6]:
            return "every weekend"
        names = " and ".join(_DAY_NAMES[d] for d in byday)
        if interval == 1:
            return f"every {names}" if names else "every week"
        return f"every {interval} weeks" + (f" on {names}" if names else "")
    month_day = rule.get("month_day")
    when = "on the last day" if month_day == "last" else f"on the {_ordinal(int(month_day))}" if month_day else ""
    base = "every month" if interval == 1 else f"every {interval} months"
    note = ""
    if isinstance(month_day, int) and month_day >= 29:
        note = " (last day in shorter months)" if rule.get("month_end", "last_day") == "last_day" else " (skipping shorter months)"
    return f"{base} {when}{note}".replace("  ", " ").strip()


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"
