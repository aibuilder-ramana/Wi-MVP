"""Reading the user's time phrase ("tomorrow at 3", "every Friday at 5pm",
"in 2 hours", "9am London time") - spec v1.2 section 3.5.

One narrow model call (fast model, JSON, metered as nudges.time_parsing
under the daily budget) turns their words into typed fields: a duration,
a day, a clock time, a part of the day, a repeat rule, an end date, a time
zone. It never returns a timestamp. Code then applies every rule
(time_rules.py): durations added to now by code, a date alone is 9 AM,
"at 5" with no am/pm, midnight-4 AM with no day asks which day, a monthly
day 29-31 asks about shorter months, never in the past. Each field is
checked (a real date and time, a valid zone, a known repeat); anything the
model wasn't sure of is confirmed with the user before it is saved.

Replaces the hand-written grammar and its model fallback (2026-12-06).
"""
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, cast, get_args
from zoneinfo import ZoneInfo

from llm_gateway.usage import Feature, LLMUsage

from . import schemas
from .recurrence import RecurrenceRule
from .time_rules import PART_OF_DAY, Resolved, valid_timezone

logger = logging.getLogger("wi_nudges.reading")

LlmComplete = schemas.LlmComplete | None
MAX_DURATION_MINUTES = 7 * 24 * 60
MAX_YEARS_AHEAD = 5
FREQS = ("daily", "weekly", "monthly")

_SYSTEM = """You read a reminder's time phrase into fields. You get the user's current local date and time, and the phrase in their words. Reply with ONLY this JSON object:
{"in_minutes": integer or null, "date": "YYYY-MM-DD" or null, "time": "HH:MM" or null, "no_am_pm": true/false, "part_of_day": "morning"|"afternoon"|"evening"|"night" or null, "repeat": null or {"freq": "daily"|"weekly"|"monthly", "interval": integer, "byday": [0-6, Monday=0] or [], "month_day": 1-31 or "last" or null}, "month_end": "last_day"|"skip" or null, "ends_on": "YYYY-MM-DD" or null, "timezone": "IANA name" or null, "weekday": 0-6 or null, "next_weekday": true/false, "sure": true/false}
- "in_minutes": ONLY for a length of time from now in minutes or hours ("in 5 mins", "another 5 minutes", "after an hour", "2 hours", "half an hour" -> 30). Never also a date or time. A span of days or weeks ("in 3 days") is a "date" instead.
- "date": the day, ONLY if the phrase names one ("tomorrow", "friday", "next Tuesday", "Dec 3", "in 3 days", "the thursday after next"). A weekday means the next one still ahead (today only if the time is still ahead today) - copy its date from "Days", which lists today and the next 7 days with their year. null when no day is named ("at 3pm", "tonight").
- "time": a clock time the phrase gives, 24-hour ("3pm" -> "15:00", "noon" -> "12:00", "at 5" -> "05:00"). "no_am_pm": true when the hour was said without am/pm and isn't a 24-hour time ("at 5", "at 9:30"). null when no clock time is given.
- "part_of_day": "this morning", "in the afternoon", "evening", "tonight" -> night. null otherwise.
- "repeat": for "every ...", "daily", "weekly", "on weekdays" (byday [0,1,2,3,4]), "every other week" (interval 2), "every month on the 15th" (month_day 15), "on the last day of the month" ("last"). null for a one-off.
- "month_end": only if they said what to do in months without that day ("use the last day" / "skip them").
- "ends_on": the last day of a repeat ("until Dec 31", "for 3 weeks" -> that date). null otherwise.
- "timezone": only if the phrase names a zone or place for the time ("9am London time", "3pm Pacific", "in IST"), as an IANA name. null otherwise.
- "weekday": the day of the week the phrase names ("friday", "on Monday", "somvar"), Monday=0 ... Sunday=6; null if it names none. For a repeat, null (the repeat's byday has it).
- "next_weekday": true when the phrase says "next" + a weekday ("next Friday", "agle shukravar") - people mean different Fridays by it.
- "sure": false if the phrase is unusual or you had to guess what it means; true for ordinary phrases.
- Hindi / Hinglish: "kal" = tomorrow when said of the future, "parso" = the day after tomorrow, "aaj" = today, "subah" = morning, "dopahar" = afternoon, "shaam" = evening, "raat" = night, "baje" = o'clock ("5 baje" is "at 5", no am/pm), "agle hafte" = next week, "har" = every ("har somvar" = every Monday). Weekdays: somvar, mangalvar, budhvar, guruvar, shukravar, shanivar, ravivar.
If the phrase gives no time at all, reply with every field null and "sure": false."""


@dataclass(frozen=True)
class Reading:
    """The phrase, as typed fields. Every field already checked."""
    in_minutes: int | None = None
    day: date | None = None
    clock: time | None = None
    no_am_pm: bool = False
    part_of_day: str | None = None
    repeat: RecurrenceRule | None = None
    month_end: str | None = None
    ends_on: date | None = None
    timezone: str | None = None
    sure: bool = False
    bad_date: bool = False             # the model gave a day that doesn't exist ("February 30")
    weekday: int | None = None         # the weekday the phrase names (Monday 0), to check the date against
    next_weekday: bool = False         # "next Friday": which Friday people mean varies

    @property
    def gives_a_time(self) -> bool:
        # A named weekday alone is a day: code places it when the model gave no date (time_rules).
        return bool(self.in_minutes or self.day or self.clock or self.part_of_day or self.repeat
                    or self.weekday is not None)


def _day(value: Any) -> tuple[date | None, bool]:
    if not value:
        return None, False
    try:
        return date.fromisoformat(str(value)), False
    except ValueError:
        return None, True


def _clock(value: Any) -> time | None:
    try:
        return time.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def _weekday(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 6 else None


def _repeat(value: Any) -> RecurrenceRule | None:
    if not isinstance(value, dict) or value.get("freq") not in FREQS:
        return None
    rule: RecurrenceRule = {"freq": value["freq"]}
    interval = value.get("interval")
    rule["interval"] = interval if isinstance(interval, int) and not isinstance(interval, bool) and interval >= 1 else 1
    byday = value.get("byday") or []
    if rule["freq"] == "weekly" and isinstance(byday, list):
        days = sorted({d for d in byday if isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6})
        if days:
            rule["byday"] = days
    month_day = value.get("month_day")
    if rule["freq"] == "monthly" and (month_day == "last" or (isinstance(month_day, int) and 1 <= month_day <= 31)):
        rule["month_day"] = month_day
    return rule


def parse(raw: str) -> Reading:
    """The model's JSON, checked field by field - anything malformed is
    dropped, never guessed."""
    data = json.loads(raw)
    if not isinstance(data, dict):
        return Reading()
    minutes = data.get("in_minutes")
    in_minutes = minutes if isinstance(minutes, int) and not isinstance(minutes, bool) \
        and 1 <= minutes <= MAX_DURATION_MINUTES else None
    day, bad_date = _day(data.get("date"))
    ends_on, _ = _day(data.get("ends_on"))
    part = data.get("part_of_day") if data.get("part_of_day") in PART_OF_DAY else None
    zone = str(data.get("timezone") or "").strip()
    month_end = data.get("month_end") if data.get("month_end") in ("last_day", "skip") else None
    return Reading(
        in_minutes=in_minutes, day=None if in_minutes else day, clock=None if in_minutes else _clock(data.get("time")),
        no_am_pm=data.get("no_am_pm") is True, part_of_day=part, repeat=_repeat(data.get("repeat")),
        month_end=month_end, ends_on=ends_on, timezone=zone if zone and valid_timezone(zone) else None,
        sure=data.get("sure") is True, bad_date=bad_date, weekday=_weekday(data.get("weekday")),
        next_weekday=data.get("next_weekday") is True,
    )


def _days(today: date) -> str:
    """Today and the next 7 days with their weekdays, so the model copies a
    weekday's date instead of counting across a month or year end (live
    2026-12-30: "Friday" on Wed 30 Dec was read as a day already past)."""
    return ", ".join(f"{d:%A} {d:%Y-%m-%d}" + (" (today)" if d == today else "")
                     for d in (today + timedelta(days=i) for i in range(8)))


async def read(
    when_text: str, now_utc: datetime, tz_name: str, llm_complete: LlmComplete, *, user_id: uuid.UUID,
) -> Reading | None:
    """The phrase read against the user's local now; None when it can't be
    read (no model, a failed call) - the caller asks the user."""
    if llm_complete is None or not (when_text or "").strip():
        return None
    now_local = now_utc.astimezone(ZoneInfo(tz_name))
    prompt = f"Now: {now_local:%Y-%m-%d %H:%M} ({now_local:%A}). Days: {_days(now_local.date())}. Phrase: {when_text[:300]!r}"
    try:
        return parse(await llm_complete(_SYSTEM, prompt, LLMUsage(Feature.NUDGES_TIME_PARSING, user_id)))
    except Exception:
        logger.warning("reading the time phrase failed", exc_info=True)
        return None



SETTINGS: tuple[str, ...] = get_args(schemas.Setting)

_SETTING_SYSTEM = """A user of a WhatsApp reminders assistant asked to change a reminder setting. Which one? Reply with ONLY {"setting": one of the names below, or null if it is none of them or unclear}:
- "time_zone": change the time zone they're in ("I'm in London now", "use New York time")
- "reminders_off": stop all reminder messages ("stop messaging me", "turn reminders off", "no more reminders")
- "reminders_on": start them again ("turn reminders back on")
- "hide_text": reminder notifications without their text ("hide the text", "private on my lock screen")
- "show_text": show the text again
- "promises_off" / "promises_on": stop / restart suggestions about things they promised in email
- "deadlines_off" / "deadlines_on": stop / restart suggestions about deadlines in their email"""


async def read_setting(request: str, llm_complete: LlmComplete, *, user_id: uuid.UUID) -> schemas.Setting | None:
    """The setting a settings request asks for, when the agent's call didn't
    name one - one narrow call, the answer checked against the known
    settings. None: unclear, no model or a failed call (the user is asked)."""
    if llm_complete is None or not (request or "").strip():
        return None
    try:
        data = json.loads(await llm_complete(_SETTING_SYSTEM, f"Their message: {request[:300]!r}",
                                             LLMUsage(Feature.NUDGES_SETTINGS, user_id)))
    except Exception:
        logger.warning("reading the setting failed", exc_info=True)
        return None
    setting = data.get("setting") if isinstance(data, dict) else None
    return cast("schemas.Setting", setting) if setting in SETTINGS else None
