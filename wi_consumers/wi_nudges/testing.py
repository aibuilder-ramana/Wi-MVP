"""For tests only (wi_nudges and wi_super_root conftest): a stand-in for the
model that reads time phrases (wi_nudges/reading.py), so no test reaches a
real model. It serves tests that create, snooze and move reminders with
ordinary phrases:
it knows just the phrases the tests use, read against the local now as the
real call is. Unknown phrases read as "no time" (the user is asked).
Tests of the reading itself (test_reading.py) stub the model instead."""
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .reading import Reading

_WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}
_ZONES = {"pacific": "America/Los_Angeles", "new york": "America/New_York", "london": "Europe/London",
          "india": "Asia/Kolkata"}
_MONTHS = {"dec": 12, "december": 12, "nov": 11, "jan": 1}
_UNSURE = {"the thursday after next": 14}      # days ahead of the next Thursday... read loosely, so not sure


def _clock(text: str) -> tuple[time | None, bool]:
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", text)
    if m:
        hour = int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0)
        return time(hour, int(m.group(2) or 0)), False
    m = re.search(r"\bat (\d{1,2})(?::(\d{2}))?\b", text)
    if m:
        return time(int(m.group(1)), int(m.group(2) or 0)), True
    return None, False


def _minutes(text: str) -> int | None:
    m = re.search(r"(\d+)\s*(min|mins|minutes|hour|hours|hr|hrs)\b", text)
    if m:
        return int(m.group(1)) * (60 if m.group(2).startswith("h") else 1)
    if re.search(r"\ban hour\b", text):
        return 60
    return None


def _next_weekday(today: date, weekday: int, clock: time | None, now: datetime) -> date:
    ahead = (weekday - today.weekday()) % 7
    day = today + timedelta(days=ahead)
    if ahead == 0 and clock is not None and datetime.combine(day, clock) <= now:
        day += timedelta(days=7)
    return day


def read(phrase: str, now_utc: datetime, tz_name: str) -> Reading | None:  # noqa: C901, PLR0911, PLR0912 - one branch per kind of phrase
    text = " ".join((phrase or "").lower().split())
    if not text:
        return None
    now = now_utc.astimezone(ZoneInfo(tz_name)).replace(tzinfo=None)
    today = now.date()
    zone = next((z for name, z in _ZONES.items() if re.search(rf"\b{name}\b", text)), None)
    if text in _ZONES:
        return Reading(timezone=zone, sure=True)
    minutes = _minutes(text)
    if minutes and "every" not in text:
        return Reading(in_minutes=minutes, sure=True)
    clock, no_am_pm = _clock(text)
    if text in _UNSURE:
        thursday = _next_weekday(today, 3, None, now)
        return Reading(day=thursday + timedelta(days=7), sure=False)
    ends_on = None
    m = re.search(r"\buntil (\w+) (\d{1,2})\b", text)
    if m and m.group(1) in _MONTHS:
        ends_on = date(today.year, _MONTHS[m.group(1)], int(m.group(2)))
    m = re.search(r"\bevery month on the (\d{1,2})(?:st|nd|rd|th)\b", text)
    if m:
        return Reading(repeat={"freq": "monthly", "interval": 1, "month_day": int(m.group(1))}, clock=clock,
                       no_am_pm=no_am_pm, ends_on=ends_on, sure=True)
    m = re.search(r"\bevery (" + "|".join(_WEEKDAYS) + r")\b", text)
    if m:
        return Reading(repeat={"freq": "weekly", "interval": 1, "byday": [_WEEKDAYS[m.group(1)]]}, clock=clock,
                       no_am_pm=no_am_pm, ends_on=ends_on, sure=True)
    if re.search(r"\b(every day|daily)\b", text):
        return Reading(repeat={"freq": "daily", "interval": 1}, clock=clock, no_am_pm=no_am_pm, sure=True)
    day, named = None, None
    if "tomorrow" in text:
        day = today + timedelta(days=1)
    elif "today" in text:
        day = today
    else:
        m = re.search(r"\b(" + "|".join(_WEEKDAYS) + r")\b", text)
        if m:
            named = _WEEKDAYS[m.group(1)]
            day = _next_weekday(today, named, clock, now)
    part = next((p for p in ("morning", "afternoon", "evening") if p in text), "night" if "tonight" in text else None)
    if day is None and clock is None and part is None:
        return Reading(timezone=zone, sure=zone is not None)
    return Reading(day=day, clock=clock, no_am_pm=no_am_pm, part_of_day=part, timezone=zone, sure=True, weekday=named)


async def read_without_a_model(  # noqa: PLR0913 - reading.read signature
    when_text: str, now_utc: datetime, tz_name: str, llm_complete: object, *, user_id: object,
) -> Reading | None:
    """reading.read, without the model."""
    return read(when_text, now_utc, tz_name)


# The settings the agent's words map to, for tests (reading.read_setting).
_SETTING_WORDS = {
    "stop messaging me": "reminders_off", "turn off reminders": "reminders_off", "turn reminders off": "reminders_off",
    "no more reminders": "reminders_off", "turn reminders back on": "reminders_on",
    "hide my reminder text on the lock screen": "hide_text", "show the reminder text": "show_text",
    "change my time zone to london": "time_zone", "stop suggesting promises": "promises_off",
    "suggest promises again": "promises_on", "stop suggesting deadlines": "deadlines_off",
    "suggest deadlines again": "deadlines_on",
}


async def read_setting_without_a_model(request: str, llm_complete: object, *, user_id: object) -> str | None:
    """reading.read_setting, without the model."""
    return _SETTING_WORDS.get(" ".join((request or "").lower().strip(" .!?").split()))
