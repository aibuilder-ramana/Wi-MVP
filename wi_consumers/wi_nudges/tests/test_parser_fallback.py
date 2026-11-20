"""parser_fallback's guard rails on what the model returns: a time in the
past or years away, an unknown repeat, junk fields, and a malformed reply
are all refused (None) rather than turned into a reminder; a usable
repeat is normalised the same way the grammar's would be."""
import json
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from wi_nudges import parser_fallback

from .helpers import NOW

TEST_USER = uuid.UUID("22222222-2222-2222-2222-222222222222")

TZ = "America/Los_Angeles"            # NOW is Thu 2026-10-29 15:00 local


def model(answer: str):
    calls = []

    async def llm(system, user, usage):
        calls.append((system, user))
        return answer

    llm.calls = calls
    return llm


async def parse(answer: str):
    return await parser_fallback.parse("some phrase", NOW, TZ, model(answer), user_id=TEST_USER)


async def test_the_model_is_given_the_users_local_now_not_utc():
    llm = model("{}")
    await parser_fallback.parse("whenever", NOW, TZ, llm, user_id=TEST_USER)
    assert "Now: 2026-10-29 15:00 (Thursday)" in llm.calls[0][1]


@pytest.mark.parametrize("local", [
    "2026-10-29T14:59",     # a minute ago
    "2026-10-29T15:00",     # exactly now is not the future
    "2031-12-01T09:00",     # more than five years out
])
async def test_a_time_in_the_past_or_absurdly_far_off_is_refused(local):
    assert await parse(json.dumps({"in_minutes": None, "local": local})) is None


@pytest.mark.parametrize("answer", [
    '{"local": "next tuesday"}',                            # not the agreed format
    '{"local": "2026-11-02T09:00", "ends_on": "soon"}',     # bad end date
    '{"local": "2026-11-02T09:00", "recurrence": {"freq": "weekly", "interval": "often"}}',
])
async def test_a_malformed_reply_is_refused_not_raised(answer, caplog):
    assert await parse(answer) is None
    assert "llm fallback parse failed" in caplog.text


async def test_a_reply_with_no_json_is_simply_no_answer():
    assert await parse("Sorry, I can't help with that.") is None


async def test_an_unknown_repeat_frequency_is_refused():
    assert await parse('{"local": "2026-11-02T09:00", "recurrence": {"freq": "hourly", "interval": 1}}') is None


async def test_a_repeat_is_kept_to_known_fields_with_a_sane_interval():
    resolved = await parse(
        '{"local": "2026-11-02T09:00", "recurrence": {"freq": "weekly", "interval": 0, "byday": [0], '
        '"month_day": null, "tz": "Mars/Olympus"}, "ends_on": "2026-12-31"}'
    )
    assert resolved.recurrence == {"freq": "weekly", "interval": 1, "byday": [0]}
    assert resolved.ends_on == date(2026, 12, 31)
    assert resolved.confirm is True and resolved.explicit_time is True
    assert resolved.due_local == datetime(2026, 11, 2, 9, 0)
    assert resolved.due_utc == datetime(2026, 11, 2, 9, 0, tzinfo=ZoneInfo(TZ))     # PST after the DST change


async def test_a_missing_interval_defaults_to_every_period():
    resolved = await parse('{"local": "2026-10-30T08:00", "recurrence": {"freq": "daily"}}')
    assert resolved.recurrence == {"freq": "daily", "interval": 1}


async def test_a_monthly_repeat_on_the_31st_falls_back_to_the_last_day_of_short_months():
    resolved = await parse('{"local": "2026-10-31T09:00", "recurrence": {"freq": "monthly", "interval": 1, "month_day": 31}}')
    assert resolved.recurrence == {"freq": "monthly", "interval": 1, "month_day": 31, "month_end": "last_day"}


async def test_a_duration_is_rounded_down_to_whole_minutes_from_the_current_minute():
    now = NOW + timedelta(seconds=42)
    resolved = await parser_fallback.parse("in a bit", now, TZ, model('{"in_minutes": 90.7}'), user_id=TEST_USER)
    assert resolved.due_utc == NOW + timedelta(minutes=90)
    assert resolved.due_local == datetime(2026, 10, 29, 16, 30)


async def test_the_model_failing_outright_is_refused_not_raised():
    async def broken(system, user, usage):
        raise TimeoutError("gateway timed out")

    assert await parser_fallback.parse("x", NOW, TZ, broken, user_id=TEST_USER) is None
