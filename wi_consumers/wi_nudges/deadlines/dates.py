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
    dates: set[date] = field(default_factory=set)
    ambiguous: bool = False


def _make(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _infer_year(month: int, day: int, reference: date) -> date | None:
    """The year-less date's next occurrence on or after a week before the
    email's own date (a bill written "due Nov 14" in a November email)."""
    floor = reference - timedelta(days=7)
    for year in (reference.year, reference.year + 1):
        candidate = _make(year, month, day)
        if candidate is not None and candidate >= floor:
            return candidate
    return None


def _year(raw: str | None) -> int | None:
    if raw is None:
        return None
    value = int(raw)
    return 2000 + value if value < 100 else value


# ---- dates named relative to the email: "next week monday", "by Friday", "tomorrow" ----------
# Only a day that is NAMED counts ("in 5 days", "next week", "end of the month" name no day and are
# not read). Resolved by code from the email's own date, so the model's arithmetic is never trusted.
_WEEKDAY_NUM = {"monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1, "wednesday": 2, "wed": 2,
                "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "friday": 4, "fri": 4,
                "saturday": 5, "sat": 5, "sunday": 6, "sun": 6}
_WD = r"(?P<wd>monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tues?|wed|thu(?:rs?)?|fri|sat|sun)"
_REL_WEEKDAY = re.compile(
    rf"\b(?:(?P<next>next)\s+(?:week\s+(?:on\s+)?)?|(?P<this>this|coming|upcoming)\s+|(?P<prep>by|on|before|until|till|due|for)\s+(?:the\s+)?){_WD}\b"
    rf"|\b{_WD.replace('wd', 'wd2')}\s+next\s+week\b", re.I)
_REL_DAY = re.compile(r"\b(?P<after>day\s+after\s+tomorrow)\b|\b(?P<tomorrow>tomorrow|tmrw)\b", re.I)
# A weekday written beside a real date ("Friday, November 14") is just decoration for that date.
_BESIDE_DATE = re.compile(r"^[,.\s]*(?:\d|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b)", re.I)


def _next_iso_week(reference: date, weekday: int) -> date:
    monday_next = reference - timedelta(days=reference.weekday()) + timedelta(days=7)
    return monday_next + timedelta(days=weekday)


_NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                 "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fourteen": 14, "fifteen": 15,
                 "twenty": 20, "thirty": 30}
_IN_N = re.compile(
    r"\b(?:in|within)\s+(?P<n>\d{1,3}|a|an|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fourteen|fifteen|twenty|thirty)"
    r"\s+(?P<unit>business\s+days?|working\s+days?|days?|weeks?)\b"
    r"|\b(?P<n2>\d{1,3})\s+(?P<unit2>days?|weeks?)\s+from\s+(?:now|today)\b", re.I)
_NEXT_WEEK = re.compile(r"\bnext\s+week\b", re.I)
_THIS_WEEK = re.compile(r"\bend\s+of\s+(?:this\s+|the\s+)?week\b|\bby\s+(?:the\s+)?end\s+of\s+the\s+week\b|\beow\b|\b(?:by|due|before|within)\s+this\s+week\b", re.I)
_END_NEXT_MONTH = re.compile(r"\bend\s+of\s+next\s+month\b", re.I)
_END_MONTH = re.compile(r"\bend\s+of\s+(?:this\s+|the\s+)?month\b|\bmonth[-\s]?end\b|\beom\b|\b(?:by|due|before|within)\s+this\s+month\b", re.I)
_NEXT_MONTH = re.compile(r"(?<!end of )\bnext\s+month\b", re.I)


def _add_business_days(start: date, days: int) -> date:
    day = start
    while days > 0:
        day += timedelta(days=1)
        if day.weekday() < 5:
            days -= 1
    return day


def _month_end(day: date) -> date:
    first_next = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
    return first_next - timedelta(days=1)


_Match = tuple[int, int, date, str | None]


def _weekday_matches(text: str, reference: date) -> list[_Match]:
    """"next monday" / "monday next week" / "this friday" / "by friday"."""
    found: list[_Match] = []
    for match in _REL_WEEKDAY.finditer(text):
        name = (match.group("wd") or match.group("wd2") or "").lower()
        weekday = _WEEKDAY_NUM.get(name)
        if weekday is None or _BESIDE_DATE.match(text[match.end():match.end() + 14]):
            continue
        if match.group("wd2") or match.group("next"):
            day = _next_iso_week(reference, weekday)
        else:
            day = reference + timedelta(days=(weekday - reference.weekday()) % 7)
        found.append((match.start(), match.end(), day, None))
    return found


def _in_n_matches(text: str, reference: date) -> list[_Match]:
    """"in 5 days" / "within 2 weeks" / "3 business days from now"."""
    found: list[_Match] = []
    for match in _IN_N.finditer(text):
        raw = match.group("n") or match.group("n2")
        count = int(raw) if raw.isdigit() else _NUMBER_WORDS.get(raw.lower())
        unit = (match.group("unit") or match.group("unit2")).lower()
        if not count or count > 90:
            continue
        if unit.startswith(("business", "working")):
            day = _add_business_days(reference, count)
        else:
            day = reference + timedelta(days=count * (7 if unit.startswith("week") else 1))
        found.append((match.start(), match.end(), day, None))
    return found


def _add_assumed(found: list[_Match], text: str, reference: date) -> None:
    """Vague periods, each read as its earliest sensible day, where no exact phrase already sits."""
    def taken(a: int, b: int) -> bool:
        return any(not (b <= x or a >= y) for x, y, _d, _s in found)

    friday = reference - timedelta(days=reference.weekday()) + timedelta(days=4)
    for pattern, day in (
        (_END_NEXT_MONTH, _month_end(_month_end(reference) + timedelta(days=1))),
        (_END_MONTH, _month_end(reference)),
        (_NEXT_MONTH, _month_end(reference) + timedelta(days=1)),
        (_NEXT_WEEK, _next_iso_week(reference, 0)),
        (_THIS_WEEK, max(friday, reference)),
    ):
        for match in pattern.finditer(text):
            if not taken(match.start(), match.end()):
                phrase = " ".join(match.group(0).split()).lower()
                found.append((match.start(), match.end(), day, re.sub(r"^(?:(?:by|due|before|within)\s+)?(?:the\s+)?", "", phrase)))


def relative_matches(text: str, reference: date) -> list[_Match]:
    """[(start, end, date, assumed)] for every day or period named relative to `reference` (the email's own
    date). `assumed` is None when the phrase pins a day exactly, else the phrase the date was ASSUMED from.

    Exact:   "next week monday" / "next monday" / "monday next week" = that weekday of the NEXT Monday-to-Sunday
             week; "this friday" / "by friday" / "on friday" / "due friday" = the next such day, today included;
             "tomorrow"; "the day after tomorrow"; "in 5 days" / "within 2 weeks" / "3 days from now"
             (business days skip weekends).
    Assumed: a vague period resolves to its EARLIEST sensible day, so a reminder is never late:
             "next week" = its Monday; "this week" / "end of the week" = this Friday (today if that has passed);
             "end of the month" / "this month" = the last day of the month; "next month" = its 1st;
             "end of next month" = its last day."""
    text = text or ""
    found = _weekday_matches(text, reference)
    for match in _REL_DAY.finditer(text):
        found.append((match.start(), match.end(), reference + timedelta(days=2 if match.group("after") else 1), None))
    found.extend(_in_n_matches(text, reference))
    _add_assumed(found, text, reference)
    return sorted(found)


def assumed_phrase(text: str, reference: date) -> str | None:
    """The vague phrase ("next week") when the ONLY day `text` names is one assumed from it; else None."""
    matches = relative_matches(text, reference)
    return matches[0][3] if len(matches) == 1 else None


def relative_dates(text: str, reference: date) -> set[date]:
    return {m[2] for m in relative_matches(text, reference)}


def _add_date(found: Found, reference: date, year: int | None, month: int, day: int) -> None:
    candidate = _make(year, month, day) if year else _infer_year(month, day, reference)
    if candidate is not None:
        found.dates.add(candidate)


def _add_numeric(found: Found, text: str, reference: date) -> None:
    """"12/03" style dates: kept only when just one reading is possible."""
    for match in _NUMERIC.finditer(text):
        a, b, year = int(match["a"]), int(match["b"]), _year(match["year"])
        if a > 12 and b <= 12:            # day/month: only one reading is possible
            _add_date(found, reference, year, b, a)
        elif (b > 12 and a <= 12) or (a == b and a <= 12):          # month/day, or the same either way
            _add_date(found, reference, year, a, b)
        elif a <= 12 and b <= 12:         # 03/04: March 4th or April 3rd - never guessed
            found.ambiguous = True


def find_dates(text: str, reference: date, relative: bool = False) -> Found:
    """Every date written in `text`. `reference` (the email's own date) fills in a missing year
    and, with `relative=True`, anchors days named relative to it ("next week monday")."""
    found = Found()
    if relative:
        found.dates |= relative_dates(text, reference)
    text = text or ""

    for match in _ISO.finditer(text):
        _add_date(found, reference, int(match["year"]), int(match["month"]), int(match["day"]))
    for pattern in (_MONTH_DAY, _DAY_MONTH):
        for match in pattern.finditer(text):
            month = _MONTHS.get(match["mon"].lower())
            if month is not None:
                _add_date(found, reference, _year(match["year"]), month, int(match["day"]))
    _add_numeric(found, text, reference)
    return found


def date_spans(text: str, reference: date | None = None) -> list[tuple[int, int]]:
    """(start, end) of every date-looking stretch of `text`, in order -
    used to pick the parts of a long email worth showing the model."""
    spans: list[tuple[int, int]] = []
    for pattern in (_MONTH_DAY, _DAY_MONTH):
        for match in pattern.finditer(text or ""):
            if match["mon"].lower() in _MONTHS:
                spans.append(match.span())
    for pattern in (_ISO, _NUMERIC):
        spans.extend(match.span() for match in pattern.finditer(text or ""))
    if reference is not None:
        spans.extend((m[0], m[1]) for m in relative_matches(text, reference))
    return sorted(spans)


def cue_positions(text: str) -> list[int]:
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


def ambiguous_readings(text: str, reference: date) -> set[date]:
    """Both calendar readings of every day/month-ambiguous numeric date in `text`
    (03/07/2026 -> March 7 and July 3). Empty when none is ambiguous."""
    readings: set[date] = set()
    for match in _NUMERIC.finditer(text or ""):
        a, b, year = int(match["a"]), int(match["b"]), _year(match["year"])
        if a <= 12 and b <= 12 and a != b:
            for month, day in ((a, b), (b, a)):
                candidate = _make(year, month, day) if year else _infer_year(month, day, reference)
                if candidate is not None:
                    readings.add(candidate)
    return readings


def weekday_in(text: str) -> int | None:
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


# ---- which way round does this email write numeric dates? -----------------------
# The convention follows whoever WROTE the email, not whoever reads it: an Indian user's US vendor
# writes month/day. So the sender's own signals come first, the reader's location second, and the
# reader's location alone is never enough.
_DMY_TLDS = frozenset(
    "in uk au nz de fr es it nl be ie za br ar eu ch at se no dk fi pl pt sg my id ae sa pk bd lk".split())
_MDY_TLDS = frozenset({"us"})
_DMY_SYMBOLS = re.compile(r"[₹£€]|\b(?:rs|inr|gbp|eur|aud|chf|nzd)\b|\bA\$|\bNZ\$", re.I)
_DOLLAR = re.compile(r"(?<![A-Za-z])\$|\b(?:usd|cad)\b|\bUS\$|\bCA\$|\bC\$", re.I)
_US_ZONES = frozenset(
    "New_York Chicago Denver Los_Angeles Phoenix Anchorage Detroit Boise Indiana Kentucky North_Dakota Honolulu Juneau Adak".split())
_DMY_PHONE = tuple(sorted((
    "91", "44", "61", "64", "27", "33", "34", "39", "49", "31", "32", "41", "43", "46", "47", "45", "358", "48", "351",
    "353", "55", "54", "57", "56", "51", "65", "60", "62", "66", "84", "971", "966", "92", "880", "94", "977"), key=len, reverse=True))
# A zone the user chose themselves (users.timezone_source); one guessed from
# their Calendar or phone does not count as confirmed.
CONFIRMED_ZONE_SOURCES = ("user",)


def sender_convention(sender_header: str, text: str) -> str | None:
    """"dmy" | "mdy" | None from the sender's domain and the currency the email uses. Signals that
    disagree, or a bare "$" (US, Canada and Australia all use it), give None."""
    from email.utils import parseaddr
    address = parseaddr(sender_header or "")[1].lower()
    tld = address.rsplit(".", 1)[1] if "@" in address and "." in address.rsplit("@", 1)[1] else ""
    votes = set()
    if tld in _DMY_TLDS:
        votes.add("dmy")
    elif tld in _MDY_TLDS:
        votes.add("mdy")
    symbols = bool(_DMY_SYMBOLS.search(text or ""))
    if symbols and not _DOLLAR.search(text or ""):
        votes.add("dmy")
    elif symbols:
        votes.add("mixed")                      # both kinds of currency: no information
    return votes.pop() if len(votes) == 1 and "mixed" not in votes else None


def user_convention(tz_name: str | None, tz_source: str | None, phone: str | None) -> str | None:
    """"dmy" | "mdy" | None from where the user is. A time zone only counts when the user confirmed it
    (a zone guessed from their Calendar does not); the phone's country code always counts. Where the
    two disagree, or the place writes both ways (Canada), None."""
    votes = []
    if tz_name and tz_source in CONFIRMED_ZONE_SOURCES:
        area, _, city = tz_name.partition("/")
        if area == "America" and city.split("/")[0] in _US_ZONES:
            votes.append("mdy")
        elif area in ("Europe", "Asia", "Africa", "Australia") or tz_name in ("Pacific/Auckland", "America/Sao_Paulo", "America/Argentina/Buenos_Aires",
                                                                             "America/Bogota", "America/Lima", "America/Santiago"):
            votes.append("dmy")
    digits = "".join(c for c in (phone or "") if c.isdigit())
    if digits.startswith("1") and len(digits) == 11:
        votes.append("mdy")
    else:
        for code in _DMY_PHONE:
            if digits.startswith(code):
                votes.append("dmy")
                break
    return votes[0] if votes and len(set(votes)) == 1 else None


def pick_convention(sender: str | None, user: str | None) -> str | None:
    """The sender's convention when the reader's does not contradict it. When the sender gives no
    signal (a person writing from gmail.com with "$"), where the reader lives decides. When the two
    contradict (an Indian vendor writing to a US reader), None: the user is asked."""
    if sender:
        return sender if user in (None, sender) else None
    return user


def _token_reading(evidence: str, convention: str, reference: date) -> date | None:
    match = _NUMERIC.search(evidence or "")
    if not match:
        return None
    a, b, year = int(match["a"]), int(match["b"]), _year(match["year"])
    month, day = (b, a) if convention == "dmy" else (a, b)
    return _make(year, month, day) if year else _infer_year(month, day, reference)


@dataclass(frozen=True)
class NumericReading:
    """How to read a numeric date: against which day ("today" for the email),
    how far ahead a reading may fall, and the date convention ("dmy"/"mdy") if known."""
    reference: date
    horizon_days: int = 120
    convention: str | None = None


def resolves_ambiguity(evidence: str, content: str, due: date, how_to_read: NumericReading) -> tuple[str, date, date | None] | None:
    """How an ambiguous numeric date in `evidence` ("03/11/2026": March 11 or November 3) is settled.
    None when `due` is not one of its readings (or it is not an obligation sentence). Otherwise
    (how, date, alternative):
      ("pinned", d, None)   exactly one reading fits: the weekday written beside it, the same day written
                            plainly elsewhere in the email, or only one reading being an upcoming date
      ("locale", d, None)   both readings are upcoming; the sender's convention (corroborated by the reader's
                            place when known) picks one. The question says how the date was written.
      ("choose", d1, d2)    both upcoming and nothing separates them: the user is asked which (d1 < d2)
    The model's own pick (`due`) only has to be one of the readings; it never decides between them."""
    reference, horizon_days, convention = how_to_read.reference, how_to_read.horizon_days, how_to_read.convention
    readings = ambiguous_readings(evidence, reference)
    if due not in readings or not reads_as_obligation(evidence):
        return None
    weekday = weekday_in(evidence)
    if weekday is not None:
        fits = [r for r in readings if r.weekday() == weekday]
        return ("pinned", fits[0], None) if len(fits) == 1 else None
    plain = sorted(readings & find_dates(content, reference).dates)
    if len(plain) == 1:
        return ("pinned", plain[0], None)
    plausible = sorted(r for r in readings if reference - timedelta(days=1) <= r <= reference + timedelta(days=horizon_days))
    if len(plausible) == 1:
        return ("pinned", plausible[0], None)
    if len(plausible) == 2:
        chosen = _token_reading(evidence, convention, reference) if convention else None
        if chosen is not None and chosen in plausible:
            return ("locale", chosen, None)
        return ("choose", plausible[0], plausible[1])
    return None


def numeric_date_text(evidence: str) -> str | None:
    """The ambiguous numeric date as written ("03/11/2026"), for telling the user what was assumed."""
    match = _NUMERIC.search(evidence or "")
    return match.group(0) if match else None


def quote_supports(evidence: str, due: date, reference: date) -> bool:
    """True when `evidence` reads as a deadline statement and, deterministically,
    contains `due`. False when the only match would be an ambiguous
    numeric date."""
    if not (has_deadline_cue(evidence) or has_money(evidence) or has_obligation_word(evidence)):
        return False
    found = find_dates(evidence, reference, relative=True)
    return due in found.dates
