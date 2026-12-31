"""The rules that turn a reading of the user's words (reading.py: typed
fields from one narrow model call) into a concrete due time - spec v1.2
section 3.5. The model never produces timestamps: this module places the
fields against an explicitly supplied "now" and the user's verified time
zone.

    duration            added to now by code
    a day, no time      9:00 AM
    a part of the day   morning 9 AM, afternoon 3 PM, evening 6 PM, night 8 PM
    "at 5" (no am/pm)   the part of the day said decides ("raat 9 baje" 9 PM); else
                        1-6 PM, 7-11 AM, 12 noon - stated in the reply
    no day              today if still ahead, else the next time it comes round
    midnight-4 AM       with no day: which day? (tonight or tomorrow night)
    monthly 29th-31st   use the last day of shorter months, or skip them?
    the past            asked again, never saved
    weekday, past date  the next such weekday, placed by code (the model's date
                        arithmetic slips at month and year ends - live
                        2026-12-30: "Friday" read as a day already past)
    weekday != date     confirmed first (and "next Friday": which one?)

Everything here is pure (no clock; one log line counts corrections) so each
rule is directly testable. Anything that can't be placed comes back with `needs` set - the
caller asks the user, it never guesses silently.
"""
import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

# Moved to wi_common; re-exported here under the same names (explicit
# `as` so the re-export survives implicit_reexport = False).
from wi_common.utils.timezones import _PHONE_CODES as _PHONE_CODES  # noqa: F401
from wi_common.utils.timezones import _PHONE_ZONES as _PHONE_ZONES  # noqa: F401
from wi_common.utils.timezones import phone_timezone as phone_timezone
from wi_common.utils.timezones import valid_timezone as valid_timezone

from .recurrence import RecurrenceRule, first_on_or_after, rule_needs_month_end_policy

if TYPE_CHECKING:
    from .reading import Reading

logger = logging.getLogger("wi_nudges.time_rules")

DEFAULT_HOUR = 9
QUIET_START_HOUR = 22   # 10 PM
QUIET_END_HOUR = 8      # 8 AM
LATE_NIGHT_END_HOUR = 4  # midnight-4 AM asks which day

# Date-only -> 9 AM; this morning / afternoon / evening -> 9 AM / 3 PM / 6 PM;
# tonight -> 8 PM (spec section 3.5).
PART_OF_DAY = {"morning": (9, 0), "afternoon": (15, 0), "evening": (18, 0), "night": (20, 0)}

UNPARSED = "I couldn't work out when you mean - try something like \"in 5 minutes\", \"tomorrow at 3pm\" or \"Friday morning\"."
NO_SUCH_DATE = "That date doesn't exist - which day did you mean?"
PAST = "That time has already passed - when should I remind you instead?"
TOO_FAR = "That's too far ahead - pick a date in the next few years."
MAX_YEARS_AHEAD = 5

@dataclass
class Resolved:
    due_local: datetime | None = None      # naive wall-clock in `tz`
    due_utc: datetime | None = None
    tz: str = "UTC"
    recurrence: RecurrenceRule | None = None
    ends_on: date | None = None
    assumptions: list[str] = field(default_factory=list)
    explicit_time: bool = False
    # None when resolved; otherwise why the caller must ask instead:
    # which_day | past | unparsed | month_end
    needs: str | None = None
    question: str | None = None
    # which_day only: the two candidate naive wall-clock datetimes.
    candidates: list[datetime] = field(default_factory=list)
    # The model wasn't sure what the phrase means: confirmed with the user
    # before a reminder is created. A duration is never confirmed: code
    # computes it exactly and the reply states it in full.
    confirm: bool = False


# ---------------------------------------------------------------- tz helpers

_FRIENDLY_TZ = {
    "America/Los_Angeles": "Pacific", "America/Denver": "Mountain", "America/Phoenix": "Arizona",
    "America/Chicago": "Central", "America/New_York": "Eastern", "Asia/Kolkata": "India",
    "Europe/London": "UK", "Europe/Paris": "Central European", "Asia/Tokyo": "Japan",
    "Asia/Singapore": "Singapore", "Asia/Dubai": "Gulf", "Australia/Sydney": "Sydney", "UTC": "UTC",
}


def friendly_tz(name: str) -> str:
    """"Pacific" for America/Los_Angeles, else the city part of the name."""
    return _FRIENDLY_TZ.get(name) or name.split("/")[-1].replace("_", " ")


def localize(naive_local: datetime, tz: ZoneInfo) -> datetime:
    """Wall-clock -> aware UTC. A time inside a spring-forward gap moves to
    the next valid instant (02:30 that day becomes 03:30); an ambiguous
    fall-back time uses its first occurrence.
    """
    return naive_local.replace(tzinfo=tz, fold=0).astimezone(UTC)


def to_local(instant_utc: datetime, tz_name: str) -> datetime:
    return instant_utc.astimezone(ZoneInfo(tz_name)).replace(tzinfo=None)


def apply_quiet_hours(candidate_local: datetime) -> tuple[datetime, bool]:
    """Moves a NON-explicit time that lands in quiet hours (10 PM - 8 AM)
    to 8 AM. An explicitly requested time never goes through this.
    """
    hour = candidate_local.hour
    if hour >= QUIET_START_HOUR:
        shifted = (candidate_local + timedelta(days=1)).replace(hour=QUIET_END_HOUR, minute=0, second=0, microsecond=0)
        return shifted, True
    if hour < QUIET_END_HOUR:
        return candidate_local.replace(hour=QUIET_END_HOUR, minute=0, second=0, microsecond=0), True
    return candidate_local, False


# ------------------------------------------------------------------ rules

def _bare_hour(hour: int) -> tuple[int, str]:
    """"at 5" with no am/pm: 1-6 -> PM, 7-11 -> AM, 12 -> noon; 13-23 is a
    24-hour time. The reply states the interpreted time so it can be
    corrected."""
    if hour == 0 or hour >= 13:
        return hour, ""
    if hour == 12:
        return 12, "noon"
    if hour <= 6:
        return hour + 12, "PM"
    return hour, "AM"


@dataclass(frozen=True)
class _Moment:
    """The reminder time as parsed so far, read against the user's local now."""
    now_local: datetime
    clock_time: time
    date_value: date | None


def _hour_in_part(hour: int, part: str) -> int:
    """A 1-12 hour said with a part of the day: morning as said (12 is
    noon), afternoon and evening PM, night PM - except 12 (midnight) and
    1-4 (late night, "raat 2 baje")."""
    if part == "morning":
        return hour
    if part == "night":
        return 0 if hour == 12 else hour if hour < LATE_NIGHT_END_HOUR + 1 else hour + 12
    return hour if hour == 12 else hour + 12


def _next_of_am_pm(hour: int, minute: int, now_local: datetime) -> tuple[int, str] | None:
    """"at 7:25" said at 7:22 PM, with no day: the next time the clock reads
    7:25 today - 7:25 PM, not 7:25 AM tomorrow (live 2026-12-07). The AM
    one only when it isn't late night. None when both have passed today:
    then the usual bare-hour rule picks one for tomorrow."""
    options = [(hour + 12, "PM")] if hour <= LATE_NIGHT_END_HOUR else [(hour, "AM"), (hour + 12, "PM")]
    for h, note in options:
        if datetime.combine(now_local.date(), time(h, minute)) > now_local:
            return h, note
    return None


def _clock_time(reading: "Reading", result: Resolved, now_local: datetime | None = None) -> time:
    """Time of day: a clock time beats a part of the day beats the 9 AM default."""
    if reading.clock is not None:
        hour, minute = reading.clock.hour, reading.clock.minute
        if reading.no_am_pm and reading.part_of_day is not None and 1 <= hour <= 12:
            # "raat 9 baje", "5 in the evening": the part of the day says which.
            hour = _hour_in_part(hour, reading.part_of_day)
        elif reading.no_am_pm:
            # A named weekday is a day even without the model's date ("Friday at 9" is 9 AM, not 9 PM).
            no_day = reading.day is None and reading.weekday is None
            today = (_next_of_am_pm(hour, minute, now_local)
                     if now_local is not None and 1 <= hour <= 11 and no_day and reading.repeat is None
                     else None)
            hour, note = today or _bare_hour(hour)
            if note:
                result.assumptions.append(f"assuming {note}")
        result.explicit_time = True
    elif reading.part_of_day is not None:
        hour, minute = PART_OF_DAY[reading.part_of_day]
    else:
        hour, minute = DEFAULT_HOUR, 0
        result.assumptions.append("9:00 AM by default")
    return time(hour % 24, minute)


def _ask_which_day(moment: _Moment, result: Resolved) -> Resolved:
    """Midnight-4 AM with no day given: offer tonight and tomorrow night."""
    first = datetime.combine(moment.now_local.date(), moment.clock_time)
    if first <= moment.now_local:
        first += timedelta(days=1)
    second = first + timedelta(days=1)
    result.needs = "which_day"
    result.candidates = [first, second]
    result.question = "Which day do you mean?"
    return result


def _first_recurring(rule: RecurrenceRule, ends_on: date | None, moment: _Moment, result: Resolved) -> datetime | None:
    """The first occurrence of a recurring reminder; None when `result` now
    carries a question instead (month-end policy, or a schedule already over)."""
    today = moment.now_local.date()
    rule.setdefault("interval", 1)
    if rule["freq"] == "weekly" and not rule.get("byday"):
        anchor_day = moment.date_value or today
        rule["byday"] = [anchor_day.weekday()]
    if rule["freq"] == "monthly" and "month_day" not in rule:
        rule["month_day"] = (moment.date_value or today).day
    if rule_needs_month_end_policy(rule):
        result.needs = "month_end"
        result.question = (f"Some months don't have a {rule['month_day']}th. "
                           "Should I use the last day of those months, or skip them?")
        result.recurrence = rule
        return None
    start_floor = datetime.combine(moment.date_value, moment.clock_time) if moment.date_value else moment.now_local
    first_due = first_on_or_after(rule, start_floor, moment.clock_time, strictly_after=moment.now_local)
    if first_due is None or (ends_on and first_due.date() > ends_on):
        result.needs, result.question = "past", "That schedule has already ended - give me a later end date."
        return None
    result.recurrence, result.ends_on = rule, ends_on
    return first_due


def _next_weekday(weekday: int, clock_time: time, now_local: datetime) -> date:
    """The next day that is `weekday` (Monday 0) in the user's own zone:
    today when the time is still ahead today, else the coming one."""
    today = now_local.date()
    day = today + timedelta(days=(weekday - today.weekday()) % 7)
    if datetime.combine(day, clock_time) <= now_local:
        day += timedelta(days=7)
    return day


def _weekday_day(reading: "Reading", moment: _Moment) -> date | None:
    """The day of a one-off reminder whose phrase names a weekday. The model
    gives both the date and the weekday; when its date is missing or already
    past, code places the weekday (owner, 2026-12-30: "Friday" said on Wed
    30 Dec was read as a past day). A future date on another weekday is
    kept and confirmed first - the user may have named that date."""
    if reading.weekday is None or reading.repeat is not None:
        return moment.date_value
    if moment.date_value is not None and datetime.combine(moment.date_value, moment.clock_time) > moment.now_local:
        return moment.date_value
    logger.info("reminder weekday placed by code",
                extra={"reason": "no_date" if moment.date_value is None else "past_date"})
    return _next_weekday(reading.weekday, moment.clock_time, moment.now_local)


def _first_one_off(moment: _Moment, result: Resolved) -> datetime | None:
    """When a one-off reminder fires; None when `result` now says it is already past."""
    now_local, clock_time, date_value = moment.now_local, moment.clock_time, moment.date_value
    if date_value is None:
        date_value = now_local.date()
        if datetime.combine(date_value, clock_time) <= now_local:
            date_value += timedelta(days=1)
            result.assumptions.append("next time that comes around")
    due_local = datetime.combine(date_value, clock_time)
    if due_local <= now_local:
        result.needs, result.question = "past", PAST
        return None
    return due_local


def resolve(reading: "Reading | None", now_utc: datetime, tz_name: str, month_end: str | None = None) -> Resolved:
    """The due time for a reading, or what to ask. month_end: the answer to
    "use the last day of shorter months, or skip them?"."""
    tz = ZoneInfo(tz_name)
    now_local = now_utc.astimezone(tz).replace(tzinfo=None, second=0, microsecond=0)
    result = Resolved(tz=tz_name, confirm=reading is not None and not reading.sure)
    if reading is not None and reading.bad_date:
        # "february 30" must never quietly become "the next 9 AM".
        result.needs, result.question = "unparsed", NO_SUCH_DATE
        return result
    if reading is None or not reading.gives_a_time:
        result.needs, result.question = "unparsed", UNPARSED
        return result
    if reading.in_minutes:
        due_utc = now_utc.replace(second=0, microsecond=0) + timedelta(minutes=reading.in_minutes)
        result.due_local, result.due_utc = due_utc.astimezone(tz).replace(tzinfo=None), due_utc
        result.explicit_time, result.confirm = True, False
        return result

    moment = _Moment(now_local, _clock_time(reading, result, now_local), reading.day)
    # Midnight-4 AM with no day given is ambiguous: tonight or tomorrow night? A named
    # weekday is a day ("Monday at 2 AM"), even when the model gave no date.
    if reading.clock is not None and moment.clock_time.hour < LATE_NIGHT_END_HOUR and reading.day is None \
            and reading.weekday is None and reading.repeat is None:
        return _ask_which_day(moment, result)

    if reading.repeat is not None:
        rule = dict(reading.repeat)
        if month_end or reading.month_end:
            rule["month_end"] = month_end or reading.month_end
        first_due = _first_recurring(rule, reading.ends_on, moment, result)
    else:
        moment = _Moment(moment.now_local, moment.clock_time, _weekday_day(reading, moment))
        first_due = _first_one_off(moment, result)
    if first_due is None:
        return result
    if first_due > now_local + timedelta(days=366 * MAX_YEARS_AHEAD):
        result.needs, result.question = "unparsed", TOO_FAR
        return result
    result.due_local = first_due
    result.due_utc = localize(first_due, tz)
    if _needs_a_second_look(reading, first_due):
        result.confirm = True
    return result


def _needs_a_second_look(reading: "Reading", due_local: datetime) -> bool:
    """Checks in code, not the model's own "sure" (self-reported confidence
    is overconfident): the weekday it named isn't the date's weekday - an
    off-by-one-day date is the most common date error (Test of Time,
    arXiv 2406.09170); or "next Friday", which people read differently.
    Then the reminder is confirmed ("I read that as ... Is that right?")."""
    if reading.repeat is not None:
        return False
    if reading.weekday is not None and due_local.weekday() != reading.weekday:
        return True
    return reading.next_weekday
