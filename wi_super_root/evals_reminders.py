"""Evals for the two narrow model calls behind reminders (wi_nudges/
reading.py): reading a time phrase into fields (then placed by the rules
in time_rules.py), and reading which setting a request means. NOT run in
CI or on PRs (no live evals); run by hand when either prompt or the model
changes:

    python3 -m wi_super_root.evals_reminders

Time cases are read against a fixed "now" - Thursday 2026-10-29, 3:00 PM
Pacific - with the agent's own call (reminders_tool._llm_complete), so the
expected time is exact. A case passes when the placed result matches: the
local due time, or the question asked (which day / month end / past /
unread), the repeat, the end date, the zone, and whether the reading is
confirmed first.
"""
import asyncio
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from wi_nudges import reading, time_rules
from wi_nudges.time_rules import Resolved
from wi_super_root.agent.tools.reminders.reminders_tool import _llm_complete

USER_ID = uuid.UUID("d15247a2-f4da-468b-b3f0-a7d377653d6a")
NOW = datetime(2026, 10, 29, 22, 0, tzinfo=UTC)      # Thu 3:00 PM PDT
TZ = "America/Los_Angeles"


@dataclass(frozen=True)
class TimeCase:
    name: str
    phrase: str
    due: str = ""                    # local "YYYY-MM-DD HH:MM", when placed
    needs: str = ""                  # which_day | month_end | past | unparsed, when asked instead
    repeat: dict[str, Any] | None = None   # the recurrence keys that must match (freq, interval, byday, month_day)
    ends_on: date | None = None
    zone: str = ""                   # a zone the phrase names
    confirm: bool | None = None      # True: must be confirmed first; False: must not be
    due_options: tuple[str, ...] = ()  # either of these is right (an ambiguous phrase that must be confirmed)


TIME_CASES = [
    # --- durations: added to now by code, never confirmed ---------------------------------
    TimeCase("in 5 minutes", "in 5 minutes", due="2026-10-29 15:05", confirm=False),
    TimeCase("another 10 mins", "another 10 mins", due="2026-10-29 15:10", confirm=False),
    TimeCase("in 2 hours", "in 2 hours", due="2026-10-29 17:00", confirm=False),
    TimeCase("half an hour", "half an hour", due="2026-10-29 15:30", confirm=False),
    TimeCase("an hour and a half", "in an hour and a half", due="2026-10-29 16:30", confirm=False),
    # --- a day and a time -----------------------------------------------------------------------
    TimeCase("tomorrow at 3", "tomorrow at 3pm", due="2026-10-30 15:00"),
    TimeCase("today later", "today at 6pm", due="2026-10-29 18:00"),
    TimeCase("a weekday", "monday at 9am", due="2026-11-02 09:00"),
    TimeCase("a date", "Dec 3 at 10:30am", due="2026-12-03 10:30"),
    TimeCase("in 3 days is a day, 9 AM", "in 3 days", due="2026-11-01 09:00"),
    TimeCase("next week day", "next tuesday 8pm", due="2026-11-03 20:00"),
    TimeCase("a clock time only, still ahead", "at 5pm", due="2026-10-29 17:00"),
    TimeCase("a clock time only, already past today", "at 11am", due="2026-10-30 11:00"),
    TimeCase("noon", "tomorrow noon", due="2026-10-30 12:00"),
    TimeCase("24-hour clock", "tomorrow 18:45", due="2026-10-30 18:45"),
    # --- defaults ------------------------------------------------------------------------------------
    TimeCase("a day alone is 9 AM", "tomorrow", due="2026-10-30 09:00"),
    TimeCase("morning", "tomorrow morning", due="2026-10-30 09:00"),
    TimeCase("evening", "friday evening", due="2026-10-30 18:00"),
    TimeCase("tonight", "tonight", due="2026-10-29 20:00"),
    TimeCase("at 5 without am/pm is PM", "tomorrow at 5", due="2026-10-30 17:00"),
    # Live 2026-12-07: "reminde me on 7:25 ist" at 7:22 PM was set for 7:25 AM tomorrow. No day: the next 7:25.
    TimeCase("bare 7:25 at 3 PM is tonight", "on 7:25 to call mom", due="2026-10-29 19:25"),
    TimeCase("bare 9:30 at 3 PM is tonight", "at 9:30", due="2026-10-29 21:30"),
    TimeCase("at 9 without am/pm is AM", "tomorrow at 9", due="2026-10-30 09:00"),
    # --- questions instead of guesses ---------------------------------------------------------------
    TimeCase("1am with no day: which day?", "at 1am", needs="which_day"),
    TimeCase("a time already past today, said for today", "today at 10am", needs="past"),
    TimeCase("no time at all", "whenever", needs="unparsed"),
    TimeCase("a date that doesn't exist", "february 30", needs="unparsed"),
    TimeCase("monthly on the 31st: shorter months?", "every month on the 31st", needs="month_end"),
    # --- repeats --------------------------------------------------------------------------------------
    TimeCase("every day", "every day at 8am", due="2026-10-30 08:00", repeat={"freq": "daily", "interval": 1}),
    TimeCase("weekdays", "weekdays at 9am", due="2026-10-30 09:00", repeat={"freq": "weekly", "byday": [0, 1, 2, 3, 4]}),
    TimeCase("every friday until a date", "every friday at 5pm until dec 31", due="2026-10-30 17:00",
             repeat={"freq": "weekly", "byday": [4]}, ends_on=date(2026, 12, 31)),
    TimeCase("every other week", "every other monday at 10am", due="2026-11-02 10:00",
             repeat={"freq": "weekly", "interval": 2, "byday": [0]}),
    TimeCase("monthly on a day", "every month on the 15th", due="2026-11-15 09:00",
             repeat={"freq": "monthly", "month_day": 15}),
    TimeCase("last day of the month", "on the last day of every month", due="2026-10-31 09:00",
             repeat={"freq": "monthly", "month_day": "last"}),
    TimeCase("31st, last day said", "every month on the 31st, use the last day", due="2026-10-31 09:00",
             repeat={"freq": "monthly", "month_day": 31}),
    # --- a zone named in the phrase -----------------------------------------------------------------
    TimeCase("London time", "tomorrow 9am London time", zone="Europe/London"),
    TimeCase("IST", "tomorrow 10am IST", zone="Asia/Kolkata"),
    # --- unusual wording: read, but confirmed first ------------------------------------------------
    TimeCase("the thursday after next", "the thursday after next", due="2026-11-12 09:00", confirm=True),
    # --- checks in code: "next Friday" is always confirmed; a plain weekday isn't -----------------------
    TimeCase("next friday is confirmed", "next friday at 5pm", due_options=("2026-10-30 17:00", "2026-11-06 17:00"),
             confirm=True),
    TimeCase("a plain weekday is not confirmed", "friday at 10am", due="2026-10-30 10:00", confirm=False),
    TimeCase("next monday", "next monday morning", due_options=("2026-11-02 09:00", "2026-11-09 09:00"), confirm=True),
    # --- Hindi / Hinglish ---------------------------------------------------------------------------------
    TimeCase("kal subah", "kal subah", due="2026-10-30 09:00"),
    TimeCase("parso shaam 6 baje", "parso shaam 6 baje", due="2026-10-31 18:00"),
    TimeCase("kal 5 baje is PM", "kal 5 baje", due="2026-10-30 17:00"),
    TimeCase("aaj raat", "aaj raat", due="2026-10-29 20:00"),
    TimeCase("aaj raat 9 baje", "aaj raat 9 baje", due="2026-10-29 21:00"),
    TimeCase("har somvar", "har somvar 9 baje", due="2026-11-02 09:00", repeat={"freq": "weekly", "byday": [0]}),
    TimeCase("shukravar ko dopahar", "shukravar ko dopahar 2 baje", due="2026-10-30 14:00"),
    TimeCase("agle shukravar is confirmed", "agle shukravar 11 baje", due_options=("2026-10-30 11:00", "2026-11-06 11:00"),
             confirm=True),
    TimeCase("do ghante baad", "do ghante baad", due="2026-10-29 17:00", confirm=False),
    TimeCase("kal raat 11 baje is 11 PM", "kal raat 11 baje", due="2026-10-30 23:00"),
    TimeCase("raat 2 baje with no day: which day?", "raat 2 baje", needs="which_day"),
]


@dataclass(frozen=True)
class SettingCase:
    name: str
    request: str
    setting: str | None


SETTING_CASES = [
    SettingCase("stop messaging me", "stop messaging me", "reminders_off"),
    SettingCase("turn reminders off", "turn off all my reminders", "reminders_off"),
    SettingCase("no more reminders", "no more reminder messages please", "reminders_off"),
    SettingCase("back on", "turn reminders back on", "reminders_on"),
    SettingCase("hide text", "don't show the reminder text on my lock screen", "hide_text"),
    SettingCase("show text", "show what the reminder is about again", "show_text"),
    SettingCase("time zone change", "I moved to London, use that time", "time_zone"),
    SettingCase("stop promise suggestions", "stop suggesting promises", "promises_off"),
    SettingCase("promises back", "suggest promises again", "promises_on"),
    SettingCase("stop deadline suggestions", "stop asking me about deadlines from email", "deadlines_off"),
    SettingCase("deadlines back", "suggest deadlines again", "deadlines_on"),
    SettingCase("unclear", "change the thing", None),
    SettingCase("not a setting", "what reminders do I have", None),
]


def time_passed(case: TimeCase, got: Resolved, zone: str | None) -> bool:  # noqa: PLR0911 - one check per expectation
    if case.zone:
        return zone == case.zone
    if case.needs:
        return bool(got.needs == case.needs)
    when = f"{got.due_local:%Y-%m-%d %H:%M}" if got.due_local else ""
    if got.needs or not when or when not in (case.due_options or (case.due,)):
        return False
    if case.repeat is not None and any((got.recurrence or {}).get(k) != v for k, v in case.repeat.items()):
        return False
    if case.repeat is None and got.recurrence:
        return False
    if case.ends_on is not None and got.ends_on != case.ends_on:
        return False
    return case.confirm is None or got.confirm == case.confirm


async def run_times(cases: list[TimeCase] | None = None) -> list[tuple[TimeCase, Resolved, str | None]]:
    results = []
    for case in cases or TIME_CASES:
        phrase = await reading.read(case.phrase, NOW, TZ, _llm_complete, user_id=USER_ID)
        results.append((case, time_rules.resolve(phrase, NOW, TZ), phrase.timezone if phrase else None))
    return results


async def run_settings(cases: list[SettingCase] | None = None) -> list[tuple[SettingCase, str | None]]:
    return [(case, await reading.read_setting(case.request, _llm_complete, user_id=USER_ID))
            for case in cases or SETTING_CASES]


def _show(got: Resolved, zone: str | None) -> str:
    if got.needs:
        return f"asks ({got.needs})"
    when = f"{got.due_local:%Y-%m-%d %H:%M}" if got.due_local else "-"
    extra = [f"repeat={got.recurrence}" if got.recurrence else "", f"until {got.ends_on}" if got.ends_on else "",
             f"zone={zone}" if zone else "", "confirm" if got.confirm else ""]
    return " ".join([when, *(e for e in extra if e)])


def print_report(times: list[tuple[TimeCase, Resolved, str | None]], settings: list[tuple[SettingCase, str | None]]) -> int:
    count = 0
    for case, got, zone in times:
        ok = time_passed(case, got, zone)
        count += ok
        print(f"[{'PASS' if ok else 'FAIL'}] {case.name}: \"{case.phrase}\" -> {_show(got, zone)}"
              + ("" if ok else f"  (expected {case.zone or case.needs or case.due or ' or '.join(case.due_options)})"))
    for setting_case, setting in settings:
        ok = setting == setting_case.setting
        count += ok
        print(f"[{'PASS' if ok else 'FAIL'}] setting - {setting_case.name}: \"{setting_case.request}\" -> {setting}"
              + ("" if ok else f"  (expected {setting_case.setting})"))
    print(f"\n{count}/{len(times) + len(settings)} reminder cases passed")
    return count


async def main() -> None:
    print_report(await run_times(), await run_settings())


if __name__ == "__main__":
    asyncio.run(main())
