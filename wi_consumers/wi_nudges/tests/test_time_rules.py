"""time_rules.resolve against a fixed "now": Thursday 2026-10-29 3:00 PM
Pacific (DST ends Sunday 2026-11-01). Each rule is spec v1.2 section 3.5.
"""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from wi_nudges.time_rules import (
    apply_quiet_hours, find_timezone_hint, localize, parse_timezone_answer, resolve, strip_timezone_hint,
)

TZ = "America/Los_Angeles"
NOW = datetime(2026, 10, 29, 15, 0, tzinfo=ZoneInfo(TZ)).astimezone(timezone.utc)


def at(text, now=NOW, tz=TZ):
    return resolve(text, now, tz)


def local(year, month, day, hour=0, minute=0):
    return datetime(year, month, day, hour, minute)


def test_sanity_of_the_fixed_now():
    assert date(2026, 10, 29).weekday() == 3  # Thursday
    assert date(2026, 11, 1).weekday() == 6   # Sunday: DST ends


@pytest.mark.parametrize("text,expected,explicit", [
    ("tomorrow at 3pm", local(2026, 10, 30, 15), True),
    ("tomorrow 3:30 pm", local(2026, 10, 30, 15, 30), True),
    ("tomorrow at 17:45", local(2026, 10, 30, 17, 45), True),
    ("tomorrow at noon", local(2026, 10, 30, 12), True),
    ("day after tomorrow at 8am", local(2026, 10, 31, 8), True),
    ("today at 5pm", local(2026, 10, 29, 17), True),
])
def test_explicit_clock_times(text, expected, explicit):
    r = at(text)
    assert r.needs is None
    assert r.due_local == expected
    assert r.explicit_time is explicit


@pytest.mark.parametrize("text,expected", [
    ("tomorrow", local(2026, 10, 30, 9)),
    ("tomorrow morning", local(2026, 10, 30, 9)),
    ("tomorrow afternoon", local(2026, 10, 30, 15)),
    ("tomorrow evening", local(2026, 10, 30, 18)),
    ("tomorrow night", local(2026, 10, 30, 20)),
    ("tonight", local(2026, 10, 29, 20)),
    ("this evening", local(2026, 10, 29, 18)),
    ("friday afternoon", local(2026, 10, 30, 15)),
    ("next week", local(2026, 11, 2, 9)),
    ("october 31", local(2026, 10, 31, 9)),
])
def test_defaults_for_date_only_and_parts_of_day(text, expected):
    r = at(text)
    assert r.needs is None
    assert r.due_local == expected
    assert r.explicit_time is False


def test_date_only_states_the_default_assumption():
    assert "9:00 AM by default" in at("tomorrow").assumptions


@pytest.mark.parametrize("text,expected", [
    ("at 5pm", local(2026, 10, 29, 17)),         # still ahead today
    ("at 2pm", local(2026, 10, 30, 14)),         # already passed -> tomorrow
    ("at 9am", local(2026, 10, 30, 9)),
])
def test_time_only_picks_the_next_time_it_comes_around(text, expected):
    assert at(text).due_local == expected


@pytest.mark.parametrize("text,expected,note", [
    ("tomorrow at 5", local(2026, 10, 30, 17), "assuming PM"),
    ("tomorrow at 8", local(2026, 10, 30, 8), "assuming AM"),
    ("tomorrow at 12", local(2026, 10, 30, 12), "assuming noon"),
])
def test_bare_hours_are_interpreted_and_flagged(text, expected, note):
    r = at(text)
    assert r.due_local == expected
    assert note in r.assumptions


def test_a_past_time_with_an_explicit_day_asks():
    r = at("today at 2pm")
    assert r.needs == "past"
    assert r.question


@pytest.mark.parametrize("text,minutes", [
    ("in 30 minutes", 30), ("in 2 hours", 120), ("in an hour", 60), ("in half an hour", 30),
    ("in 90 mins", 90),
])
def test_relative_durations_are_exact_instants(text, minutes):
    r = at(text)
    assert r.due_utc == NOW + __import__("datetime").timedelta(minutes=minutes)
    assert r.explicit_time is True


def test_day_scale_durations_use_the_default_time():
    assert at("in 3 days").due_local == local(2026, 11, 1, 9)
    assert at("in 2 weeks").due_local == local(2026, 11, 12, 9)


@pytest.mark.parametrize("text,expected", [
    ("friday at 9am", local(2026, 10, 30, 9)),
    ("monday", local(2026, 11, 2, 9)),
    ("next monday", local(2026, 11, 2, 9)),
    ("next friday", local(2026, 11, 6, 9)),
    ("this friday at 4pm", local(2026, 10, 30, 16)),
    ("thursday at 9am", local(2026, 11, 5, 9)),     # today's 9 AM passed -> next week
    ("thursday at 5pm", local(2026, 10, 29, 17)),   # still ahead today
    ("next week friday", local(2026, 11, 6, 9)),
    ("this weekend", local(2026, 10, 31, 9)),
])
def test_weekday_phrases(text, expected):
    assert at(text).due_local == expected


@pytest.mark.parametrize("text,expected", [
    ("oct 31 at 10am", local(2026, 10, 31, 10)),
    ("10/31 at 3pm", local(2026, 10, 31, 15)),
    ("31 oct", local(2026, 10, 31, 9)),
    ("on november 15th at 4:30pm", local(2026, 11, 15, 16, 30)),
    ("jan 5", local(2027, 1, 5, 9)),                 # already passed this year -> next year
    ("dec 25 2027", local(2027, 12, 25, 9)),
    ("the 15th", local(2026, 11, 15, 9)),
    ("on the 31st", local(2026, 10, 31, 9)),
])
def test_calendar_dates(text, expected):
    assert at(text).due_local == expected


def test_a_day_of_month_not_in_the_current_month_moves_on():
    november = datetime(2026, 11, 20, 12, 0, tzinfo=ZoneInfo(TZ)).astimezone(timezone.utc)
    assert at("the 31st", now=november).due_local == local(2026, 12, 31, 9)


@pytest.mark.parametrize("text", ["at 1am", "midnight", "at 12:30am", "at 3:59am"])
def test_midnight_to_4am_with_no_day_asks_which_day(text):
    r = at(text)
    assert r.needs == "which_day"
    assert len(r.candidates) == 2
    assert r.candidates[1] - r.candidates[0] == __import__("datetime").timedelta(days=1)


def test_late_night_candidates_start_with_the_next_one_coming():
    r = at("at 1am")
    assert r.candidates[0] == local(2026, 10, 30, 1)


def test_a_named_day_removes_the_ambiguity():
    assert at("tomorrow at 1am").due_local == local(2026, 10, 30, 1)
    assert at("oct 31 at 2am").due_local == local(2026, 10, 31, 2)


def test_4am_and_later_is_not_ambiguous():
    assert at("at 4am").due_local == local(2026, 10, 30, 4)


@pytest.mark.parametrize("text", ["whenever", "", "soon-ish maybe", "sometime"])
def test_unparseable_phrases_ask_instead_of_guessing(text):
    r = at(text)
    assert r.needs == "unparsed"
    assert r.due_utc is None


# ----------------------------------------------------------------- recurrence

def test_daily():
    r = at("every day at 9am")
    assert r.recurrence == {"freq": "daily", "interval": 1}
    assert r.due_local == local(2026, 10, 30, 9)   # today's 9 AM already passed


def test_daily_picks_today_when_the_time_is_still_ahead():
    assert at("daily at 6pm").due_local == local(2026, 10, 29, 18)


def test_weekdays():
    r = at("every weekday at 8:30am")
    assert r.recurrence["byday"] == [0, 1, 2, 3, 4]
    assert r.due_local == local(2026, 10, 30, 8, 30)


def test_a_single_weekday():
    r = at("every friday at 5pm")
    assert r.recurrence == {"freq": "weekly", "interval": 1, "byday": [4]}
    assert r.due_local == local(2026, 10, 30, 17)


def test_multiple_weekdays():
    r = at("every monday and wednesday at 7am")
    assert r.recurrence["byday"] == [0, 2]
    assert r.due_local == local(2026, 11, 2, 7)


def test_every_other_week():
    r = at("every other friday at 10am")
    assert r.recurrence["interval"] == 2 and r.recurrence["byday"] == [4]


def test_every_n_weeks():
    r = at("every 3 weeks")
    assert r.recurrence["freq"] == "weekly" and r.recurrence["interval"] == 3


def test_plain_weekly_uses_the_weekday_of_the_first_date():
    r = at("weekly at 9am")
    assert r.recurrence["byday"] == [3]            # Thursday
    assert r.due_local == local(2026, 11, 5, 9)


def test_every_month_is_not_mistaken_for_monday():
    r = at("every month on the 15th at 9am")
    assert r.recurrence == {"freq": "monthly", "interval": 1, "month_day": 15}
    assert r.due_local == local(2026, 11, 15, 9)


def test_monthly_on_the_31st_must_say_what_short_months_do():
    r = at("every month on the 31st")
    assert r.needs == "month_end"
    assert "last day" in r.question and "skip" in r.question


@pytest.mark.parametrize("phrase,policy", [("use the last day", "last_day"), ("skip", "skip")])
def test_month_end_policy_is_parsed_from_the_answer(phrase, policy):
    r = at(f"every month on the 31st, {phrase}")
    assert r.needs is None
    assert r.recurrence["month_end"] == policy
    assert r.due_local == local(2026, 10, 31, 9)


def test_monthly_on_the_last_day_needs_no_policy():
    r = at("every month on the last day at 6pm")
    assert r.needs is None
    assert r.recurrence["month_day"] == "last"
    assert r.due_local == local(2026, 10, 31, 18)


def test_end_dates():
    assert at("every friday at 5pm until dec 31").ends_on == date(2026, 12, 31)
    assert at("every day at 9am for 3 weeks").ends_on == date(2026, 11, 19)


def test_a_schedule_that_ended_before_it_starts_asks():
    assert at("every friday at 5pm until oct 29").needs == "past"


# ------------------------------------------------------------ tz and helpers

def test_timezone_answers():
    assert parse_timezone_answer("Pacific") == "America/Los_Angeles"
    assert parse_timezone_answer("new york time") == "America/New_York"
    assert parse_timezone_answer("I'm in London") == "Europe/London"
    assert parse_timezone_answer("PT") == "America/Los_Angeles"
    assert parse_timezone_answer("America/Chicago") == "America/Chicago"
    assert parse_timezone_answer("IST") == "Asia/Kolkata"
    assert parse_timezone_answer("banana") is None


def test_timezone_hint_inside_a_request():
    assert find_timezone_hint("tomorrow 3pm pacific") == "America/Los_Angeles"
    assert find_timezone_hint("9am in london") == "Europe/London"
    assert find_timezone_hint("5pm et") == "America/New_York"
    assert find_timezone_hint("tomorrow at 3pm") is None
    assert find_timezone_hint("script") is None   # "pt"-like substrings must not match


def test_stripping_the_hint_leaves_a_parseable_phrase():
    assert strip_timezone_hint("tomorrow 3pm pacific") == "tomorrow 3pm"
    assert at(strip_timezone_hint("tomorrow 9am in london")).due_local == local(2026, 10, 30, 9)


def test_spring_forward_gap_moves_to_the_next_valid_instant():
    ny = ZoneInfo("America/New_York")
    # 2027-03-14 02:30 does not exist; it becomes 03:30 EDT = 07:30 UTC.
    assert localize(datetime(2027, 3, 14, 2, 30), ny) == datetime(2027, 3, 14, 7, 30, tzinfo=timezone.utc)


def test_fall_back_ambiguity_uses_the_first_occurrence():
    ny = ZoneInfo("America/New_York")
    # 2026-11-01 01:30 happens twice; the first is EDT = 05:30 UTC.
    assert localize(datetime(2026, 11, 1, 1, 30), ny) == datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc)


@pytest.mark.parametrize("hour,minute,expected,changed", [
    (23, 15, local(2026, 10, 30, 8), True),
    (6, 30, local(2026, 10, 29, 8), True),
    (22, 0, local(2026, 10, 30, 8), True),
    (8, 0, local(2026, 10, 29, 8), False),
    (14, 0, local(2026, 10, 29, 14), False),
])
def test_quiet_hours_move_derived_times_to_8am(hour, minute, expected, changed):
    result, moved = apply_quiet_hours(local(2026, 10, 29, hour, minute))
    assert result == expected and moved is changed


def test_an_explicit_late_time_is_never_moved_by_resolve():
    r = at("tomorrow at 11pm")
    assert r.due_local == local(2026, 10, 30, 23)


@pytest.mark.parametrize("text", [
    "first monday of next month", "the thursday after next", "tomorrow at 3pm or maybe 4",
    "after the meeting", "next month",
])
def test_half_understood_phrases_are_not_guessed(text):
    r = at(text)
    assert r.needs == "unparsed" and r.due_utc is None


@pytest.mark.parametrize("text,expected", [
    ("tomorrow afternoon please", local(2026, 10, 30, 15)),
    ("around 3pm tomorrow", local(2026, 10, 30, 15)),
    ("on friday at 9am sharp", local(2026, 10, 30, 9)),
])
def test_harmless_filler_words_are_ignored(text, expected):
    assert at(text).due_local == expected


@pytest.mark.parametrize("phone,zone", [
    ("+918307952536", "Asia/Kolkata"),
    ("+44 7700 900123", "Europe/London"),
    ("+971501234567", "Asia/Dubai"),
    ("+14155550100", None),          # +1 spans many zones: ask
    ("+79161234567", None),          # +7 likewise
    ("918307952536", None),          # not E.164: no guess
    (None, None),
])
def test_phone_timezone_only_for_single_zone_countries(phone, zone):
    from wi_nudges.time_rules import phone_timezone
    assert phone_timezone(phone) == zone
