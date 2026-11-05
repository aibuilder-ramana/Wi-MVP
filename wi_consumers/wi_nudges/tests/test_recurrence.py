from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from wi_nudges.recurrence import describe, first_on_or_after, next_after
from wi_nudges.time_rules import localize


def dt(y, m, d, h=9, mi=0):
    return datetime(y, m, d, h, mi)


def test_daily_and_interval():
    assert next_after({"freq": "daily", "interval": 1}, dt(2026, 10, 29)) == dt(2026, 10, 30)
    assert next_after({"freq": "daily", "interval": 3}, dt(2026, 10, 29)) == dt(2026, 11, 1)


def test_weekly_walks_the_selected_days_then_the_next_cycle():
    rule = {"freq": "weekly", "interval": 1, "byday": [0, 2]}   # Mon, Wed
    monday = dt(2026, 11, 2)
    wednesday = next_after(rule, monday)
    assert wednesday == dt(2026, 11, 4)
    assert next_after(rule, wednesday) == dt(2026, 11, 9)


def test_every_other_week_skips_the_off_week():
    rule = {"freq": "weekly", "interval": 2, "byday": [4]}
    assert next_after(rule, dt(2026, 10, 30)) == dt(2026, 11, 13)


def test_monthly_31st_uses_the_last_day_in_short_months():
    rule = {"freq": "monthly", "interval": 1, "month_day": 31, "month_end": "last_day"}
    nov = next_after(rule, dt(2026, 10, 31))
    assert nov == dt(2026, 11, 30)
    assert next_after(rule, nov) == dt(2026, 12, 31)


def test_monthly_31st_can_skip_short_months():
    rule = {"freq": "monthly", "interval": 1, "month_day": 31, "month_end": "skip"}
    assert next_after(rule, dt(2026, 10, 31)) == dt(2026, 12, 31)   # November skipped
    assert next_after(rule, dt(2027, 1, 31)) == dt(2027, 3, 31)     # February skipped


def test_leap_year_february_29th():
    rule = {"freq": "monthly", "interval": 1, "month_day": 29, "month_end": "last_day"}
    assert next_after(rule, dt(2028, 1, 29)) == dt(2028, 2, 29)
    assert next_after(rule, dt(2027, 1, 29)) == dt(2027, 2, 28)


def test_last_day_of_every_month():
    rule = {"freq": "monthly", "interval": 1, "month_day": "last"}
    assert next_after(rule, dt(2027, 2, 28)) == dt(2027, 3, 31)


def test_the_series_ends_after_ends_on():
    rule = {"freq": "daily", "interval": 1}
    assert next_after(rule, dt(2026, 12, 30), ends_on=date(2026, 12, 31)) == dt(2026, 12, 31)
    assert next_after(rule, dt(2026, 12, 31), ends_on=date(2026, 12, 31)) is None


def test_first_on_or_after_respects_the_floor_and_now():
    rule = {"freq": "weekly", "interval": 1, "byday": [4]}
    now = dt(2026, 10, 29, 15)
    assert first_on_or_after(rule, now, time(9), strictly_after=now) == dt(2026, 10, 30)


def test_wall_clock_time_survives_a_dst_change():
    """Every Sunday 9:00 in New York: the local time stays 9:00 across
    the 2026-11-01 fall-back, so the UTC instant shifts by an hour."""
    ny = ZoneInfo("America/New_York")
    rule = {"freq": "weekly", "interval": 1, "byday": [6]}
    before = dt(2026, 10, 25)
    after = next_after(rule, before)
    assert after == dt(2026, 11, 1)
    assert (localize(before, ny).hour, localize(after, ny).hour) == (13, 14)


def test_descriptions():
    assert describe({"freq": "daily", "interval": 1}) == "every day"
    assert describe({"freq": "weekly", "interval": 1, "byday": [4]}) == "every Friday"
    assert describe({"freq": "weekly", "interval": 1, "byday": [0, 1, 2, 3, 4]}) == "every weekday"
    assert describe({"freq": "weekly", "interval": 2, "byday": [4]}) == "every 2 weeks on Friday"
    assert describe({"freq": "monthly", "interval": 1, "month_day": 15}) == "every month on the 15th"
    assert "last day in shorter months" in describe(
        {"freq": "monthly", "interval": 1, "month_day": 31, "month_end": "last_day"})
