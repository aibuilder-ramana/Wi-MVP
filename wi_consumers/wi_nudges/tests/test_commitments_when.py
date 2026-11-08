"""The date resolver: a closed set of phrases, every row of the design table,
and the boundaries (same weekday, weekends, month ends, year rollover)."""
from datetime import date

import pytest

from wi_nudges.commitments import when

MON = date(2026, 11, 2)       # a Monday


def resolved(expression, sent=MON):
    return when.resolve(expression, sent)


@pytest.mark.parametrize("expression,expected", [
    ("by Friday", date(2026, 11, 6)),
    ("on friday", date(2026, 11, 6)),
    ("this Friday", date(2026, 11, 6)),
    ("Friday", date(2026, 11, 6)),
    ("by Tuesday", date(2026, 11, 3)),
    ("next Tuesday", date(2026, 11, 10)),
    ("Tuesday next week", date(2026, 11, 10)),
    ("next Monday", date(2026, 11, 9)),
    ("tomorrow", date(2026, 11, 3)),
    ("by tomorrow", date(2026, 11, 3)),
    ("tomorrow morning", date(2026, 11, 3)),
    ("tomorrow EOD", date(2026, 11, 3)),
    ("day after tomorrow", date(2026, 11, 4)),
    ("end of the week", date(2026, 11, 6)),
    ("by EOW", date(2026, 11, 6)),
    ("end of the month", date(2026, 11, 30)),
    ("EOM", date(2026, 11, 30)),
    ("in 3 days", date(2026, 11, 5)),
    ("in two days", date(2026, 11, 4)),
    ("in a week", date(2026, 11, 9)),
    ("in 2 weeks", date(2026, 11, 16)),
    ("the 15th", date(2026, 11, 15)),
    ("by the 15th", date(2026, 11, 15)),
    ("by the 1st", date(2026, 12, 1)),
    ("Nov 13", date(2026, 11, 13)),
    ("November 13, 2026", date(2026, 11, 13)),
    ("11/13", date(2026, 11, 13)),
    ("2026-11-13", date(2026, 11, 13)),
    ("by Jan 5", date(2027, 1, 5)),
    ("today", MON), ("tonight", MON), ("EOD", MON), ("end of day", MON), ("COB", MON),
])
def test_the_closed_set_resolves_to_one_date(expression, expected):
    result = resolved(expression)
    assert not isinstance(result, str), result
    assert result.due == expected


@pytest.mark.parametrize("expression,expected,phrase", [
    ("this week", date(2026, 11, 6), "this week"),
    ("by the end of this week", date(2026, 11, 6), "this week"),
    ("next week", date(2026, 11, 13), "next week"),
    ("in a few days", date(2026, 11, 5), "in a few days"),
    ("in the next few days", date(2026, 11, 5), "in a few days"),
    ("in a couple of days", date(2026, 11, 5), "in a few days"),
])
def test_period_phrases_resolve_to_a_fixed_day_and_say_so(expression, expected, phrase):
    result = resolved(expression)
    assert not isinstance(result, str), result
    assert result.due == expected and result.phrase == phrase
    assert result.assumption.startswith(f"I'll treat “{phrase}” as by ") and "November" in result.assumption


@pytest.mark.parametrize("expression,reason", [
    ("soon", when.VAGUE), ("shortly", when.VAGUE), ("asap", when.VAGUE), ("when I get a chance", when.VAGUE),
    ("sometime", when.VAGUE), ("later", when.VAGUE), ("in a bit", when.VAGUE), ("in a couple of weeks", when.VAGUE),
    ("in a few weeks", when.VAGUE),
])
def test_vague_words_are_never_guessed(expression, reason):
    assert resolved(expression) == reason


@pytest.mark.parametrize("expression,reason", [
    ("Monday", when.AMBIGUOUS),                       # said on a Monday: today or next week?
    ("03/04", when.AMBIGUOUS),
    ("tomorrow or Friday", when.AMBIGUOUS),
    ("Tuesday or Wednesday", when.AMBIGUOUS),
    ("Friday, Nov 12", when.AMBIGUOUS),                # Nov 12 2026 is a Thursday
    ("Friday the 13th", when.AMBIGUOUS),
    ("every Friday", when.UNRESOLVABLE),
    ("weekly", when.UNRESOLVABLE),
    ("Friday after next", when.UNRESOLVABLE),
    ("next month", when.UNRESOLVABLE),
    ("the 31st", when.UNRESOLVABLE),                   # November has no 31st
    ("", when.UNRESOLVABLE),
    ("by the time the board meets", when.UNRESOLVABLE),
])
def test_ambiguous_and_unsupported_phrases_are_dropped_with_a_reason(expression, reason):
    assert resolved(expression) == reason


def test_a_weekday_said_on_that_weekday_is_ambiguous_but_next_one_is_not():
    friday = date(2026, 11, 6)
    assert resolved("Friday", friday) == when.AMBIGUOUS
    assert resolved("next Friday", friday).due == date(2026, 11, 13)


def test_end_of_week_on_friday_is_today_and_on_a_weekend_is_ambiguous():
    assert resolved("end of the week", date(2026, 11, 6)).due == date(2026, 11, 6)
    assert resolved("end of the week", date(2026, 11, 7)) == when.AMBIGUOUS
    assert resolved("this week", date(2026, 11, 8)) == when.AMBIGUOUS
    assert resolved("this week", date(2026, 11, 6)).due == date(2026, 11, 6)


def test_end_of_month_on_the_last_day_is_today():
    assert resolved("end of the month", date(2026, 11, 30)).due == date(2026, 11, 30)


def test_day_of_month_boundaries():
    assert resolved("the 31st", date(2026, 1, 30)).due == date(2026, 1, 31)
    assert resolved("the 31st", date(2026, 1, 31)) == when.UNRESOLVABLE         # next month (Feb) has no 31st
    assert resolved("the 15th", date(2026, 11, 20)).due == date(2026, 12, 15)
    assert resolved("the 15th", date(2026, 12, 20)).due == date(2027, 1, 15)
    assert resolved("the 2nd", date(2026, 11, 2)).due == date(2026, 12, 2)       # today's date is not "next"


def test_leap_day_and_year_rollover():
    assert resolved("Feb 29", date(2028, 2, 1)).due == date(2028, 2, 29)
    assert resolved("Feb 29", date(2026, 2, 1)) == when.UNRESOLVABLE
    assert resolved("next Friday", date(2026, 12, 30)).due == date(2027, 1, 8)
    assert resolved("in 3 days", date(2026, 12, 30)).due == date(2027, 1, 2)


def test_time_of_day_is_ignored_and_case_and_punctuation_do_not_matter():
    assert resolved("  By FRIDAY, ").due == date(2026, 11, 6)
    assert resolved("“by Friday”").due == date(2026, 11, 6)
    assert resolved("by Friday evening").due == date(2026, 11, 6)
    assert resolved("by end of day Friday").due == date(2026, 11, 6)       # the weekday decides; EOD is a time of day


def test_a_rule_that_could_misfire_on_substrings_does_not():
    assert resolved("by Sunday").due == date(2026, 11, 8)                  # 'sun' inside nothing else
    assert resolved("by sunshine") == when.UNRESOLVABLE
    assert resolved("by mondays") == when.UNRESOLVABLE
