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

# A money amount ("$3", "₹1,200", "Rs. 500", "EUR 20", "20 USD") - on its own a strong sign that
# an email asks for or reports a payment, which is what lets "Payment to Minol for $3 on Nov 18th"
# (no deadline word at all) reach the model.
_MONEY = re.compile(
    r"(?:[$€£₹]|\b(?:rs|inr|usd|eur|gbp|cad|aud|chf)\b\.?)\s?\d[\d,]*(?:\.\d+)?"
    r"|\d[\d,]*(?:\.\d+)?\s?(?:usd|eur|gbp|inr|cad|aud|chf)\b", re.I)
# Words that make a dated sentence an obligation even without a deadline word.
_OBLIGATION = re.compile(
    r"\b(?:pay(?:ment|ments|able)?|bills?|invoices?|fees?|rent|premium|taxes|tax|renew\w*|subscription|"
    r"submit|register|registration|filing|instal+ments?|emi|charge[sd]?|debit(?:ed)?|balance|"
    r"settle|remit\w*|due|deadline)\b", re.I)

# The events beyond "upcoming deadline". Each is a sentence-level statement, checked in the quote.
_CUE_OVERDUE_STRONG = re.compile(
    r"\b(?:overdue|over\s+due|past\s+due|final\s+(?:notice|reminder|demand)|delinquent|delinquency|"
    r"missed\s+(?:your\s+)?payment|late\s+(?:fee|payment|charge)|failed\s+to\s+pay|collections?|unsettled|"
    r"(?:have|has)\s+not\s+(?:received|recorded)|not\s+recorded\s+a\s+payment|"
    r"despite\s+(?:our\s+|previous\s+|several\s+|multiple\s+)*reminders?|service\s+(?:restriction|interruption|suspension)s?|"
    r"settle\s+the\s+balance|unpaid\s+balance|"
    r"(?:after|past)\s+(?:its|the|their)\s+due\s+date|days?\s+(?:late|overdue|past)|still\s+(?:outstanding|unpaid)|"
    r"remains?\s+(?:unpaid|outstanding)|is\s+now\s+(?:late|due))\b", re.I)
# Weaker: true of a perfectly ordinary open balance, so on its own it is not "overdue".
_CUE_OVERDUE_WEAK = re.compile(r"\b(?:unpaid|outstanding|was\s+due|were\s+due|not\s+(?:been\s+)?(?:received|paid))\b", re.I)
_CUE_ACTION = re.compile(
    r"\b(?:pay(?:ment)?\s+(?:now|immediately|today)|make\s+(?:a\s+)?payment|payment\s+is\s+(?:required|needed|requested)|"
    r"as\s+soon\s+as\s+possible|immediately|avoid\s+(?:a\s+)?(?:late|penalt|suspension|disconnection|interruption|service|collections?)\w*|"
    r"to\s+prevent\s+\w+|update\s+your\s+(?:card|payment|billing)|select\s+another\s+payment|settle)\b", re.I)
_CUE_FAILED = re.compile(
    r"\b(?:declined|(?:payment|charge|debit|transaction)\s+(?:has\s+|was\s+|were\s+)?(?:failed|unsuccessful|rejected|returned)|"
    r"unable\s+to\s+(?:process|charge|collect|complete)|could\s+not\s+(?:be\s+)?(?:process|charge|complete|collect)ed?|"
    r"(?:did\s+not|didn.t|has\s+not|hasn.t)\s+go\s+through|returned\s+unpaid|(?:was|were)\s+not\s+(?:successful|processed)|"
    r"(?:could|can|did|does|do|was|were|is|are)\s*(?:not|n.t)\s+(?:be\s+)?(?:collect|process|charg|complet|authori[sz]|succe)\w*|"
    r"unsuccessful|insufficient\s+funds|failure|failed)\b", re.I)
_CUE_TODAY = re.compile(
    r"\b(?:due\s+today|today\s+is\s+the|falls?\s+due\s+today|(?:by|before)\s+(?:the\s+)?end\s+of\s+(?:the\s+)?(?:day|today)|"
    r"by\s+(?:today|tonight|midnight)|due\s+by\s+today|today\b.*\b(?:due|deadline|last\s+day)|"
    r"(?:due|deadline|last\s+day)\b.*\btoday|tonight|eod)\b", re.I)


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


def has_money(text: str) -> bool:
    return bool(_MONEY.search(text or ""))


def has_obligation_word(text: str) -> bool:
    return bool(_OBLIGATION.search(text or ""))


def has_overdue_cue(text: str) -> bool:
    return bool(_CUE_OVERDUE_STRONG.search(text or "") or _CUE_OVERDUE_WEAK.search(text or ""))


def has_strong_overdue_cue(text: str) -> bool:
    return bool(_CUE_OVERDUE_STRONG.search(text or ""))


def has_action_cue(text: str) -> bool:
    """The email asks for something now or names a consequence: what separates a payment
    chased from a balance merely shown."""
    return bool(_CUE_ACTION.search(text or ""))


def has_failed_cue(text: str) -> bool:
    return bool(_CUE_FAILED.search(text or ""))


def has_today_cue(text: str) -> bool:
    return bool(_CUE_TODAY.search(text or ""))


def has_event_cue(text: str) -> bool:
    """Overdue, failed-payment or due-today wording: needs no calendar date."""
    return has_overdue_cue(text) or has_failed_cue(text) or has_today_cue(text)


_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_WEEKDAY_RE = re.compile(
    r"\b(mon(?:day)?|tue(?:s|sday)?|wed(?:nesday)?|thu(?:r|rs|rsday)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)\b", re.I)


def ambiguous_readings(text: str, reference: date) -> Set[date]:
    """Both calendar readings of every day/month-ambiguous numeric date in `text`
    (03/07/2026 -> March 7 and July 3). Empty when none is ambiguous."""
    readings: Set[date] = set()
    for match in _NUMERIC.finditer(text or ""):
        a, b, year = int(match["a"]), int(match["b"]), _year(match["year"])
        if a <= 12 and b <= 12 and a != b:
            for month, day in ((a, b), (b, a)):
                candidate = _make(year, month, day) if year else _infer_year(month, day, reference)
                if candidate is not None:
                    readings.add(candidate)
    return readings


def weekday_in(text: str) -> Optional[int]:
    """The weekday (Mon=0) the text names, or None."""
    match = _WEEKDAY_RE.search(text or "")
    if not match:
        return None
    prefix = match.group(1).lower()[:3]
    for index, name in enumerate(_WEEKDAYS):
        if name.startswith(prefix):
            return index
    return None


def reads_as_obligation(text: str) -> bool:
    return has_deadline_cue(text) or has_money(text) or has_obligation_word(text)


def resolves_ambiguity(
    evidence: str, content: str, due: date, reference: date, horizon_days: int = 120,
) -> "Optional[tuple]":
    """How an ambiguous numeric date in `evidence` ("03/11/2026": March 11 or November 3) relates
    to `due`. None = `due` is not one of its readings (or it is not an obligation sentence).
      ("pinned", None)   exactly one reading fits: the weekday written beside it, the same day written
                         plainly elsewhere in the email, or only one reading being an upcoming date
      ("choose", other)  both readings are upcoming and nothing separates them: the user is asked
                         which one. `other` is the reading that is not `due`."""
    readings = ambiguous_readings(evidence, reference)
    if due not in readings or not reads_as_obligation(evidence):
        return None
    weekday = weekday_in(evidence)
    if weekday is not None:
        fits = due.weekday() == weekday and all(other.weekday() != weekday for other in readings if other != due)
        return ("pinned", None) if fits else None
    if due in find_dates(content, reference).dates:
        return ("pinned", None)
    plausible = {r for r in readings if reference - timedelta(days=1) <= r <= reference + timedelta(days=horizon_days)}
    if plausible == {due}:
        return ("pinned", None)
    if due in plausible and len(plausible) == 2:
        return ("choose", next(r for r in plausible if r != due))
    return None


def numeric_date_text(evidence: str) -> Optional[str]:
    """The ambiguous numeric date as written ("03/11/2026"), for telling the user what was assumed."""
    match = _NUMERIC.search(evidence or "")
    return match.group(0) if match else None


def quote_supports(evidence: str, due: date, reference: date) -> bool:
    """True when `evidence` reads as a deadline statement and, deterministically,
    contains `due`. False when the only match would be an ambiguous
    numeric date."""
    if not (has_deadline_cue(evidence) or has_money(evidence) or has_obligation_word(evidence)):
        return False
    found = find_dates(evidence, reference)
    return due in found.dates
