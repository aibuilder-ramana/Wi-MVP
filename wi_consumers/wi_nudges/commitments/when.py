"""Turns the user's own deadline words ("by Friday", "next Tuesday", "this week")
into one calendar date, in pure code. The model only finds the words; it never
supplies the date that is used. The set of phrases is CLOSED: anything not in it
is dropped with a reason, never guessed.

Matching is on the lower-cased expression. Several phrases that point at
different days ("tomorrow or Friday") are ambiguous and dropped.
"""
import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import List, Optional, Union

from ..deadlines import dates

# Reasons (also the funnel outcome names).
VAGUE = "vague_date"
AMBIGUOUS = "ambiguous_date"
UNRESOLVABLE = "unresolvable_date"

_WEEKDAYS = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}
_WEEKDAY_RE = re.compile(r"\b(" + "|".join(sorted(_WEEKDAYS, key=len, reverse=True)) + r")\b")
_NUMBER_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10,
}

_VAGUE = re.compile(
    r"\b(soon|shortly|later|asap|as soon as (?:possible|i can|i get)|sometime|some time|when i can|when i get (?:a chance|the chance|to it)"
    r"|in a bit|at some point|eventually|in due course|whenever|in the near future)\b")
_RECURRING = re.compile(r"\b(every|each|weekly|daily|monthly|annually|always)\b")
_EOD = re.compile(r"\b(eod|end of (?:the )?day|cob|close of business)\b")
_TONIGHT = re.compile(r"\b(today|tonight|this (?:morning|afternoon|evening))\b")
_AFTER_TOMORROW = re.compile(r"\bday after tomorrow\b")
_TOMORROW = re.compile(r"\btomorrow\b")
_EOW = re.compile(r"\b(end of (?:the |this )?week|eow)\b")
_EOM = re.compile(r"\b(end of (?:the |this )?month|eom)\b")
_THIS_WEEK = re.compile(r"\bthis week\b")
_NEXT_WEEK = re.compile(r"\bnext week\b")
_FEW_DAYS = re.compile(r"\bin (?:the next |a |just a )?(?:few|couple(?: of)?) (?:more )?days\b")
_IN_N = re.compile(r"\bin (\d{1,3}|an?|one|two|three|four|five|six|seven|eight|nine|ten) (day|days|week|weeks)\b")
_IN_FEW_WEEKS = re.compile(r"\bin (?:a )?(?:few|couple(?: of)?|several) weeks\b")
_NEXT_WEEKDAY = re.compile(r"\bnext (" + "|".join(sorted(_WEEKDAYS, key=len, reverse=True)) + r")\b")
_DAY_OF_MONTH = re.compile(r"\b(?:the |by the |on the )?(\d{1,2})(?:st|nd|rd|th)\b")
_AFTER_NEXT = re.compile(r"\bafter next\b")
_MONTH_NAME = re.compile(r"\b(" + "|".join(sorted(dates._MONTHS, key=len, reverse=True)) + r")\b")


@dataclass(frozen=True)
class Resolved:
    due: date
    phrase: Optional[str] = None         # an approximate phrase that was read as a fixed day ("this week")
    rule: str = ""                       # which rule matched (funnel / review)

    @property
    def assumption(self) -> Optional[str]:
        """The sentence shown to the user when a phrase was read as a day."""
        return f"I'll treat “{self.phrase}” as by {_long(self.due)}" if self.phrase else None


def _week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _long(day: date) -> str:
    return f"{day:%A}, {day:%B} {day.day}"


def _next_weekday_after(sent: date, weekday: int) -> date:
    return sent + timedelta(days=(weekday - sent.weekday()) % 7 or 7)


def _day_of_month(sent: date, dom: int) -> Optional[date]:
    """The next date after `sent` whose day-of-month is `dom`; None when that day does not
    exist in the month it would land in."""
    year, month = sent.year, sent.month
    for _ in range(2):
        if dom > sent.day or (year, month) != (sent.year, sent.month):
            if dom <= calendar.monthrange(year, month)[1]:
                return date(year, month, dom)
            return None
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return None


def resolve(expression: str, sent: date) -> Union[Resolved, str]:
    """A Resolved date, or the reason none could be given (vague_date,
    ambiguous_date, unresolvable_date)."""
    text = re.sub(r"\s+", " ", (expression or "").lower()).strip(" .,;:!?\"'“”")
    if not text:
        return UNRESOLVABLE
    if _VAGUE.search(text):
        return VAGUE
    if _RECURRING.search(text) or _AFTER_NEXT.search(text):
        return UNRESOLVABLE

    weekdays = sorted({_WEEKDAYS[w] for w in _WEEKDAY_RE.findall(text)})
    if len(weekdays) > 1:
        return AMBIGUOUS
    candidates: List[Resolved] = []

    def add(day: date, rule: str, phrase: Optional[str] = None) -> None:
        candidates.append(Resolved(day, phrase, rule))

    friday_this = _week_start(sent) + timedelta(days=4)
    weekend = sent.weekday() >= 5

    if _AFTER_TOMORROW.search(text):
        add(sent + timedelta(days=2), "day_after_tomorrow")
    elif _TOMORROW.search(text):
        add(sent + timedelta(days=1), "tomorrow")
    if _TONIGHT.search(text):
        add(sent, "today")

    if _NEXT_WEEK.search(text):
        if weekdays:
            add(_week_start(sent) + timedelta(days=7 + weekdays[0]), "weekday_next_week")
        else:
            day = friday_this + timedelta(days=7)
            add(day, "next_week", "next week")
    elif _THIS_WEEK.search(text):
        if weekdays:
            wd = weekdays[0]
            day = _week_start(sent) + timedelta(days=wd)
            add(day if day > sent else _next_weekday_after(sent, wd), "weekday")
            weekdays = []               # consumed
        elif weekend:
            return AMBIGUOUS
        else:
            add(friday_this, "this_week", "this week")
    if _EOW.search(text):
        if weekend:
            return AMBIGUOUS
        add(friday_this, "end_of_week")
    if _EOM.search(text):
        add(date(sent.year, sent.month, calendar.monthrange(sent.year, sent.month)[1]), "end_of_month")

    if _FEW_DAYS.search(text):
        day = sent + timedelta(days=3)
        add(day, "few_days", "in a few days")
    elif _IN_FEW_WEEKS.search(text):
        return VAGUE
    else:
        match = _IN_N.search(text)
        if match:
            raw = match.group(1)
            count = int(raw) if raw.isdigit() else _NUMBER_WORDS[raw]
            days = count * (7 if match.group(2).startswith("week") else 1)
            if count == 0:
                return UNRESOLVABLE
            add(sent + timedelta(days=days), "in_n")

    absolute = dates.find_dates(text, sent)
    if absolute.ambiguous and not absolute.dates:
        return AMBIGUOUS
    if absolute.dates:
        if len(absolute.dates) > 1 or absolute.ambiguous:
            return AMBIGUOUS
        (only,) = absolute.dates
        if weekdays and only.weekday() != weekdays[0]:
            return AMBIGUOUS            # "Friday, Nov 12" when Nov 12 is not a Friday: unclear which was meant
        add(only, "absolute")
        weekdays = []
    elif _MONTH_NAME.search(text) and re.search(r"\d", text):
        pass                            # a month and a number the reader could not pair: fall through to unresolvable

    dom = _DAY_OF_MONTH.search(text) if not absolute.dates else None
    if dom:
        if weekdays:
            return AMBIGUOUS            # "Friday the 13th"
        day = _day_of_month(sent, int(dom.group(1)))
        if day is None:
            return UNRESOLVABLE
        add(day, "day_of_month")

    if weekdays and not any(c.rule in ("weekday_next_week", "weekday") for c in candidates):
        nxt = _NEXT_WEEKDAY.search(text)
        if nxt:
            add(_week_start(sent) + timedelta(days=7 + _WEEKDAYS[nxt.group(1)]), "next_weekday")
        elif sent.weekday() == weekdays[0]:
            return AMBIGUOUS            # "Friday" said on a Friday: today, or next week?
        else:
            add(_next_weekday_after(sent, weekdays[0]), "weekday")

    if not candidates and _EOD.search(text):
        add(sent, "end_of_day")

    distinct = {c.due for c in candidates}
    if not candidates:
        return UNRESOLVABLE
    if len(distinct) > 1:
        return AMBIGUOUS
    # Several rules agreeing on one date ("end of this week"): keep the one that carries a phrase.
    return next((c for c in candidates if c.phrase), candidates[0])
