"""free_slots (wi_web_service/expert_calendar/slots.py, N04): the pure rules
of the expert's availability, including DST. No database."""
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from wi_web_service.expert_calendar.slots import Availability, DateRange, Interval, free_slots


def _availability(**fields: object) -> Availability:
    base = Availability(weekdays=31, start_minute=9 * 60, end_minute=18 * 60, max_per_day=5,
                        min_notice_minutes=0, timezone="UTC")
    return replace(base, **fields)


def _utc(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def test_prefers_one_free_time_per_day_until_three():
    # Monday 2026-12-07, 08:00 UTC; Mon–Fri, 09:00–18:00.
    starts = free_slots(availability=_availability(), time_off=[], busy=[], duration_minutes=30,
                        now=_utc(2026, 12, 7, 8))
    assert [s.isoformat() for s in starts] == [
        "2026-12-07T09:00:00+00:00", "2026-12-08T09:00:00+00:00", "2026-12-09T09:00:00+00:00",
    ]


def test_minimum_notice_moves_the_first_candidate():
    starts = free_slots(availability=_availability(min_notice_minutes=120), time_off=[], busy=[],
                        duration_minutes=30, now=_utc(2026, 12, 7, 8, 45))
    assert starts[0].isoformat() == "2026-12-07T11:00:00+00:00"   # 10:45 rounded up to the next half hour
    assert [s.date().isoformat() for s in starts] == ["2026-12-07", "2026-12-08", "2026-12-09"]


def test_max_per_day_skips_a_full_day():
    monday = datetime(2026, 12, 7, 9, 0, tzinfo=UTC)
    busy = [Interval(monday + timedelta(minutes=30 * i), monday + timedelta(minutes=30 * (i + 1))) for i in range(5)]
    starts = free_slots(availability=_availability(), time_off=[], busy=busy, duration_minutes=30,
                        now=_utc(2026, 12, 7, 8))
    assert [s.date().isoformat() for s in starts] == ["2026-12-08", "2026-12-09", "2026-12-10"]


def test_days_off_are_skipped():
    starts = free_slots(availability=_availability(), time_off=[DateRange(date(2026, 12, 8), date(2026, 12, 8))],
                        busy=[], duration_minutes=30, now=_utc(2026, 12, 7, 8))
    assert [s.date().isoformat() for s in starts] == ["2026-12-07", "2026-12-09", "2026-12-10"]


def test_busy_times_are_skipped():
    busy = [Interval(_utc(2026, 12, 7, 9), _utc(2026, 12, 7, 9, 30))]
    starts = free_slots(availability=_availability(), time_off=[], busy=busy, duration_minutes=30,
                        now=_utc(2026, 12, 7, 8))
    assert starts[0].isoformat() == "2026-12-07T09:30:00+00:00"


def test_an_overlapping_busy_interval_blocks_the_slot():
    # 09:15–09:45 blocks the 09:00 and the 09:30 starts of a 30-minute slot.
    busy = [Interval(_utc(2026, 12, 7, 9, 15), _utc(2026, 12, 7, 9, 45))]
    starts = free_slots(availability=_availability(), time_off=[], busy=busy, duration_minutes=30,
                        now=_utc(2026, 12, 7, 8))
    assert starts[0].isoformat() == "2026-12-07T10:00:00+00:00"


def test_no_slot_in_the_horizon():
    starts = free_slots(availability=_availability(), time_off=[DateRange(date(2026, 12, 7), date(2027, 1, 31))],
                        busy=[], duration_minutes=30, now=_utc(2026, 12, 7, 8))
    assert starts == []


def test_a_range_shorter_than_the_duration_has_no_slots():
    starts = free_slots(availability=_availability(start_minute=17 * 60, end_minute=18 * 60), time_off=[], busy=[],
                        duration_minutes=90, now=_utc(2026, 12, 7, 8))
    assert starts == []


def test_fills_from_the_same_days_when_the_horizon_is_short():
    starts = free_slots(availability=_availability(end_minute=12 * 60), time_off=[], busy=[], duration_minutes=30,
                        now=_utc(2026, 12, 7, 8), horizon_days=2, want=3)
    # One per day first (Mon 09:00, Tue 09:00), then the next free time of Monday.
    assert [s.isoformat() for s in starts] == [
        "2026-12-07T09:00:00+00:00", "2026-12-07T09:30:00+00:00", "2026-12-08T09:00:00+00:00",
    ]


def test_the_expert_zone_decides_the_day():
    # 2026-12-09 20:00 UTC is already 2026-12-10 01:30 in Kolkata.
    starts = free_slots(
        availability=_availability(timezone="Asia/Kolkata"), time_off=[], busy=[], duration_minutes=30,
        now=_utc(2026, 12, 9, 20),
    )
    assert starts[0].isoformat() == "2026-12-10T03:30:00+00:00"   # 09:00 IST


def test_dst_spring_forward_skips_the_hours_that_do_not_exist():
    zone = ZoneInfo("America/New_York")
    # Sunday 2026-03-08: 02:00–03:00 does not exist.
    starts = free_slots(
        availability=Availability(weekdays=64, start_minute=60, end_minute=240, max_per_day=5,
                                  min_notice_minutes=0, timezone="America/New_York"),
        time_off=[], busy=[], duration_minutes=60, now=datetime(2026, 3, 8, 0, 0, tzinfo=zone),
        horizon_days=1, want=10,
    )
    local = [s.astimezone(zone) for s in starts]
    assert [m.strftime("%H:%M") for m in local] == ["01:00", "01:30", "03:00"]


def test_dst_fall_back_keeps_the_ambiguous_hours():
    zone = ZoneInfo("America/New_York")
    # Sunday 2026-11-01: 01:00–02:00 happens twice; both wall times are valid.
    starts = free_slots(
        availability=Availability(weekdays=64, start_minute=0, end_minute=180, max_per_day=5,
                                  min_notice_minutes=0, timezone="America/New_York"),
        time_off=[], busy=[], duration_minutes=60, now=datetime(2026, 11, 1, 0, 0, tzinfo=zone),
        horizon_days=1, want=10,
    )
    hours = [s.astimezone(zone).hour for s in starts]
    assert 1 in hours and 2 in hours
    assert len(starts) == 5   # 00:00, 00:30, 01:00, 01:30, 02:00 (a 60-min 02:30 would end past 03:00)


def test_kolkata_has_no_dst():
    starts = free_slots(
        availability=_availability(timezone="Asia/Kolkata"), time_off=[], busy=[], duration_minutes=30,
        now=_utc(2026, 12, 7, 8),
    )
    assert [s.astimezone(ZoneInfo("Asia/Kolkata")).utcoffset() for s in starts] == [timedelta(hours=5, minutes=30)] * 3


def test_a_naive_now_is_refused():
    with pytest.raises(ValueError):
        free_slots(availability=_availability(), time_off=[], busy=[], duration_minutes=30,
                   now=datetime(2026, 12, 7, 8))


def test_no_selected_weekday_has_no_slots():
    starts = free_slots(availability=_availability(weekdays=0), time_off=[], busy=[], duration_minutes=30,
                        now=_utc(2026, 12, 7, 8))
    assert starts == []
