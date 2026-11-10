"""Days named relative to the email ("next week monday", "by Friday", "tomorrow"), and the
"everyone" allowlist."""
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from wi_common.config import FeatureFlags
from wi_nudges.config import NudgesConfig
from wi_nudges.deadlines import dates, detect

from .deadline_helpers import FakeLlm, add_email, email_text, only_row
from .helpers import NOW
from .test_deadlines_intake import deadlines_on, run, setup  # noqa: F401  (fixture re-export)

pytestmark = pytest.mark.asyncio
CFG = NudgesConfig()
THU = date(2026, 10, 29)            # a Thursday
GOURAV = "your electricity bill of 1800 is pending and due date is next week monday."


def named(text, reference=THU):
    return sorted(dates.relative_dates(text, reference))


# ---------------- the parser ----------------

@pytest.mark.parametrize("text,expected", [
    ("due date is next week monday", [date(2026, 11, 2)]),
    ("due next monday", [date(2026, 11, 2)]),
    ("due monday next week", [date(2026, 11, 2)]),
    ("pay by next friday", [date(2026, 11, 6)]),            # the Friday of NEXT week, not tomorrow
    ("pay by friday", [date(2026, 10, 30)]),
    ("due this friday", [date(2026, 10, 30)]),
    ("due on Thursday", [date(2026, 10, 29)]),               # today counts
    ("must be paid before monday", [date(2026, 11, 2)]),
    ("due tomorrow", [date(2026, 10, 30)]),
    ("due the day after tomorrow", [date(2026, 10, 31)]),
    ("Due Friday, November 14, 2026", []),                   # a weekday beside a real date is that date's decoration
    ("due Fri 12/11/2026", []),
    ("see you monday", []),                                  # no preposition: not a deadline phrase
    ("pay in 5 days", [date(2026, 11, 3)]),
    ("pay within 2 weeks", [date(2026, 11, 12)]),
    ("pay in a week", [date(2026, 11, 5)]),
    ("pay in three days", [date(2026, 11, 1)]),
    ("pay in 3 business days", [date(2026, 11, 3)]),         # Thu + 3 working days = Tuesday
    ("5 days from now", [date(2026, 11, 3)]),
    ("pay next week", [date(2026, 11, 2)]),                  # vague: its earliest day, the Monday
    ("due by the end of the month", [date(2026, 10, 31)]),
    ("due month-end", [date(2026, 10, 31)]),
    ("due by end of next month", [date(2026, 11, 30)]),
    ("due next month", [date(2026, 11, 1)]),
    ("due by the end of the week", [date(2026, 10, 30)]),    # this Friday
    ("due this week", [date(2026, 10, 30)]),
    ("pay in 100 days", []),                                  # absurd counts are not read
    ("this month's bill", []),                               # "mon" inside a word is not a weekday
    ("the end of the month party", [date(2026, 10, 31)]),     # read here; the prefilter and the model decide if it matters
])
def test_named_days(text, expected):
    assert named(text) == expected


@pytest.mark.parametrize("reference,expected", [
    (date(2026, 11, 8), date(2026, 11, 9)),      # a Sunday: the next Monday-to-Sunday week starts tomorrow
    (date(2026, 11, 9), date(2026, 11, 16)),     # a Monday: next week's Monday is a week away
    (date(2026, 11, 13), date(2026, 11, 16)),
])
def test_next_week_monday_counts_monday_to_sunday_weeks(reference, expected):
    assert named("due date is next week monday", reference) == [expected]


@pytest.mark.parametrize("text,phrase", [
    ("pay next week", "next week"), ("due by the end of the month", "end of the month"), ("due next month", "next month"),
    ("due by the end of the week", "end of the week"), ("due this week", "this week"),
    ("pay in 5 days", None), ("due next monday", None), ("due tomorrow", None),
])
def test_only_vague_periods_are_marked_as_assumed(text, phrase):
    assert dates.assumed_phrase(text, THU) == phrase


def test_a_vague_period_resolves_to_its_earliest_sensible_day():
    # Sat/Sun: this week's Friday has passed, so "end of the week" is today rather than a past date
    assert named("due by the end of the week", date(2026, 10, 31)) == [date(2026, 10, 31)]
    # the last day of the month is today, and a leap February ends on the 29th
    assert named("due by the end of the month", date(2026, 10, 31)) == [date(2026, 10, 31)]
    assert named("due by the end of the month", date(2028, 2, 3)) == [date(2028, 2, 29)]
    assert named("due next month", date(2026, 12, 15)) == [date(2027, 1, 1)]
    assert named("due by end of next month", date(2026, 12, 15)) == [date(2027, 1, 31)]


# ---------------- the prefilter ----------------

def mail(body, subject="Electricity bill"):
    return email_text(subject=subject, body=body)


def test_the_electricity_bill_email_reaches_the_model():
    assert detect.looks_like_deadline(mail(GOURAV), THU)


@pytest.mark.parametrize("body", [
    "Lunch tomorrow? Pay you back later.",
    "See you next monday at the cafe.",
    "Team standup is moved to friday.",
    "Happy to chat tomorrow about the weekend.",
    "Your order ships in 3 days.",
    "Let's catch up next week sometime.",
    "We will see you next month at the conference.",
])
def test_ordinary_mail_with_a_weekday_still_stops_at_the_prefilter(body):
    assert not detect.looks_like_deadline(mail(body, subject="Hello"), THU)


@pytest.mark.parametrize("body", [
    "Your rent of $900 is due by friday.",
    "Please pay by next monday.",
    "The invoice is due tomorrow.",
    "Please send $50 within 5 days.",
    "Your bill must be paid by the end of the month.",
    "The fee is due next week.",
    "Rent of $900 is due next month.",
])
def test_a_deadline_word_or_money_next_to_a_named_day_gets_through(body):
    assert detect.looks_like_deadline(mail(body, subject="Hello"), THU)


# ---------------- validation ----------------

def answer(**over):
    deadline = {"event": "upcoming", "kind": "payment", "amount": "1800", "account_ref": None, "due_date": None,
                "evidence": GOURAV.rstrip("."), "confidence": "high", "already_handled": False}
    deadline.update(over)
    return detect.parse_answer(json.dumps({"deadline": deadline}))


MON = datetime(2026, 11, 9, 17, 15, tzinfo=timezone.utc)        # Monday Nov 9, 12:15 PM Eastern


def test_the_code_resolves_the_named_day_whatever_the_model_computed():
    for model_date in (None, "2026-11-09", "2026-11-16", "2026-12-01"):
        result = detect.validate(answer(due_date=model_date), mail(GOURAV), MON, CFG, "America/New_York")
        assert (result.event, result.due_date, result.amount) == ("upcoming", date(2026, 11, 16), "1800"), model_date


def test_a_named_day_that_is_today_becomes_due_today():
    sentence = "your payment of 90 is due by monday"
    result = detect.validate(answer(evidence=sentence, amount="90"), mail(sentence + "."), MON, CFG, "America/New_York")
    assert (result.event, result.kind, result.due_date) == ("due_today", "today", date(2026, 11, 9))


def test_an_explicit_calendar_date_is_still_the_models_to_report():
    sentence = "Your payment of $84.20 is due by November 14, 2026"
    result = detect.validate(answer(evidence=sentence, amount="$84.20", due_date="2026-11-14"), mail(sentence + "."), MON, CFG, "America/New_York")
    assert result.due_date == date(2026, 11, 14)


def test_the_prompt_tells_the_model_named_days_and_periods_count():
    assert "next week monday" in detect._SYSTEM and "end of the month" in detect._SYSTEM


def test_a_vague_period_is_resolved_by_code_and_the_question_says_what_was_assumed():
    sentence = "your gas bill of 90 is due next week"
    result = detect.validate(answer(evidence=sentence, amount="90", due_date="2026-11-20"), mail(sentence + "."), MON, CFG, "America/New_York")
    assert (result.due_date, result.date_assumption) == (date(2026, 11, 16), "~next week")      # the Monday, never later
    from wi_nudges.deadlines import texts
    from wi_nudges.deadlines.plan import plan_for
    plan = plan_for("payment", result.due_date, MON, "America/New_York", CFG)
    question = texts.question("payment", result.due_date, plan, None, result.date_assumption)
    assert "The email says \u201cnext week\u201d, so I used Monday, November 16." in question


def test_an_exact_period_needs_no_note():
    sentence = "your gas bill of 90 is due in 5 days"
    result = detect.validate(answer(evidence=sentence, amount="90", due_date=None), mail(sentence + "."), MON, CFG, "America/New_York")
    assert (result.due_date, result.date_assumption) == (date(2026, 11, 14), None)


# ---------------- through intake ----------------

async def test_the_electricity_bill_email_becomes_a_suggestion_with_a_day_before_reminder(db, make_user, deadlines_on):
    user_id, _ = await setup(db, make_user, deadlines_on)
    event = await add_email(db, user_id, content=mail(GOURAV))                  # arrives Thu Oct 29, 1 PM Pacific
    llm = FakeLlm(default=json.dumps({"deadline": {
        "event": "upcoming", "kind": "payment", "amount": "1800", "account_ref": None, "due_date": "2026-11-02",
        "evidence": GOURAV.rstrip("."), "confidence": "high", "already_handled": False}}))
    assert await run(event, llm) == "stored"
    row = await only_row(db, user_id)
    assert (row.kind, row.due_date, row.amount_norm) == ("payment", date(2026, 11, 2), "1800.00")
    assert row.remind_at == datetime(2026, 11, 1, 17, 0, tzinfo=timezone.utc)   # 9:00 AM Pacific (PST) the day before


# ---------------- everyone ----------------

def flags(allowlist):
    return FeatureFlags(nudges_plumbing_enabled=True, nudges_enabled=True, nudges_deadlines_enabled=True,
                        nudges_commitments_enabled=True, nudges_allowlist=allowlist)


@pytest.mark.parametrize("allowlist,phone,expected", [
    ("", "+16509067224", False),                       # empty still means nobody
    ("+16509067224", "+16509067224", True),
    ("+16509067224", "+918307952536", False),
    ("*", "+918307952536", True),                      # the explicit wildcard means everyone
    ("*", "+16509067224", True),
    ("+16509067224, *", "+918307952536", True),
    ("*", "", False),                                  # ... who has a phone number
    ("*", None, False),
])
def test_the_allowlist_wildcard(allowlist, phone, expected):
    f = flags(allowlist)
    assert f.nudges_enabled_for(phone) is expected
    assert f.nudges_deadlines_enabled_for(phone) is expected
    assert f.nudges_commitments_enabled_for(phone) is expected


async def test_a_vague_deadline_is_asked_with_the_assumption_stated(db, make_user, deadlines_on):
    from wi_nudges.deadlines import sender as dl

    from .conftest import FakeSender
    user_id, _ = await setup(db, make_user, deadlines_on)
    sentence = "your gas bill of 90 is due next week"
    event = await add_email(db, user_id, content=mail(sentence + "."))
    llm = FakeLlm(default=json.dumps({"deadline": {
        "event": "upcoming", "kind": "payment", "amount": "90", "account_ref": None, "due_date": "2026-11-06",
        "evidence": sentence, "confidence": "high", "already_handled": False}}))
    assert await run(event, llm) == "stored"
    row = await only_row(db, user_id)
    assert (row.due_date, row.date_assumption) == (date(2026, 11, 2), "~next week")
