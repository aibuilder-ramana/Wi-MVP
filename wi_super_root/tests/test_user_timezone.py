"""The user's time zone: what they set > Google Calendar > phone country >
unknown, and the agent reading times in that zone."""
import uuid
from datetime import UTC, datetime, timezone
from types import SimpleNamespace

import pytest

from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.memory import user_attributes as tz
from wi_super_root.agent.tools.user import profile_tool

NOV_17_2045_UTC = datetime(2026, 11, 17, 20, 45, tzinfo=UTC)


@pytest.fixture
def sources(monkeypatch):
    state = SimpleNamespace(stored=(None, None), calendar=None, saved=[])

    async def stored(user_id):
        return state.stored

    async def calendar(user_id, fresh=False):
        return state.calendar

    async def save(user_id, zone, source="user"):
        state.saved.append((zone, source))
        return True

    monkeypatch.setattr(tz, "_stored", stored)
    monkeypatch.setattr(tz, "calendar_timezone", calendar)
    monkeypatch.setattr(tz, "save_timezone", save)
    return state


@pytest.mark.parametrize("stored,calendar,phone,expected,saved", [
    # The user's own choice always wins and is never overwritten.
    (("Europe/London", "user"), "Asia/Kolkata", "918307952536", ("Europe/London", "user"), []),
    # Google Calendar replaces the phone's guess, and is stored.
    (("Asia/Kolkata", "phone"), "America/Chicago", "918307952536", ("America/Chicago", "calendar"),
     [("America/Chicago", "calendar")]),
    # Already stored from the calendar: nothing to save again.
    (("America/Chicago", "calendar"), "America/Chicago", None, ("America/Chicago", "calendar"), []),
    # Stored from the phone at signup, no calendar: kept as is.
    (("Asia/Kolkata", "phone"), None, "918307952536", ("Asia/Kolkata", "phone"), []),
    # An account from before this existed: filled in from the phone, once.
    ((None, None), None, "918307952536", ("Asia/Kolkata", "phone"), [("Asia/Kolkata", "phone")]),
    ((None, None), None, "14155550100", (None, "unknown"), []),   # +1 spans several zones
])
async def test_the_stored_zone_and_who_may_replace_it(sources, stored, calendar, phone, expected, saved):
    sources.stored, sources.calendar = stored, calendar
    assert await tz.resolve_timezone(uuid.uuid4(), phone) == expected
    assert sources.saved == saved


async def test_connecting_google_stores_the_calendars_zone(sources):
    sources.calendar = "Europe/Berlin"
    assert await tz.sync_calendar_timezone(uuid.uuid4()) == "Europe/Berlin"
    assert sources.saved == [("Europe/Berlin", "calendar")]


def test_the_agent_is_told_the_users_local_date_time_and_offset():
    # 20:45 UTC on the 17th is already the 18th in India.
    assert graph_module.now_text(NOV_17_2045_UTC, "Asia/Kolkata") == "Wednesday, November 18, 2026, 02:15 in Asia/Kolkata (UTC+05:30)"
    rules = graph_module.time_rules("Asia/Kolkata")
    assert "time zone is Asia/Kolkata" in rules and "UTC offset shown in <now>" in rules
    assert "never answer with a past year's dates" in rules


def test_an_unknown_zone_makes_the_agent_ask_first():
    assert graph_module.now_text(NOV_17_2045_UTC, None) == "Tuesday, November 17, 2026, 20:45 UTC"
    rules = graph_module.time_rules(None)
    assert "ask which city they're in" in rules and "update_profile" in rules


def test_the_prompt_uses_the_zone_from_the_state():
    prompt = graph_module._prompt_with_date(False)
    assert "Asia/Dubai" in prompt({"messages": [], "timezone": "Asia/Dubai"})[0].content
    assert "unknown" in prompt({"messages": []})[0].content


async def test_update_profile_saves_a_real_zone_and_refuses_a_made_up_one(monkeypatch):
    saved = []

    async def save(user_id, zone, source="user"):
        saved.append((zone, source))

    monkeypatch.setattr(profile_tool.user_attributes, "save_timezone", save)
    config = {"configurable": {"user_id": uuid.uuid4()}}
    ok = await profile_tool.update_profile.ainvoke({"timezone": " Europe/London "}, config=config)
    assert ok.startswith("Saved: time zone Europe/London") and saved == [("Europe/London", "user")]
    bad = await profile_tool.update_profile.ainvoke({"timezone": "London time"}, config=config)
    assert "isn't a time zone name" in bad and saved == [("Europe/London", "user")]
