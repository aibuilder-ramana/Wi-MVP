"""Reads dates out of a short quote, deterministically. The model proposes
a due date and a supporting quote; this module is how the code checks the
two agree (the quote must contain that date) without trusting the model's
arithmetic or requiring the email to spell the date the way the model did.

An ambiguous numeric date (03/04/2026 - March 4th or April 3rd) is reported
as ambiguous and never guessed.
"""
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional, Set

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_ORD = r"(?:st|nd|rd|th)?"
_MONTH_DAY = re.compile(
    rf"\b(?P<mon>[A-Za-z]{{3,9}})\.?\s+(?P<day>\d{{1,2}}){_ORD}(?:,?\s+(?P<year>\d{{4}}))?\b")
_DAY_MONTH = re.compile(
    rf"\b(?P<day>\d{{1,2}}){_ORD}(?:\s+of)?\s+(?P<mon>[A-Za-z]{{3,9}})\.?(?:,?\s+(?P<year>\d{{4}}))?\b")
_ISO = re.compile(r"\b(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})\b")
_NUMERIC = re.compile(r"(?<![\d/])(?P<a>\d{1,2})/(?P<b>\d{1,2})(?:/(?P<year>\d{4}|\d{2}))?(?![\d/])")

# Words that make a quote a statement of a deadline rather than any date
# that happens to be in the email. Two independent checks use it (the free
# prefilter, and the quote the model returns), so a sentence has to read like a
# deadline AND carry an explicit date before it counts.
#
# English is matched on word boundaries and covers inflections ("dues", "owed").
# Hindi is matched without \b because Python treats Devanagari vowel signs as
# non-word characters, which breaks boundaries inside a word. Add the other
# languages your users write here; this is a deliberate list, not a guess.
_CUE_EN = (
    r"\b(?:dues?|deadlines?|pay(?:ment)?s?\s+by|pay\s+before|payable|owed|owing|outstanding"
    r"|expires?|expired|expiring|expiration|renew(?:s|ed|al|als)?"
    r"|by|before|until|no\s+later\s+than|on\s+or\s+before|last\s+(?:day|date)|past\s+due|overdue"
    r"|cutoff|cut-off|closes?|closing|ends?|must\s+be)\b"
)
_CUE_HI = r"(?:अंतिम\s*(?:तिथि|तारीख)|देय|बकाया|भुगतान|तक|पहले)"
_CUE = re.compile(_CUE_EN + "|" + _CUE_HI, re.I)


@dataclass
class Found:
    dates: Set[date] = field(default_factory=set)
    ambiguous: bool = False


def _make(year: int, month: int, day: int) -> Optional[date]:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _infer_year(month: int, day: int, reference: date) -> Optional[date]:
    """The year-less date's next occurrence on or after a week before the
    email's own date (a bill written "due Nov 14" in a November email)."""
    floor = reference - timedelta(days=7)
    for year in (reference.year, reference.year + 1):
        candidate = _make(year, month, day)
        if candidate is not None and candidate >= floor:
            return candidate
    return None


def _year(raw: Optional[str]) -> Optional[int]:
    if raw is None:
        return None
    value = int(raw)
    return 2000 + value if value < 100 else value


def find_dates(text: str, reference: date) -> Found:
    """Every date written in `text`. `reference` (the email's own date)
    only fills in a missing year."""
    found = Found()
    text = text or ""

    def add(year: Optional[int], month: int, day: int) -> None:
        candidate = _make(year, month, day) if year else _infer_year(month, day, reference)
        if candidate is not None:
            found.dates.add(candidate)

    for match in _ISO.finditer(text):
        add(int(match["year"]), int(match["month"]), int(match["day"]))
    for pattern in (_MONTH_DAY, _DAY_MONTH):
        for match in pattern.finditer(text):
            month = _MONTHS.get(match["mon"].lower())
            if month is not None:
                add(_year(match["year"]), month, int(match["day"]))
    for match in _NUMERIC.finditer(text):
        a, b, year = int(match["a"]), int(match["b"]), _year(match["year"])
        if a > 12 and b <= 12:            # day/month: only one reading is possible
            add(year, b, a)
        elif (b > 12 and a <= 12) or (a == b and a <= 12):          # month/day, or the same either way
            add(year, a, b)
        elif a <= 12 and b <= 12:         # 03/04: March 4th or April 3rd - never guessed
            found.ambiguous = True
    return found


def date_spans(text: str) -> list:
    """(start, end) of every date-looking stretch of `text`, in order -
    used to pick the parts of a long email worth showing the model."""
    spans = []
    for pattern in (_MONTH_DAY, _DAY_MONTH):
        for match in pattern.finditer(text or ""):
            if match["mon"].lower() in _MONTHS:
                spans.append(match.span())
    for pattern in (_ISO, _NUMERIC):
        spans.extend(match.span() for match in pattern.finditer(text or ""))
    return sorted(spans)


def cue_positions(text: str) -> list:
    return [match.start() for match in _CUE.finditer(text or "")]


def has_deadline_cue(text: str) -> bool:
    return bool(_CUE.search(text or ""))


def quote_supports(evidence: str, due: date, reference: date) -> bool:
    """True when `evidence` reads as a deadline statement and, deterministically,
    contains `due`. False when the only match would be an ambiguous
    numeric date."""
    if not has_deadline_cue(evidence):
        return False
    found = find_dates(evidence, reference)
    return due in found.dates
