"""Pins every word and boundary in time_rules.py that mutation testing
(mutmut) showed the existing tests let change unnoticed: each weekday,
month and time-zone alias, each recurrence / duration phrase, and the
off-by-one edges (13pm, 12/31, midnight, "this weekend" on a Sunday, the
29th after the 29th has passed). Same fixed "now" as test_time_rules.py:
Thursday 2026-10-29 3:00 PM Pacific."""
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from wi_nudges import time_rules
from wi_nudges.time_rules import find_timezone_hint, friendly_tz, parse_timezone_answer, resolve, strip_timezone_hint

TZ = "America/Los_Angeles"
NOW = datetime(2026, 10, 29, 15, 0, tzinfo=ZoneInfo(TZ)).astimezone(UTC)


def at(text, now=NOW):
    return resolve(text, now, TZ)


def local_now(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=ZoneInfo(TZ)).astimezone(UTC)


# --- every alias ------------------------------------------------------------------------

@pytest.mark.parametrize(("alias", "weekday"), sorted(time_rules._WEEKDAYS.items()))
def test_every_weekday_alias(alias, weekday):
    one_off = at(f"{alias} at 10am")
    assert one_off.needs is None and one_off.due_local.weekday() == weekday
    weekly = at(f"every {alias} at 10am")
    assert weekly.recurrence["byday"] == [weekday]


@pytest.mark.parametrize(("alias", "month"), sorted(time_rules._MONTHS.items()))
def test_every_month_alias(alias, month):
    r = at(f"{alias} 15 at 10am")
    assert r.needs is None and (r.due_local.month, r.due_local.day) == (month, 15)
    assert at(f"15 {alias} at 10am").due_local.month == month


@pytest.mark.parametrize(("name", "zone"), sorted({**time_rules._TZ_NAMES, **time_rules._TZ_SHORT}.items()))
def test_every_time_zone_answer(name, zone):
    assert parse_timezone_answer(name) == zone
    assert parse_timezone_answer(f"I'm in {name} time") == zone


@pytest.mark.parametrize(("name", "zone"), sorted(time_rules._TZ_NAMES.items()))
def test_every_time_zone_named_inside_a_request(name, zone):
    assert find_timezone_hint(f"call mom at 3pm {name}") == zone
    assert name not in strip_timezone_hint(f"call mom at 3pm in {name} time").lower().split()


@pytest.mark.parametrize(("short", "zone"), sorted(time_rules._TZ_SHORT.items()))
def test_two_letter_zones_only_count_right_after_a_time(short, zone):
    assert find_timezone_hint(f"tomorrow at 3pm {short}") == zone
    assert find_timezone_hint(f"tomorrow at 3 {short}") == zone
    assert find_timezone_hint(f"the {short} meeting") is None
    assert strip_timezone_hint(f"tomorrow at 3pm {short}") == "tomorrow at 3pm"
    assert strip_timezone_hint(f"tomorrow at 3 {short}") == "tomorrow at 3"


def test_literal_zone_names():
    assert parse_timezone_answer("Pacific/Auckland") == "Pacific/Auckland"
    assert parse_timezone_answer("Mars/Olympus") is None
    assert parse_timezone_answer("Japan") is None          # valid IANA alias, but not a "Region/City" answer
    assert parse_timezone_answer("   ") is None
    assert find_timezone_hint("lunch at 1pm Europe/Lisbon") == "Europe/Lisbon"
    assert strip_timezone_hint("lunch at 1pm Europe/Lisbon") == "lunch at 1pm"


def test_friendly_zone_names():
    assert friendly_tz("Asia/Kolkata") == "India"
    assert friendly_tz("America/Argentina/Buenos_Aires") == "Buenos Aires"


# --- recurrence -------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "rule"), [
    ("every weekend at 10am", {"freq": "weekly", "interval": 1, "byday": [5, 6]}),
    ("every weekday at 9am", {"freq": "weekly", "interval": 1, "byday": [0, 1, 2, 3, 4]}),
    ("weekdays at 9am", {"freq": "weekly", "interval": 1, "byday": [0, 1, 2, 3, 4]}),
    ("each friday at 6pm", {"freq": "weekly", "interval": 1, "byday": [4]}),
    ("every other tuesday at 9am", {"freq": "weekly", "interval": 2, "byday": [1]}),
    ("every monday and wednesday at 9am", {"freq": "weekly", "interval": 1, "byday": [0, 2]}),
    ("every 3 days at 9am", {"freq": "daily", "interval": 3}),
    ("every other week at 9am", {"freq": "weekly", "interval": 2, "byday": [3]}),
    ("daily at 8pm", {"freq": "daily", "interval": 1}),
    ("each day at 8pm", {"freq": "daily", "interval": 1}),
    ("weekly at 9am", {"freq": "weekly", "interval": 1, "byday": [3]}),
    ("each week at 9am", {"freq": "weekly", "interval": 1, "byday": [3]}),
    ("each month on the 15th at 9am", {"freq": "monthly", "interval": 1, "month_day": 15}),
    ("every month on the last day at 9am", {"freq": "monthly", "interval": 1, "month_day": "last"}),
    ("every month on the 31st at 9am skip shorter months", {"freq": "monthly", "interval": 1, "month_day": 31, "month_end": "skip"}),
    ("every month on the 30th at 9am use the last day", {"freq": "monthly", "interval": 1, "month_day": 30, "month_end": "last_day"}),
    ("every month starting november 20 at 9am", {"freq": "monthly", "interval": 1, "month_day": 20}),
])
def test_recurrence_phrases(text, rule):
    r = at(text)
    assert r.needs is None, r.question
    assert r.recurrence == rule


def test_a_month_day_past_28_asks_what_to_do_in_short_months():
    r = at("every month on the 31st at 9am")
    assert r.needs == "month_end" and "31th" in r.question


@pytest.mark.parametrize(("text", "interval"), [("every 2 months at 9am", 2), ("monthly at 9am", 1)])
def test_a_monthly_rule_takes_todays_day_of_month(text, interval):
    """Today is the 29th, so this also has to ask about short months."""
    r = at(text)
    assert r.needs == "month_end"
    assert r.recurrence == {"freq": "monthly", "interval": interval, "month_day": 29}
    assert at(text, now=local_now(2026, 11, 3, 12)).recurrence["month_day"] == 3


@pytest.mark.parametrize("text", ["february 30 at 10am", "2/30 at 10am", "30 february at 10am", "2/29/2027 at 10am"])
def test_a_date_that_does_not_exist_is_asked_about_not_moved(text):
    r = at(text)
    assert r.needs == "unparsed" and r.due_local is None and "doesn't exist" in r.question


@pytest.mark.parametrize(("text", "ends_on"), [
    ("every day at 9am for 3 days", date(2026, 11, 1)),
    ("every day at 9am for the next 2 weeks", date(2026, 11, 12)),
    ("every monday at 9am for 2 months", date(2026, 12, 28)),
    ("every day at 9am until november 5", date(2026, 11, 5)),
    ("every day at 9am through 11/3", date(2026, 11, 3)),
])
def test_how_long_a_schedule_runs(text, ends_on):
    assert at(text).ends_on == ends_on


def test_a_schedule_that_already_ended_is_refused():
    assert at("every day at 9am until october 1 2026").needs == "past"


# --- durations ----------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "minutes"), [
    ("in half an hour", 30), ("in a minute", 1), ("in an hour", 60), ("in one hour", 60),
    ("in 2 hrs", 120), ("in 90 mins", 90), ("in 1.5 hours", 90), ("in 10 minutes", 10),
])
def test_short_durations_are_exact(text, minutes):
    r = at(text)
    assert r.due_utc - NOW == timedelta(minutes=minutes) and r.explicit_time is True


@pytest.mark.parametrize(("text", "day"), [("in a day", date(2026, 10, 30)), ("in a week", date(2026, 11, 5)),
                                           ("in 3 days", date(2026, 11, 1)), ("in 2 weeks", date(2026, 11, 12))])
def test_day_scale_durations_land_at_nine_by_default(text, day):
    r = at(text)
    assert r.due_local == datetime.combine(day, datetime.min.time()).replace(hour=9)
    assert "9:00 AM by default" in r.assumptions


# --- clock edges ----------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "hour", "minute"), [
    ("tomorrow at 12:30am", 0, 30), ("tomorrow at 12:30pm", 12, 30), ("tomorrow at 12am", 0, 0),
    ("tomorrow at 12pm", 12, 0), ("tomorrow at 11:59pm", 23, 59), ("tomorrow at 0:15", 0, 15),
    ("tomorrow at noon", 12, 0), ("tomorrow at midday", 12, 0), ("tomorrow at midnight", 0, 0),
    ("tomorrow at 7 a.m.", 7, 0), ("tomorrow at 5 o'clock pm", 17, 0),
])
def test_clock_edges(text, hour, minute):
    r = at(text)
    assert r.needs is None and (r.due_local.hour, r.due_local.minute) == (hour, minute)


@pytest.mark.parametrize("text", ["tomorrow at 13pm", "tomorrow at 13:00 pm", "tomorrow at 0am", "tomorrow at 9:75", "tomorrow at 24:00"])
def test_impossible_times_are_not_guessed(text):
    assert at(text).needs == "unparsed"


@pytest.mark.parametrize(("bare", "hour", "note"), [
    (0, 0, None), (1, 13, "assuming PM"), (6, 18, "assuming PM"), (7, 7, "assuming AM"),
    (11, 11, "assuming AM"), (12, 12, "assuming noon"), (13, 13, None), (23, 23, None),
])
def test_a_bare_hour_is_read_sensibly_and_says_so(bare, hour, note):
    r = at(f"tomorrow at {bare}")
    assert r.due_local.hour == hour
    assert (note in r.assumptions) if note else not any(a.startswith("assuming") for a in r.assumptions)


# --- dates --------------------------------------------------------------------------------

def test_this_weekend_said_on_a_sunday_means_next_saturday():
    sunday_noon = local_now(2026, 11, 1, 12)
    assert at("this weekend at 10am", now=sunday_noon).due_local == datetime(2026, 11, 7, 10)


def test_this_weekend_said_on_a_saturday_morning_is_today():
    saturday = local_now(2026, 10, 31, 8)
    assert at("this weekend at 10am", now=saturday).due_local == datetime(2026, 10, 31, 10)


@pytest.mark.parametrize(("text", "expected"), [
    ("12/31 at 10am", datetime(2026, 12, 31, 10)),
    ("1/5/27 at 10am", datetime(2027, 1, 5, 10)),
    ("1/5/2027 at 10am", datetime(2027, 1, 5, 10)),
    ("10/1 at 10am", datetime(2027, 10, 1, 10)),        # already passed this year
    ("on the 1st of december at 10am", datetime(2026, 12, 1, 10)),
    ("dec. 25 2026 at 10am", datetime(2026, 12, 25, 10)),
])
def test_absolute_dates(text, expected):
    assert at(text).due_local == expected


@pytest.mark.parametrize("text", ["13/1 at 10am", "2/30 at 10am", "february 30 at 10am"])
def test_impossible_dates_are_not_guessed(text):
    assert at(text).needs is not None


def test_the_29th_after_it_has_passed_today_means_next_month():
    assert at("on the 29th at 9am").due_local == datetime(2026, 11, 29, 9)


def test_a_day_of_month_rolls_into_next_year():
    december = local_now(2026, 12, 20, 12)
    assert at("on the 5th at 9am", now=december).due_local == datetime(2027, 1, 5, 9)


def test_a_31st_skips_months_without_one():
    assert at("on the 31st at 9am", now=local_now(2026, 11, 2, 12)).due_local == datetime(2026, 12, 31, 9)


def test_next_week_on_a_weekday():
    assert at("next week on friday at 9am").due_local == datetime(2026, 11, 6, 9)


@pytest.mark.parametrize(("text", "hour"), [("this morning", 9), ("this afternoon", 15), ("tonight", 20)])
def test_parts_of_today(text, hour):
    r = at(text)
    if r.needs is None:
        assert r.due_local.hour == hour
