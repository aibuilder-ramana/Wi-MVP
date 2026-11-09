"""Deterministic resolution of the user's own words ("tomorrow at 3",
"every Friday at 5pm", "in 2 hours") into a concrete due time - spec
v1.2 section 3.5. The model never produces timestamps: it passes the
phrase through verbatim and this module resolves it against an
explicitly supplied "now" and the user's verified timezone.

Everything here is pure (no I/O, no clock) so each rule is directly
testable. Anything this grammar cannot place comes back with
needs="unparsed" - the caller then tries the structured LLM fallback or
asks the user, it never guesses silently.
"""
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .recurrence import first_on_or_after, rule_needs_month_end_policy

DEFAULT_HOUR = 9
QUIET_START_HOUR = 22   # 10 PM
QUIET_END_HOUR = 8      # 8 AM
LATE_NIGHT_END_HOUR = 4  # midnight-4 AM asks which day

# Date-only -> 9 AM; this morning / afternoon / evening -> 9 AM / 3 PM / 6 PM;
# tonight -> 8 PM (spec section 3.5).
PART_OF_DAY = {"morning": (9, 0), "afternoon": (15, 0), "evening": (18, 0), "night": (20, 0)}

_WEEKDAYS = {
    "monday": 0, "mon": 0, "tuesday": 1, "tues": 1, "tue": 1, "wednesday": 2, "wed": 2,
    "thursday": 3, "thurs": 3, "thur": 3, "thu": 3, "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5, "sunday": 6, "sun": 6,
}
_WD = r"(?:monday|mon|tuesday|tues|tue|wednesday|wed|thursday|thurs|thur|thu|friday|fri|saturday|sat|sunday|sun)\b"
_MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4,
    "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8,
    "september": 9, "sept": 9, "sep": 9, "october": 10, "oct": 10, "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}
_MON = r"(?:january|jan|february|feb|march|mar|april|apr|may|june|jun|july|jul|august|aug|september|sept|sep|october|oct|november|nov|december|dec)"

# Words that may remain after the grammar has consumed everything it
# understands. Anything ELSE left over means the phrase says something we
# did not parse ("first monday of next month", "the thursday after next") -
# the caller then asks / uses the LLM fallback instead of silently
# resolving a phrase it only half understood.
_FILLER = frozenset(
    "at on the a an and of in for to by from starting start then please time sharp about around approximately "
    "exactly ish roughly remind me it that this each is be".split()
)

# Display names for common zones when the user answers "Pacific" or
# "London". 2-letter abbreviations are only trusted as a standalone answer
# (see parse_timezone_answer) - inside a longer phrase "pt"/"et" are too
# easy to false-match.
_TZ_NAMES: Dict[str, str] = {
    "pacific": "America/Los_Angeles", "pst": "America/Los_Angeles", "pdt": "America/Los_Angeles",
    "los angeles": "America/Los_Angeles", "san francisco": "America/Los_Angeles",
    "seattle": "America/Los_Angeles", "san diego": "America/Los_Angeles",
    "mountain": "America/Denver", "mst": "America/Denver", "mdt": "America/Denver",
    "denver": "America/Denver", "phoenix": "America/Phoenix",
    "central": "America/Chicago", "cst": "America/Chicago", "cdt": "America/Chicago",
    "chicago": "America/Chicago", "dallas": "America/Chicago", "austin": "America/Chicago",
    "houston": "America/Chicago",
    "eastern": "America/New_York", "est": "America/New_York", "edt": "America/New_York",
    "new york": "America/New_York", "nyc": "America/New_York", "boston": "America/New_York",
    "miami": "America/New_York", "atlanta": "America/New_York",
    "toronto": "America/Toronto", "vancouver": "America/Vancouver",
    "london": "Europe/London", "uk": "Europe/London", "gmt": "Europe/London", "bst": "Europe/London",
    "dublin": "Europe/Dublin", "paris": "Europe/Paris", "berlin": "Europe/Berlin",
    "madrid": "Europe/Madrid", "rome": "Europe/Rome", "amsterdam": "Europe/Amsterdam",
    "cet": "Europe/Paris", "cest": "Europe/Paris",
    "india": "Asia/Kolkata", "ist": "Asia/Kolkata", "mumbai": "Asia/Kolkata", "delhi": "Asia/Kolkata",
    "bangalore": "Asia/Kolkata", "bengaluru": "Asia/Kolkata", "hyderabad": "Asia/Kolkata",
    "chennai": "Asia/Kolkata", "kolkata": "Asia/Kolkata", "pune": "Asia/Kolkata",
    "dubai": "Asia/Dubai", "singapore": "Asia/Singapore", "tokyo": "Asia/Tokyo", "jst": "Asia/Tokyo",
    "hong kong": "Asia/Hong_Kong", "sydney": "Australia/Sydney", "melbourne": "Australia/Melbourne",
    "auckland": "Pacific/Auckland", "utc": "UTC",
}
_TZ_SHORT = {"pt": "America/Los_Angeles", "mt": "America/Denver", "ct": "America/Chicago", "et": "America/New_York"}


@dataclass
class Resolved:
    due_local: Optional[datetime] = None      # naive wall-clock in `tz`
    due_utc: Optional[datetime] = None
    tz: str = "UTC"
    recurrence: Optional[dict] = None
    ends_on: Optional[date] = None
    assumptions: List[str] = field(default_factory=list)
    explicit_time: bool = False
    # None when resolved; otherwise why the caller must ask instead:
    # which_day | past | unparsed | month_end
    needs: Optional[str] = None
    question: Optional[str] = None
    # which_day only: the two candidate naive wall-clock datetimes.
    candidates: List[datetime] = field(default_factory=list)
    # A model-read result (parser_fallback) is confirmed with the user before
    # a reminder is created, except a plain duration from now ("another 5
    # mins"), which code computes exactly and the reply states in full.
    confirm: bool = False


# ---------------------------------------------------------------- tz helpers

def valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False


# Calling code -> zone, only for countries that use a single zone. Countries
# spanning several (+1, +7, +55, +61, +52, +62...) are deliberately absent:
# a wrong guess there would schedule reminders hours off, so they are asked.
_PHONE_ZONES = {
    "91": "Asia/Kolkata", "44": "Europe/London", "353": "Europe/Dublin", "33": "Europe/Paris",
    "49": "Europe/Berlin", "34": "Europe/Madrid", "39": "Europe/Rome", "31": "Europe/Amsterdam",
    "32": "Europe/Brussels", "41": "Europe/Zurich", "43": "Europe/Vienna", "46": "Europe/Stockholm",
    "47": "Europe/Oslo", "45": "Europe/Copenhagen", "358": "Europe/Helsinki", "48": "Europe/Warsaw",
    "65": "Asia/Singapore", "60": "Asia/Kuala_Lumpur", "66": "Asia/Bangkok", "84": "Asia/Ho_Chi_Minh",
    "63": "Asia/Manila", "81": "Asia/Tokyo", "82": "Asia/Seoul", "852": "Asia/Hong_Kong", "86": "Asia/Shanghai",
    "971": "Asia/Dubai", "966": "Asia/Riyadh", "974": "Asia/Qatar", "92": "Asia/Karachi", "880": "Asia/Dhaka",
    "94": "Asia/Colombo", "977": "Asia/Kathmandu", "972": "Asia/Jerusalem", "27": "Africa/Johannesburg",
    "234": "Africa/Lagos", "254": "Africa/Nairobi", "64": "Pacific/Auckland",
}
_PHONE_CODES = tuple(sorted(_PHONE_ZONES, key=len, reverse=True))


def phone_timezone(phone: Optional[str]) -> Optional[str]:
    """The zone of an E.164 number's country, when that country has one zone."""
    raw = (phone or "").strip()
    if not raw.startswith("+"):
        return None
    digits = "".join(c for c in raw if c.isdigit())
    for code in _PHONE_CODES:
        if digits.startswith(code):
            return _PHONE_ZONES[code]
    return None


def parse_timezone_answer(text: str) -> Optional[str]:
    """A user's answer to "what time zone are you in?" -> IANA name."""
    cleaned = re.sub(r"[^a-z/_ ]", " ", (text or "").lower().replace("'", "")).strip()
    cleaned = re.sub(r"\b(time|timezone|zone|standard|daylight|i'?m in|i am in|in)\b", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return None
    if cleaned in _TZ_NAMES:
        return _TZ_NAMES[cleaned]
    if cleaned in _TZ_SHORT:
        return _TZ_SHORT[cleaned]
    literal = (text or "").strip().replace(" ", "_")
    if "/" in literal and valid_timezone(literal):
        return literal
    return None


_FRIENDLY_TZ = {
    "America/Los_Angeles": "Pacific", "America/Denver": "Mountain", "America/Phoenix": "Arizona",
    "America/Chicago": "Central", "America/New_York": "Eastern", "Asia/Kolkata": "India",
    "Europe/London": "UK", "Europe/Paris": "Central European", "Asia/Tokyo": "Japan",
    "Asia/Singapore": "Singapore", "Asia/Dubai": "Gulf", "Australia/Sydney": "Sydney", "UTC": "UTC",
}


def friendly_tz(name: str) -> str:
    """"Pacific" for America/Los_Angeles, else the city part of the name."""
    return _FRIENDLY_TZ.get(name) or name.split("/")[-1].replace("_", " ")


def find_timezone_hint(text: str) -> Optional[str]:
    """An explicit timezone or place inside a request ("3pm Pacific",
    "9am in London"). Multi-letter names only, plus 2-letter abbreviations
    directly after a clock time.
    """
    lowered = (text or "").lower()
    for name in sorted(_TZ_NAMES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(name)}\b", lowered):
            return _TZ_NAMES[name]
    match = re.search(r"\d\s*(?:am|pm)?\s+(pt|mt|ct|et)\b", lowered)
    if match:
        return _TZ_SHORT[match.group(1)]
    match = re.search(r"\b([a-z]+/[a-z_]+(?:/[a-z_]+)?)\b", (text or ""), re.IGNORECASE)
    if match and valid_timezone(match.group(1)):
        return match.group(1)
    return None


def strip_timezone_hint(text: str) -> str:
    """Removes the timezone words so they don't confuse the date/time grammar."""
    lowered = text or ""
    for name in sorted(_TZ_NAMES, key=len, reverse=True):
        lowered = re.sub(rf"\b(?:in\s+)?{re.escape(name)}(?:\s+time)?\b", " ", lowered, flags=re.IGNORECASE)
    lowered = re.sub(r"(?<=\d)(\s*(?:am|pm))?\s+(?:pt|mt|ct|et)\b", lambda m: m.group(1) or "", lowered, flags=re.IGNORECASE)
    lowered = re.sub(r"\b[A-Za-z]+/[A-Za-z_]+(?:/[A-Za-z_]+)?\b", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def localize(naive_local: datetime, tz: ZoneInfo) -> datetime:
    """Wall-clock -> aware UTC. A time inside a spring-forward gap moves to
    the next valid instant (02:30 that day becomes 03:30); an ambiguous
    fall-back time uses its first occurrence.
    """
    return naive_local.replace(tzinfo=tz, fold=0).astimezone(timezone.utc)


def to_local(instant_utc: datetime, tz_name: str) -> datetime:
    return instant_utc.astimezone(ZoneInfo(tz_name)).replace(tzinfo=None)


def apply_quiet_hours(candidate_local: datetime) -> Tuple[datetime, bool]:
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


# ------------------------------------------------------------------ grammar

def _normalize(text: str) -> str:
    text = (text or "").lower().replace("a.m.", "am").replace("p.m.", "pm")
    text = re.sub(r"[,;!?]", " ", text)
    text = re.sub(r"\bo'clock\b", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _remove(text: str, match: "re.Match") -> str:
    return (text[:match.start()] + " " + text[match.end():]).strip()


def _monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _parse_weekdays(chunk: str) -> List[int]:
    found = []
    for token in re.findall(_WD, chunk):
        value = _WEEKDAYS[token]
        if value not in found:
            found.append(value)
    return sorted(found)


def _extract_recurrence(text: str) -> Tuple[Optional[dict], str]:
    """Pulls a recurrence phrase out of `text`. Returns (rule, remaining).
    The rule is the storable dict (see recurrence.py); month_day/byday may
    stay None when the phrase leaves them to the first due date.
    """
    rule: Optional[dict] = None

    m = re.search(rf"\bevery\s+(other\s+)?((?:{_WD}(?:\s*(?:,|and|&)?\s*)?)+)", text)
    if m:
        days = _parse_weekdays(m.group(2))
        if days:
            rule = {"freq": "weekly", "interval": 2 if m.group(1) else 1, "byday": days}
            return rule, _remove(text, m)
    m = re.search(r"\bevery\s+weekday\b|\b(?:on\s+)?weekdays\b", text)
    if m:
        return {"freq": "weekly", "interval": 1, "byday": [0, 1, 2, 3, 4]}, _remove(text, m)
    m = re.search(r"\bevery\s+weekend\b", text)
    if m:
        return {"freq": "weekly", "interval": 1, "byday": [5, 6]}, _remove(text, m)
    m = re.search(r"\bevery\s+(\d+|other)\s+(day|week|month)s?\b", text)
    if m:
        interval = 2 if m.group(1) == "other" else max(1, int(m.group(1)))
        rule = {"freq": {"day": "daily", "week": "weekly", "month": "monthly"}[m.group(2)], "interval": interval}
        return rule, _remove(text, m)
    m = re.search(r"\b(?:every\s+day|everyday|daily|each\s+day)\b", text)
    if m:
        return {"freq": "daily", "interval": 1}, _remove(text, m)
    m = re.search(r"\b(?:every\s+week|weekly|each\s+week)\b", text)
    if m:
        return {"freq": "weekly", "interval": 1}, _remove(text, m)
    m = re.search(r"\b(?:every\s+month|monthly|each\s+month)\b", text)
    if m:
        return {"freq": "monthly", "interval": 1}, _remove(text, m)
    m = re.search(rf"\b(?:each|every)\s+({_WD})\b", text)  # covered above, kept for "each friday"
    if m:
        return {"freq": "weekly", "interval": 1, "byday": [_WEEKDAYS[m.group(1)]]}, _remove(text, m)
    return None, text


def _extract_month_day(text: str, rule: dict) -> Tuple[dict, str]:
    """For a monthly rule: "on the 15th" / "on the last day"."""
    # An explicit day number wins - "on the 31st, use the last day" is the
    # 31st with a month-end policy, not "the last day of every month".
    m = re.search(r"\b(?:on\s+)?(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)\b", text)
    if m and 1 <= int(m.group(1)) <= 31:
        rule["month_day"] = int(m.group(1))
        return rule, _remove(text, m)
    m = re.search(r"\b(?:on\s+)?the\s+last\s+day(?:\s+of\s+(?:the\s+|each\s+|every\s+)?month)?\b", text)
    if m:
        rule["month_day"] = "last"
        return rule, _remove(text, m)
    return rule, text


def _extract_month_end_policy(text: str, rule: dict) -> Tuple[dict, str]:
    if rule.get("freq") != "monthly" or not isinstance(rule.get("month_day"), int) or rule["month_day"] < 29:
        return rule, text
    if re.search(r"\bskip\b", text):
        rule["month_end"] = "skip"
        text = re.sub(r"\bskip(?:\s+(?:those|short|shorter|them|the))*(?:\s+months?)?\b", " ", text)
    elif re.search(r"\blast\s+day\b", text):
        rule["month_end"] = "last_day"
        text = re.sub(r"\b(?:use\s+)?(?:the\s+)?last\s+day(?:\s+(?:of|for)\s+(?:those\s+|shorter\s+|short\s+)?months?)?\b", " ", text)
    return rule, text


def _extract_until(text: str, today: date) -> Tuple[Optional[date], str]:
    m = re.search(r"\b(?:until|till|through|thru|ending|ends?)\s+(.+)$", text)
    if m:
        parsed, _kind, _rest = _extract_date(m.group(1), today)
        if parsed:
            return parsed, text[:m.start()].strip()
    m = re.search(r"\bfor\s+(?:the\s+next\s+)?(\d+)\s+(day|week|month)s?\b", text)
    if m:
        n = int(m.group(1))
        days = {"day": n, "week": 7 * n, "month": 30 * n}[m.group(2)]
        return today + timedelta(days=days), _remove(text, m)
    return None, text


def _extract_duration(text: str) -> Tuple[Optional[timedelta], bool, str]:
    """"in 2 hours" / "in half an hour". Returns (delta, is_day_scale, rest)."""
    m = re.search(r"\bin\s+half\s+an?\s+hour\b", text)
    if m:
        return timedelta(minutes=30), False, _remove(text, m)
    m = re.search(r"\bin\s+(?:an?|one)\s+(minute|hour|day|week)\b", text)
    if m:
        unit = m.group(1)
        return {"minute": timedelta(minutes=1), "hour": timedelta(hours=1),
                "day": timedelta(days=1), "week": timedelta(weeks=1)}[unit], unit in ("day", "week"), _remove(text, m)
    m = re.search(r"\bin\s+(\d+(?:\.\d+)?)\s*(minutes?|mins?|hours?|hrs?|days?|weeks?)\b", text)
    if m:
        n = float(m.group(1))
        unit = m.group(2)
        if unit.startswith("min"):
            delta, day_scale = timedelta(minutes=n), False
        elif unit.startswith(("hour", "hr")):
            delta, day_scale = timedelta(hours=n), False
        elif unit.startswith("day"):
            delta, day_scale = timedelta(days=n), True
        else:
            delta, day_scale = timedelta(weeks=n), True
        return delta, day_scale, _remove(text, m)
    return None, False, text


def _extract_time(text: str) -> Tuple[Optional[Tuple[int, int]], bool, Optional[str], str]:
    """Returns ((hour, minute), is_bare_hour, note, remaining). is_bare_hour
    marks "at 5" with no am/pm, which the caller disambiguates."""
    m = re.search(r"\b(noon|midday)\b", text)
    if m:
        return (12, 0), False, None, _remove(text, m)
    m = re.search(r"\bmidnight\b", text)
    if m:
        return (0, 0), False, None, _remove(text, m)
    m = re.search(r"\b(?:at\s+)?(\d{1,2}):(\d{2})\s*(am|pm)?\b", text)
    if m:
        hour, minute, meridiem = int(m.group(1)), int(m.group(2)), m.group(3)
        if minute < 60 and (hour <= 12 if meridiem else hour <= 23):
            if meridiem:
                hour = (hour % 12) + (12 if meridiem == "pm" else 0)
            return (hour, minute), False, None, _remove(text, m)
    m = re.search(r"\b(?:at\s+)?(\d{1,2})\s*(am|pm)\b", text)
    if m and 1 <= int(m.group(1)) <= 12:
        hour = (int(m.group(1)) % 12) + (12 if m.group(2) == "pm" else 0)
        return (hour, 0), False, None, _remove(text, m)
    m = re.search(r"\bat\s+(\d{1,2})\b(?!\s*(?:st|nd|rd|th|:|/))", text)
    if m and 0 <= int(m.group(1)) <= 23:
        return (int(m.group(1)), 0), True, None, _remove(text, m)
    return None, False, None, text


def _bare_hour(hour: int) -> Tuple[int, str]:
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


def _extract_date(text: str, today: date) -> Tuple[Optional[date], Optional[str], str]:
    """Returns (date, kind, remaining). kind: relative | weekday | next_week
    | weekend | absolute | dom. Weekday phrases carry their own roll-forward
    rule: bare/"this" -> upcoming, "next" -> the following calendar week."""
    m = re.search(r"\bday after tomorrow\b", text)
    if m:
        return today + timedelta(days=2), "relative", _remove(text, m)
    m = re.search(r"\b(?:tomorrow|tmrw|tmr)\b", text)
    if m:
        return today + timedelta(days=1), "relative", _remove(text, m)
    m = re.search(r"\b(?:today|tonight)\b", text)
    if m:
        return today, "relative", text  # keep the word: "tonight" also sets the part of day

    m = re.search(rf"\bnext\s+week(?:\s+(?:on\s+)?({_WD}))?\b", text)
    if m:
        wd = _WEEKDAYS[m.group(1)] if m.group(1) else 0
        return _monday_of(today) + timedelta(days=7 + wd), "next_week", _remove(text, m)
    m = re.search(r"\bthis\s+weekend\b", text)
    if m:
        return today + timedelta(days=(5 - today.weekday()) % 7), "weekend", _remove(text, m)

    m = re.search(rf"\b(?:on\s+)?(?:the\s+)?(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MON})\b(?:\s+(\d{{4}}))?", text)
    if m and 1 <= int(m.group(1)) <= 31:
        return _absolute(today, _MONTHS[m.group(2)], int(m.group(1)), m.group(3)), "absolute", _remove(text, m)
    m = re.search(rf"\b(?:on\s+)?({_MON})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?", text)
    if m and 1 <= int(m.group(2)) <= 31:
        return _absolute(today, _MONTHS[m.group(1)], int(m.group(2)), m.group(3)), "absolute", _remove(text, m)
    m = re.search(r"\b(?:on\s+)?(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", text)
    if m and 1 <= int(m.group(1)) <= 12 and 1 <= int(m.group(2)) <= 31:
        year = m.group(3)
        if year and len(year) == 2:
            year = "20" + year
        return _absolute(today, int(m.group(1)), int(m.group(2)), year), "absolute", _remove(text, m)

    m = re.search(rf"\b(?:(next|this)\s+)?({_WD})\b", text)
    if m:
        wd = _WEEKDAYS[m.group(2)]
        qualifier = m.group(1)
        if qualifier == "next":
            target = _monday_of(today) + timedelta(days=7 + wd)
        else:
            target = today + timedelta(days=(wd - today.weekday()) % 7)
        return target, "weekday", _remove(text, m)

    m = re.search(r"\b(?:on\s+)?the\s+(\d{1,2})(?:st|nd|rd|th)\b|\b(?:on\s+)?(\d{1,2})(?:st|nd|rd|th)\b", text)
    if m:
        dom = int(m.group(1) or m.group(2))
        if 1 <= dom <= 31:
            return _next_day_of_month(today, dom), "dom", _remove(text, m)
    return None, None, text


def _absolute(today: date, month: int, day: int, year: Optional[str]) -> Optional[date]:
    try:
        if year:
            return date(int(year), month, day)
        candidate = date(today.year, month, day)
        return candidate if candidate >= today else date(today.year + 1, month, day)
    except ValueError:
        return None


def _next_day_of_month(today: date, dom: int) -> date:
    year, month = today.year, today.month
    for _ in range(14):
        try:
            candidate = date(year, month, dom)
            if candidate >= today:
                return candidate
        except ValueError:
            pass
        month += 1
        if month > 12:
            month, year = 1, year + 1
    return today


# ------------------------------------------------------------------ resolve

def resolve(when_text: str, now_utc: datetime, tz_name: str) -> Resolved:
    tz = ZoneInfo(tz_name)
    now_local = now_utc.astimezone(tz).replace(tzinfo=None, second=0, microsecond=0)
    today = now_local.date()
    text = _normalize(when_text)
    result = Resolved(tz=tz_name)
    if not text:
        result.needs, result.question = "unparsed", "When should I remind you?"
        return result

    rule, text = _extract_recurrence(text)
    ends_on: Optional[date] = None
    if rule is not None:
        ends_on, text = _extract_until(text, today)
        if rule["freq"] == "monthly":
            rule, text = _extract_month_day(text, rule)
            rule, text = _extract_month_end_policy(text, rule)

    delta, day_scale, text = _extract_duration(text) if rule is None else (None, False, text)
    if delta is not None and not day_scale:
        due_local = (now_utc + delta).astimezone(tz).replace(tzinfo=None, second=0, microsecond=0)
        result.due_local, result.explicit_time = due_local, True
        result.due_utc = localize(due_local, tz)
        return result

    clock, bare, _note, text = _extract_time(text)
    date_value, date_kind, text = _extract_date(text, today)
    if delta is not None and day_scale:
        date_value, date_kind = today + delta, "relative"

    part = None
    for word, hm in (("tonight", PART_OF_DAY["night"]), ("this morning", PART_OF_DAY["morning"]),
                     ("this afternoon", PART_OF_DAY["afternoon"]), ("this evening", PART_OF_DAY["evening"]),
                     ("morning", PART_OF_DAY["morning"]), ("afternoon", PART_OF_DAY["afternoon"]),
                     ("evening", PART_OF_DAY["evening"]), ("night", PART_OF_DAY["night"])):
        if re.search(rf"\b{word}\b", text):
            part = hm
            break

    text = re.sub(r"\b(?:this\s+)?(?:morning|afternoon|evening|night)\b|\b(?:today|tonight)\b", " ", text)
    if [w for w in re.findall(r"[a-z0-9']+", text) if w not in _FILLER]:
        result.needs = "unparsed"
        result.question = "I couldn't work out when you mean - try something like \"in 5 minutes\", \"tomorrow at 3pm\" or \"Friday morning\"."
        return result

    if clock is None and part is None and date_value is None and rule is None:
        result.needs, result.question = "unparsed", "I couldn't work out when you mean - try something like \"in 5 minutes\", \"tomorrow at 3pm\" or \"Friday morning\"."
        return result

    # Time of day: explicit clock beats a part-of-day word beats the 9 AM default.
    if clock is not None:
        hour, minute = clock
        if bare:
            hour, note = _bare_hour(hour)
            if note:
                result.assumptions.append(f"assuming {note}")
        result.explicit_time = True
    elif part is not None:
        hour, minute = part
    else:
        hour, minute = DEFAULT_HOUR, 0
        result.assumptions.append("9:00 AM by default")
    clock_time = time(hour % 24, minute)

    # Midnight-4 AM with no day given is ambiguous: tonight or tomorrow night?
    if (clock is not None and clock_time.hour < LATE_NIGHT_END_HOUR and date_value is None and rule is None):
        first = datetime.combine(today, clock_time)
        if first <= now_local:
            first += timedelta(days=1)
        second = first + timedelta(days=1)
        result.needs = "which_day"
        result.candidates = [first, second]
        result.question = "Which day do you mean?"
        return result

    if rule is not None:
        rule.setdefault("interval", 1)
        if rule["freq"] == "weekly" and not rule.get("byday"):
            anchor_day = date_value or today
            rule["byday"] = [anchor_day.weekday()]
        if rule["freq"] == "monthly" and "month_day" not in rule:
            rule["month_day"] = (date_value or today).day
        if rule_needs_month_end_policy(rule):
            result.needs = "month_end"
            result.question = (f"Some months don't have a {rule['month_day']}th. "
                               "Should I use the last day of those months, or skip them?")
            result.recurrence = rule
            return result
        start_floor = datetime.combine(date_value, clock_time) if date_value else now_local
        first_due = first_on_or_after(rule, start_floor, clock_time, strictly_after=now_local)
        if first_due is None or (ends_on and first_due.date() > ends_on):
            result.needs, result.question = "past", "That schedule has already ended - give me a later end date."
            return result
        result.recurrence, result.ends_on = rule, ends_on
        due_local = first_due
    else:
        if date_value is None:
            date_value = today
            if datetime.combine(date_value, clock_time) <= now_local:
                date_value += timedelta(days=1)
                result.assumptions.append("next time that comes around")
        due_local = datetime.combine(date_value, clock_time)
        if due_local <= now_local and date_kind in ("weekday", "weekend"):
            # "friday at 9am" said on Friday afternoon means next Friday.
            due_local += timedelta(days=7)
        elif due_local <= now_local and date_kind == "dom":
            due_local = datetime.combine(_next_day_of_month(date_value + timedelta(days=1), date_value.day), clock_time)
        if due_local <= now_local:
            result.needs = "past"
            result.question = "That time has already passed - when should I remind you instead?"
            return result

    result.due_local = due_local
    result.due_utc = localize(due_local, tz)
    return result
