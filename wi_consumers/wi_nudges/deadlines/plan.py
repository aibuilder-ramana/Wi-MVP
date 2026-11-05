"""When a deadline reminder would fire. Pure: the same rule runs when a
suggestion is created, when it is about to be sent, and when the user says
yes, so a time that has gone stale is recomputed and a suggestion with no
time left simply closes.

  due two or more days away     the day before, at the reminder hour (9 AM)
  due tomorrow, 9 AM has passed this evening (6 PM, or 30 minutes from now if
                                later), no later than 8:30 PM
  due today / past / no evening nothing - the suggestion is not made
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from ..config import NudgesConfig
from ..time_rules import apply_quiet_hours, localize, to_local

EVENING_LATEST = time(20, 30)


@dataclass(frozen=True)
class ReminderPlan:
    remind_at: datetime        # aware UTC
    remind_local: datetime     # naive wall clock in the user's zone
    style: str                 # "morning" | "evening"


def plan_reminder(due_date: date, now_utc: datetime, tz_name: str, cfg: NudgesConfig) -> Optional[ReminderPlan]:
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
        if evening.time() <= EVENING_LATEST:
            return ReminderPlan(localize(evening, tz), evening, "evening")
    return None
