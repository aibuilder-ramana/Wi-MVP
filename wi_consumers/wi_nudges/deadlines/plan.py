"""When a deadline reminder would fire. Pure: the same rule runs when a
suggestion is created, when it is about to be sent, and when the user says
yes, so a time that has gone stale is recomputed and a suggestion with no
time left simply closes.

  due two or more days away     the day before, at the reminder hour (9 AM)
  due tomorrow, 9 AM has passed this evening (6 PM, or 30 minutes from now if
                                later), no later than 8:30 PM
  due today / past / no evening nothing - the suggestion is not made

Act-now events (due today, overdue, failed payment) have their own rule, plan_urgent:
this evening if there is one left, else (overdue / failed only) 9 AM tomorrow.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from wi_common.db.models import NudgePreference

from ..config import NudgesConfig
from ..time_rules import apply_quiet_hours, localize, to_local

EVENING_LATEST = time(20, 30)


@dataclass(frozen=True)
class ReminderPlan:
    remind_at: datetime        # aware UTC
    remind_local: datetime     # naive wall clock in the user's zone
    style: str                 # "morning" | "evening"


def plan_reminder(due_date: date, now_utc: datetime, tz_name: str, cfg: NudgesConfig) -> ReminderPlan | None:
    tz = ZoneInfo(tz_name)
    now_local = to_local(now_utc, tz_name)
    today = now_local.date()
    if due_date <= today:
        return None

    ideal_local, _ = apply_quiet_hours(datetime.combine(due_date - timedelta(days=1), time(cfg.deadline_remind_hour)))
    ideal_utc = localize(ideal_local, tz)
    if ideal_utc >= now_utc + timedelta(minutes=cfg.deadline_min_lead_minutes):
        return ReminderPlan(ideal_utc, ideal_local, "morning")

    if due_date == today + timedelta(days=1):
        evening = datetime.combine(today, time(cfg.deadline_evening_hour))
        evening = max(evening, now_local.replace(second=0, microsecond=0) + timedelta(minutes=cfg.deadline_evening_lead_minutes))
        if evening.date() == today and evening.time() <= EVENING_LATEST:     # past midnight is not 'this evening'
            return ReminderPlan(localize(evening, tz), evening, "evening")
    return None


URGENT_KINDS = ("today", "overdue", "failed")


def plan_urgent(kind: str, now_utc: datetime, tz_name: str, cfg: NudgesConfig) -> ReminderPlan | None:
    """When to remind about something that needs doing NOW. A payment due today only makes
    sense this evening (a 9 AM tomorrow reminder is a day late); an overdue or failed payment
    can wait for the next morning."""
    tz = ZoneInfo(tz_name)
    now_local = to_local(now_utc, tz_name)
    evening = datetime.combine(now_local.date(), time(cfg.deadline_evening_hour))
    evening = max(evening, now_local.replace(second=0, microsecond=0) + timedelta(minutes=cfg.deadline_evening_lead_minutes))
    if evening.date() == now_local.date() and evening.time() <= EVENING_LATEST:
        return ReminderPlan(localize(evening, tz), evening, "evening")
    if kind == "today":
        return None
    morning, _ = apply_quiet_hours(datetime.combine(now_local.date() + timedelta(days=1), time(cfg.deadline_remind_hour)))
    return ReminderPlan(localize(morning, tz), morning, "morning")


def plan_for(kind: str | None, due_date: date, now_utc: datetime, tz_name: str, cfg: NudgesConfig) -> ReminderPlan | None:
    """The one entry point: an act-now kind uses plan_urgent, anything else the day-before rule."""
    if kind in URGENT_KINDS:
        return plan_urgent(kind, now_utc, tz_name, cfg)
    return plan_reminder(due_date, now_utc, tz_name, cfg)


# Where a stored time zone came from. The user said it ("explicit"), answered the question
# ("asked") or it was saved by hand ("stored"): all confirmed. "calendar" is a guess from
# the zones of their calendar events and is not.
# A zone the user chose themselves (users.timezone_source); one guessed from
# their Calendar or phone does not count as confirmed.
CONFIRMED_ZONE_SOURCES = ("user",)


def zone_is_confirmed(prefs: NudgePreference | None, tz_name: str) -> bool:
    return prefs is not None and prefs.timezone == tz_name and prefs.timezone_source in CONFIRMED_ZONE_SOURCES


def zone_label(prefs: NudgePreference | None, tz_name: str) -> str | None:
    """The friendly zone name to show next to a time, or None when the user has confirmed it."""
    from ..time_rules import friendly_tz
    return None if zone_is_confirmed(prefs, tz_name) else friendly_tz(tz_name)
