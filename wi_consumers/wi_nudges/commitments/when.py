"""Turns the user's own deadline words ("by Friday", "next Tuesday", "this week")
into one calendar date, in pure code. The model only finds the words; it never
supplies the date that is used. The set of phrases is CLOSED: anything not in it
is dropped with a reason, never guessed.

Matching is on the lower-cased expression. Several phrases that point at
different days ("tomorrow or Friday") are ambiguous and dropped.
"""
import calendar
import re
from dataclasses import dataclass, field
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
    phrase: str | None = None         # an approximate phrase that was read as a fixed day ("this week")
    rule: str = ""                       # which rule matched (funnel / review)

    @property
    def assumption(self) -> str | None:
        """The sentence shown to the user when a phrase was read as a day."""
        return f"I'll treat “{self.phrase}” as by {_long(self.due)}" if self.phrase else None


def _week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _long(day: date) -> str:
    return f"{day:%A}, {day:%B} {day.day}"


def _next_weekday_after(sent: date, weekday: int) -> date:
    return sent + timedelta(days=(weekday - sent.weekday()) % 7 or 7)


def _day_of_month(sent: date, dom: int) -> date | None:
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


@dataclass
class _Scan:
    """Working state while one expression is read: the cleaned text, the send
    date, the weekdays named but not yet placed, and the dates found so far."""
    text: str
    sent: date
    weekdays: list[int]
    candidates: list[Resolved] = field(default_factory=list)
    has_absolute: bool = False

    @property
    def friday_this(self) -> date:
        return _week_start(self.sent) + timedelta(days=4)

    @property
    def weekend(self) -> bool:
        return self.sent.weekday() >= 5

    def add(self, day: date, rule: str, phrase: str | None = None) -> None:
        self.candidates.append(Resolved(day, phrase, rule))


def _clean(expression: str) -> str:
    return re.sub(r"\s+", " ", (expression or "").lower()).strip(" .,;:!?\"'“”")


def _refusal(text: str) -> str | None:
    """The reason to stop before reading any date: empty, vague, or recurring."""
    if not text:
        return UNRESOLVABLE
    if _VAGUE.search(text):
        return VAGUE
    if _RECURRING.search(text) or _AFTER_NEXT.search(text):
        return UNRESOLVABLE
    return None


def _near_days(scan: _Scan) -> str | None:
    """today / tonight / tomorrow / the day after tomorrow."""
    if _AFTER_TOMORROW.search(scan.text):
        scan.add(scan.sent + timedelta(days=2), "day_after_tomorrow")
    elif _TOMORROW.search(scan.text):
        scan.add(scan.sent + timedelta(days=1), "tomorrow")
    if _TONIGHT.search(scan.text):
        scan.add(scan.sent, "today")
    return None


def _this_week(scan: _Scan) -> str | None:
    """"this week", or a weekday "this week" (which consumes the weekday)."""
    if scan.weekdays:
        wd = scan.weekdays[0]
        day = _week_start(scan.sent) + timedelta(days=wd)
        scan.add(day if day > scan.sent else _next_weekday_after(scan.sent, wd), "weekday")
        scan.weekdays = []              # consumed
        return None
    if scan.weekend:
        return AMBIGUOUS
    scan.add(scan.friday_this, "this_week", "this week")
    return None


def _weeks_and_months(scan: _Scan) -> str | None:
    """next week / this week / end of week / end of month."""
    text, sent = scan.text, scan.sent
    if _NEXT_WEEK.search(text):
        if scan.weekdays:
            scan.add(_week_start(sent) + timedelta(days=7 + scan.weekdays[0]), "weekday_next_week")
        else:
            scan.add(scan.friday_this + timedelta(days=7), "next_week", "next week")
    elif _THIS_WEEK.search(text):
        reason = _this_week(scan)
        if reason:
            return reason
    if _EOW.search(text):
        if scan.weekend:
            return AMBIGUOUS
        scan.add(scan.friday_this, "end_of_week")
    if _EOM.search(text):
        scan.add(date(sent.year, sent.month, calendar.monthrange(sent.year, sent.month)[1]), "end_of_month")
    return None


def _spans(scan: _Scan) -> str | None:
    """in a few days / in a few weeks (vague) / in N days or weeks."""
    if _FEW_DAYS.search(scan.text):
        scan.add(scan.sent + timedelta(days=3), "few_days", "in a few days")
        return None
    if _IN_FEW_WEEKS.search(scan.text):
        return VAGUE
    match = _IN_N.search(scan.text)
    if match:
        raw = match.group(1)
        count = int(raw) if raw.isdigit() else _NUMBER_WORDS[raw]
        days = count * (7 if match.group(2).startswith("week") else 1)
        if count == 0:
            return UNRESOLVABLE
        scan.add(scan.sent + timedelta(days=days), "in_n")
    return None


def _absolute(scan: _Scan) -> str | None:
    """A written calendar date ("Nov 12"); it must agree with any weekday named."""
    absolute = dates.find_dates(scan.text, scan.sent)
    if absolute.ambiguous and not absolute.dates:
        return AMBIGUOUS
    if not absolute.dates:
        # A month and a number the reader could not pair falls through to unresolvable.
        return None
    if len(absolute.dates) > 1 or absolute.ambiguous:
        return AMBIGUOUS
    (only,) = absolute.dates
    if scan.weekdays and only.weekday() != scan.weekdays[0]:
        return AMBIGUOUS                # "Friday, Nov 12" when Nov 12 is not a Friday: unclear which was meant
    scan.add(only, "absolute")
    scan.weekdays = []
    scan.has_absolute = True
    return None


def _day_of_month_step(scan: _Scan) -> str | None:
    """"the 13th" (only when no full date was written)."""
    dom = _DAY_OF_MONTH.search(scan.text) if not scan.has_absolute else None
    if not dom:
        return None
    if scan.weekdays:
        return AMBIGUOUS                # "Friday the 13th"
    dom_day = _day_of_month(scan.sent, int(dom.group(1)))
    if dom_day is None:
        return UNRESOLVABLE
    scan.add(dom_day, "day_of_month")
    return None


def _bare_weekday(scan: _Scan) -> str | None:
    """A weekday no earlier rule placed: "next Friday", or plain "Friday"."""
    if not scan.weekdays or any(c.rule in ("weekday_next_week", "weekday") for c in scan.candidates):
        return None
    nxt = _NEXT_WEEKDAY.search(scan.text)
    if nxt:
        scan.add(_week_start(scan.sent) + timedelta(days=7 + _WEEKDAYS[nxt.group(1)]), "next_weekday")
    elif scan.sent.weekday() == scan.weekdays[0]:
        return AMBIGUOUS                # "Friday" said on a Friday: today, or next week?
    else:
        scan.add(_next_weekday_after(scan.sent, scan.weekdays[0]), "weekday")
    return None


_STEPS = (_near_days, _weeks_and_months, _spans, _absolute, _day_of_month_step, _bare_weekday)


def _pick(candidates: list[Resolved]) -> Resolved | str:
    """One date all candidates agree on, or why not."""
    distinct = {c.due for c in candidates}
    if not candidates:
        return UNRESOLVABLE
    if len(distinct) > 1:
        return AMBIGUOUS
    # Several rules agreeing on one date ("end of this week"): keep the one that carries a phrase.
    return next((c for c in candidates if c.phrase), candidates[0])


def resolve(expression: str, sent: date) -> Resolved | str:
    """A Resolved date, or the reason none could be given (vague_date,
    ambiguous_date, unresolvable_date)."""
    text = _clean(expression)
    refusal = _refusal(text)
    if refusal:
        return refusal

    weekdays = sorted({_WEEKDAYS[w] for w in _WEEKDAY_RE.findall(text)})
    if len(weekdays) > 1:
        return AMBIGUOUS
    scan = _Scan(text, sent, weekdays)
    for step in _STEPS:
        reason = step(scan)
        if reason:
            return reason

    if not scan.candidates and _EOD.search(text):
        scan.add(sent, "end_of_day")
    return _pick(scan.candidates)
