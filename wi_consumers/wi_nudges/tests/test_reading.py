"""Reading a reminder's time (reading.py: one model call, stubbed here) and
the rules that place it (time_rules.resolve), against a fixed "now":
Thursday 2026-10-29 3:00 PM Pacific. The model only returns fields; every
field is checked, and code does the clock maths, the defaults and the
questions."""
import json
import uuid
from datetime import UTC, date, datetime, time, timedelta

import pytest

from wi_nudges import reading, time_rules
from wi_nudges.reading import Reading

NOW = datetime(2026, 10, 29, 22, 0, tzinfo=UTC)      # Thu 3:00 PM PDT
TZ = "America/Los_Angeles"
USER = uuid.UUID("22222222-2222-2222-2222-222222222222")
# The real reading - conftest swaps reading.read for a stand-in (wi_nudges/testing.py) in every other test.
READ = reading.read
READ_SETTING = reading.read_setting


def fields(**kw):
    base = {"in_minutes": None, "date": None, "time": None, "no_am_pm": False, "part_of_day": None, "repeat": None,
            "month_end": None, "ends_on": None, "timezone": None, "sure": True}
    return json.dumps({**base, **kw})


def place(**kw):
    return time_rules.resolve(Reading(**{"sure": True, **kw}), NOW, TZ)


# --- the model's fields, checked ---------------------------------------------------

def test_ordinary_fields_are_kept():
    r = reading.parse(fields(date="2026-10-30", time="15:00", timezone="Europe/London"))
    assert (r.day, r.clock, r.timezone, r.sure) == (date(2026, 10, 30), time(15, 0), "Europe/London", True)


@pytest.mark.parametrize("minutes", [0, -5, 7 * 24 * 60 + 1, 1.5, True, "30"])
def test_an_implausible_duration_is_dropped(minutes):
    assert reading.parse(fields(in_minutes=minutes)).in_minutes is None


def test_a_duration_wins_over_a_date_or_time_given_with_it():
    r = reading.parse(fields(in_minutes=30, date="2026-10-30", time="09:00"))
    assert (r.in_minutes, r.day, r.clock) == (30, None, None)


def test_a_day_that_doesnt_exist_is_flagged_not_guessed():
    r = reading.parse(fields(date="2027-02-30"))
    assert r.day is None and r.bad_date
    assert time_rules.resolve(r, NOW, TZ).question == time_rules.NO_SUCH_DATE


def test_a_bad_time_an_unknown_zone_and_unknown_words_are_dropped():
    r = reading.parse(fields(time="25:99", timezone="Mars/Olympus", part_of_day="brunch", month_end="maybe"))
    assert (r.clock, r.timezone, r.part_of_day, r.month_end) == (None, None, None, None)
    assert not r.gives_a_time


def test_a_repeat_is_kept_to_known_fields_with_a_sane_interval():
    r = reading.parse(fields(repeat={"freq": "weekly", "interval": 0, "byday": [4, 4, 9, "x", 1], "evil": 1}))
    assert r.repeat == {"freq": "weekly", "interval": 1, "byday": [1, 4]}
    assert reading.parse(fields(repeat={"freq": "hourly", "interval": 1})).repeat is None
    assert reading.parse(fields(repeat={"freq": "monthly", "interval": 2, "month_day": "last"})).repeat == \
        {"freq": "monthly", "interval": 2, "month_day": "last"}


def test_sure_is_only_true_when_the_model_says_true():
    assert not reading.parse(fields(sure="yes")).sure and not reading.parse(fields(sure=None)).sure


@pytest.mark.parametrize("raw", ["[]", '"x"', "null"])
def test_json_that_isnt_an_object_reads_as_no_time(raw):
    assert not reading.parse(raw).gives_a_time


async def test_the_model_gets_the_users_local_now_not_utc():
    seen = []

    async def llm(system, user, usage):
        seen.append((user, usage.feature.value))
        return fields(time="15:00")

    await READ("at 3pm", NOW, TZ, llm, user_id=USER)
    assert "Now: 2026-10-29 15:00 (Thursday)" in seen[0][0] and seen[0][1] == "nudges.time_parsing"


async def test_no_model_a_failure_or_no_words_reads_as_none():
    async def broken(system, user, usage):
        raise RuntimeError("down")

    assert await READ("at 3pm", NOW, TZ, None, user_id=USER) is None
    assert await READ("at 3pm", NOW, TZ, broken, user_id=USER) is None
    assert await READ("  ", NOW, TZ, broken, user_id=USER) is None

    async def prose(system, user, usage):
        return "Sure! 3pm."

    assert await READ("at 3pm", NOW, TZ, prose, user_id=USER) is None


# --- the rules ---------------------------------------------------------------------

def test_a_duration_is_added_to_now_by_code_and_never_confirmed():
    r = time_rules.resolve(Reading(in_minutes=90, sure=False), NOW, TZ)
    assert r.due_utc == NOW + timedelta(minutes=90) and r.explicit_time and not r.confirm


def test_a_day_with_no_time_is_9am_and_says_so():
    r = place(day=date(2026, 10, 30))
    assert r.due_local == datetime(2026, 10, 30, 9, 0) and "9:00 AM by default" in r.assumptions


@pytest.mark.parametrize(("part", "hour"), [("morning", 9), ("afternoon", 15), ("evening", 18), ("night", 20)])
def test_a_part_of_the_day_has_its_hour(part, hour):
    assert place(day=date(2026, 10, 30), part_of_day=part).due_local == datetime(2026, 10, 30, hour, 0)


@pytest.mark.parametrize(("hour", "placed", "note"), [(5, 17, "assuming PM"), (9, 9, "assuming AM"), (12, 12, "assuming noon")])
def test_an_hour_without_am_pm_follows_the_rule_and_says_so(hour, placed, note):
    r = place(day=date(2026, 10, 30), clock=time(hour, 0), no_am_pm=True)
    assert r.due_local.hour == placed and note in r.assumptions


def test_no_day_means_today_if_still_ahead_else_the_next_time():
    assert place(clock=time(17, 0)).due_local == datetime(2026, 10, 29, 17, 0)
    later = place(clock=time(11, 0))
    assert later.due_local == datetime(2026, 10, 30, 11, 0) and "next time that comes around" in later.assumptions


def test_an_hour_without_am_pm_and_no_day_is_the_next_time_the_clock_reads_it():
    """Live 2026-12-07: "remind me on 7:25 ist" at 7:22 PM was set for 7:25 AM tomorrow."""
    at_722_pm = datetime(2026, 12, 7, 13, 52, tzinfo=UTC)                     # 7:22 PM IST
    r = time_rules.resolve(Reading(clock=time(7, 25), no_am_pm=True, sure=True), at_722_pm, "Asia/Kolkata")
    assert r.due_local == datetime(2026, 12, 7, 19, 25) and "assuming PM" in r.assumptions
    assert "next time that comes around" not in r.assumptions
    at_8_am = datetime(2026, 12, 7, 2, 30, tzinfo=UTC)                         # 8:00 AM IST
    morning = time_rules.resolve(Reading(clock=time(9, 0), no_am_pm=True, sure=True), at_8_am, "Asia/Kolkata")
    assert morning.due_local == datetime(2026, 12, 7, 9, 0) and "assuming AM" in morning.assumptions
    assert place(clock=time(9, 30), no_am_pm=True).due_local == datetime(2026, 10, 29, 21, 30)   # 3 PM now: 9:30 PM


def test_both_passed_today_or_late_night_keeps_the_bare_hour_rule():
    assert place(clock=time(2, 0), no_am_pm=True).due_local == datetime(2026, 10, 30, 14, 0)    # never 2 AM unasked
    late = datetime(2026, 10, 30, 6, 30, tzinfo=UTC)                           # 11:30 PM PDT: 7 AM and 7 PM passed
    r = time_rules.resolve(Reading(clock=time(7, 0), no_am_pm=True, sure=True), late, TZ)
    assert r.due_local == datetime(2026, 10, 30, 7, 0) and "assuming AM" in r.assumptions


def test_midnight_to_4am_with_no_day_asks_which_day():
    r = place(clock=time(1, 0))
    assert r.needs == "which_day" and r.candidates == [datetime(2026, 10, 30, 1, 0), datetime(2026, 10, 31, 1, 0)]


def test_a_time_in_the_past_is_asked_again_never_saved():
    r = place(day=date(2026, 10, 29), clock=time(10, 0))
    assert r.needs == "past" and r.due_utc is None


def test_too_far_ahead_is_refused():
    assert place(day=date(2040, 1, 1)).needs == "unparsed"


def test_nothing_read_asks_with_examples():
    assert time_rules.resolve(None, NOW, TZ).question == time_rules.UNPARSED
    assert time_rules.resolve(Reading(sure=True), NOW, TZ).needs == "unparsed"


def test_a_reading_the_model_wasnt_sure_of_is_marked_for_confirming():
    assert time_rules.resolve(Reading(day=date(2026, 11, 5), sure=False), NOW, TZ).confirm
    assert not place(day=date(2026, 11, 5)).confirm


def test_a_weekly_repeat_starts_on_its_next_day():
    r = place(repeat={"freq": "weekly", "interval": 1, "byday": [4]}, clock=time(17, 0), ends_on=date(2026, 12, 31))
    assert r.due_local == datetime(2026, 10, 30, 17, 0) and r.ends_on == date(2026, 12, 31)


def test_a_monthly_31st_asks_about_shorter_months_until_answered():
    rule = {"freq": "monthly", "interval": 1, "month_day": 31}
    assert place(repeat=rule).needs == "month_end"
    answered = time_rules.resolve(Reading(repeat=rule, sure=True), NOW, TZ, month_end="last_day")
    assert answered.due_local == datetime(2026, 10, 31, 9, 0) and answered.recurrence["month_end"] == "last_day"
    assert place(repeat=rule, month_end="skip").recurrence["month_end"] == "skip"


def test_a_repeat_that_already_ended_is_asked_again():
    r = place(repeat={"freq": "daily", "interval": 1}, ends_on=date(2026, 10, 1))
    assert r.needs == "past"


# --- the setting, when the agent's call didn't name one ---------------------------

def model(answer):
    async def llm(system, user, usage):
        llm.usage = usage
        return answer
    return llm


async def test_a_setting_is_read_and_checked_against_the_known_ones():
    llm = model('{"setting": "hide_text"}')
    assert await READ_SETTING("keep my reminders private", llm, user_id=USER) == "hide_text"
    assert llm.usage.feature.value == "nudges.settings"
    assert await READ_SETTING("x", model('{"setting": "delete_everything"}'), user_id=USER) is None
    assert await READ_SETTING("x", model('{"setting": null}'), user_id=USER) is None


async def test_no_model_a_failure_or_no_words_reads_no_setting():
    async def broken(system, user, usage):
        raise RuntimeError("down")

    assert await READ_SETTING("stop messaging me", None, user_id=USER) is None
    assert await READ_SETTING("stop messaging me", broken, user_id=USER) is None
    assert await READ_SETTING("stop messaging me", model("not json"), user_id=USER) is None
    assert await READ_SETTING(" ", model('{"setting": "reminders_off"}'), user_id=USER) is None


# --- checks in code that make a reminder confirmed first -------------------------------------

def test_the_weekday_and_next_weekday_fields_are_checked():
    r = reading.parse(fields(date="2026-10-30", time="10:00", weekday=4, next_weekday=True))
    assert (r.weekday, r.next_weekday) == (4, True)
    assert reading.parse(fields(weekday=9)).weekday is None and reading.parse(fields(weekday=True)).weekday is None
    assert reading.parse(fields(next_weekday="yes")).next_weekday is False


def test_a_named_weekday_that_isnt_the_dates_weekday_is_confirmed_first():
    """"Friday at 10" read as Saturday the 31st - the off-by-one-day slip."""
    wrong = place(day=date(2026, 10, 31), clock=time(10, 0), weekday=4)
    right = place(day=date(2026, 10, 30), clock=time(10, 0), weekday=4)
    assert wrong.confirm and not right.confirm and wrong.due_local == datetime(2026, 10, 31, 10, 0)


def test_next_weekday_is_always_confirmed():
    assert place(day=date(2026, 11, 6), clock=time(17, 0), weekday=4, next_weekday=True).confirm


def test_a_repeat_is_not_checked_against_one_weekday():
    r = place(repeat={"freq": "weekly", "interval": 1, "byday": [4]}, clock=time(17, 0), weekday=3)
    assert not r.confirm


def test_a_duration_is_never_confirmed_even_with_odd_fields():
    assert not time_rules.resolve(Reading(in_minutes=30, weekday=2, next_weekday=True, sure=True), NOW, TZ).confirm


@pytest.mark.parametrize(("hour", "part", "placed"), [(9, "night", 21), (5, "evening", 17), (7, "morning", 7),
                                                     (2, "afternoon", 14), (12, "afternoon", 12), (12, "night", 0),
                                                     (2, "night", 2), (11, "night", 23), (12, "morning", 12)])
def test_the_part_of_the_day_settles_an_hour_without_am_pm(hour, part, placed):
    """"aaj raat 9 baje" is 9 PM, not the bare-hour rule's 9 AM."""
    r = place(day=date(2026, 10, 31), clock=time(hour, 0), no_am_pm=True, part_of_day=part)
    assert r.due_local.hour == placed and not any("assuming" in a for a in r.assumptions)


# --- a named weekday, placed by code when the model's date is missing or past (live 2026-12-30) ---

NYE = datetime(2026, 12, 30, 19, 0, tzinfo=UTC)       # Wed 30 Dec, 2:00 PM in New York
NY = "America/New_York"
FRIDAY = 4


def on(now, tz, **kw):
    return time_rules.resolve(Reading(**{"sure": True, **kw}), now, tz)


async def test_the_model_is_given_today_and_the_next_7_days_with_their_year():
    seen = []

    async def llm(system, user, usage):
        seen.append(user)
        return fields(date="2027-01-01", weekday=FRIDAY)

    await READ("on Friday", NYE, NY, llm, user_id=USER)
    assert "Now: 2026-12-30 14:00 (Wednesday)" in seen[0]
    assert "Wednesday 2026-12-30 (today), Thursday 2026-12-31, Friday 2027-01-01" in seen[0]
    assert "Wednesday 2027-01-06" in seen[0] and "2027-01-07" not in seen[0]


@pytest.mark.parametrize("model_date", [date(2026, 12, 25), date(2026, 1, 1), date(2026, 12, 30), None])
def test_friday_on_wednesday_30_december_is_friday_1_january_whatever_past_date_the_model_gave(model_date):
    """The live case: "remind me to call Gourav on Friday" said on Wed 30 Dec
    got "That time has already passed". Last week's Friday, the wrong year,
    today at 9 AM (already gone) or no date at all - all are next Friday."""
    r = on(NYE, NY, day=model_date, weekday=FRIDAY)
    assert r.needs is None and r.due_local == datetime(2027, 1, 1, 9, 0) and not r.confirm
    assert "9:00 AM by default" in r.assumptions


def test_a_right_date_from_the_model_is_kept():
    r = on(NYE, NY, day=date(2027, 1, 1), clock=time(15, 0), weekday=FRIDAY)
    assert r.due_local == datetime(2027, 1, 1, 15, 0) and not r.confirm


@pytest.mark.parametrize(("weekday", "model_date", "placed"), [
    (FRIDAY, date(2026, 10, 23), date(2026, 10, 30)),       # Thu 29 Oct: this Friday
    (0, date(2026, 10, 26), date(2026, 11, 2)),             # Monday, across the month end
])
def test_a_past_weekday_across_a_month_end_is_the_coming_one(weekday, model_date, placed):
    r = place(day=model_date, weekday=weekday)
    assert r.needs is None and r.due_local == datetime.combine(placed, time(9, 0))


def test_todays_weekday_is_today_while_the_time_is_still_ahead():
    assert on(NYE, NY, day=date(2026, 12, 30), clock=time(17, 0), weekday=2).due_local == datetime(2026, 12, 30, 17, 0)
    # A past date from the model for today's weekday: still today, the time is ahead.
    assert on(NYE, NY, day=date(2026, 12, 23), clock=time(17, 0), weekday=2).due_local == datetime(2026, 12, 30, 17, 0)


def test_todays_weekday_once_the_time_has_passed_is_next_week():
    assert on(NYE, NY, day=date(2026, 12, 30), clock=time(10, 0), weekday=2).due_local == datetime(2027, 1, 6, 10, 0)
    # "Friday" with no time, said on a Friday after 9 AM: the 9 AM default has passed today.
    friday_10am = datetime(2027, 1, 1, 15, 0, tzinfo=UTC)
    assert on(friday_10am, NY, day=date(2027, 1, 1), weekday=FRIDAY).due_local == datetime(2027, 1, 8, 9, 0)


def test_next_friday_with_a_past_date_is_placed_and_still_confirmed():
    r = on(NYE, NY, day=date(2026, 12, 25), weekday=FRIDAY, next_weekday=True)
    assert r.due_local == datetime(2027, 1, 1, 9, 0) and r.confirm


def test_a_future_date_on_another_weekday_is_kept_and_confirmed_not_moved():
    """"Thursday Jan 8" (a Friday): the user may mean the date - asked, never moved silently."""
    r = on(NYE, NY, day=date(2027, 1, 8), weekday=3)
    assert r.due_local == datetime(2027, 1, 8, 9, 0) and r.confirm


def test_the_users_own_zone_decides_which_friday():
    """1:30 AM Fri 1 Jan in India is still Thu 31 Dec in New York: both get Fri 1 Jan, each in their zone."""
    instant = datetime(2026, 12, 31, 20, 0, tzinfo=UTC)
    india = on(instant, "Asia/Kolkata", day=date(2026, 12, 25), weekday=FRIDAY)
    new_york = on(instant, NY, day=date(2026, 12, 25), weekday=FRIDAY)
    assert india.due_local == new_york.due_local == datetime(2027, 1, 1, 9, 0)
    assert india.due_utc == datetime(2027, 1, 1, 3, 30, tzinfo=UTC)
    assert new_york.due_utc == datetime(2027, 1, 1, 14, 0, tzinfo=UTC)


def test_every_friday_keeps_its_recurrence():
    r = on(NYE, NY, repeat={"freq": "weekly", "interval": 1, "byday": [FRIDAY]}, clock=time(17, 0))
    assert r.recurrence is not None and r.due_local == datetime(2027, 1, 1, 17, 0) and not r.confirm


def test_a_plain_past_date_without_a_weekday_is_still_asked_again():
    assert on(NYE, NY, day=date(2026, 12, 25)).needs == "past"


@pytest.mark.parametrize("model_date", [None, date(2027, 1, 1)])
def test_friday_at_9_is_9am_on_friday_even_without_the_models_date(model_date):
    """Codex review of #538: with no date, "Friday at 9" became Friday 9 PM, unconfirmed -
    the today-only "next time the clock reads 9" rule ran as if no day was named."""
    r = on(NYE, NY, day=model_date, weekday=FRIDAY, clock=time(9, 0), no_am_pm=True)
    assert r.due_local == datetime(2027, 1, 1, 9, 0) and "assuming AM" in r.assumptions and not r.confirm


@pytest.mark.parametrize("model_date", [None, date(2027, 1, 4)])
def test_monday_at_2am_is_monday_not_tonight_or_tomorrow_night(model_date):
    """A named weekday is a day: no "which day do you mean?" for a late-night time."""
    r = on(NYE, NY, day=model_date, weekday=0, clock=time(2, 0))
    assert r.needs is None and r.due_local == datetime(2027, 1, 4, 2, 0)


def test_late_night_with_no_day_at_all_still_asks_which_day():
    assert on(NYE, NY, clock=time(2, 0)).needs == "which_day"
