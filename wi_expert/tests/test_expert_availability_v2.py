"""The redesigned availability (per-day hours, gap, book-ahead, pause, one-off
openings), "Tell Wi" and the calendar alerts. Google and the model are fakes."""
import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from wi_common.db.models import (
    ExpertAvailability,
    ExpertCalendarAlert,
    ExpertCalendarWatch,
    ExpertConsultation,
    GoogleConnection,
    GoogleConnectionStatus,
)
from wi_expert.config import get_settings
from wi_expert.expert_calendar import alerts, google, interpret, loader
from wi_expert.expert_calendar.schemas import Settings
from wi_expert.expert_calendar.slots import Availability, DateRange, Interval, Opening, free_slots, is_open, plan_days
from wi_expert.tests.support import client, live_db, requires_db, run  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_calendar_api import _consultation, calendar_on  # noqa: F401 - fixture
from wi_expert.tests.test_expert_chats_api import _as, _world
from wi_expert.tests.test_expert_chats_open import chats_on  # noqa: F401 - fixture

MONDAY = datetime(2026, 12, 21, 8, 0, tzinfo=UTC)
EVENING = ((17 * 60, 21 * 60),)


def _v2(**fields) -> Availability:
    values = {"weekdays": 31, "start_minute": 1020, "end_minute": 1260, "max_per_day": None,
              "min_notice_minutes": 0, "timezone": "UTC", "windows": (EVENING,) * 5 + ((), ()), "gap_minutes": 10}
    return Availability(**values | fields)


def _at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


def _plan(availability, *, busy=(), booked=None, days=7, openings=(), time_off=(), duration=60, now=MONDAY):
    return plan_days(availability=availability, time_off=list(time_off), busy=list(busy), booked=booked,
                     duration_minutes=duration, now=now, days=days, openings=list(openings))


def test_starts_are_packed_call_plus_gap():
    assert [s.strftime("%H:%M") for s in _plan(_v2())[0].starts] == ["17:00", "18:15", "19:30"]


def test_each_day_has_its_own_ranges_and_weekends_are_off():
    windows = (((8 * 60, 9 * 60), (17 * 60, 18 * 60)), ((10 * 60, 11 * 60),), (), (), (), (), ())
    plans = _plan(_v2(windows=windows))
    assert [s.hour for s in plans[0].starts] == [8, 17]
    assert [s.hour for s in plans[1].starts] == [10]
    assert plans[2].reason == "off"


def test_a_busy_event_is_skipped_and_a_booked_call_keeps_the_gap():
    busy = _plan(_v2(), busy=[Interval(_at(21, 18), _at(21, 19))], booked=[])
    assert [s.strftime("%H:%M") for s in busy[0].starts] == ["17:00", "19:00"]
    call = Interval(_at(21, 18, 15), _at(21, 19, 15))
    around = _plan(_v2(), busy=[call], booked=[call])
    assert [s.strftime("%H:%M") for s in around[0].starts] == ["17:00", "19:30"]


def test_cap_pause_days_off_and_horizon():
    call = Interval(_at(21, 17), _at(21, 18))
    assert _plan(_v2(max_per_day=1), busy=[call], booked=[call])[0].reason == "full"
    assert {p.reason for p in _plan(_v2(paused=True), days=5)} == {"paused"}
    assert _plan(_v2(), time_off=[DateRange(date(2026, 12, 21), date(2026, 12, 21))])[0].reason == "away"
    starts = free_slots(availability=_v2(horizon_days=2), time_off=[], busy=[], duration_minutes=60,
                        now=MONDAY, horizon_days=2, want=20)
    assert {s.day for s in starts} == {21, 22}


def test_a_one_off_opening_adds_a_saturday():
    plans = _plan(_v2(), openings=[Opening(date(2026, 12, 26), 9 * 60, 12 * 60)])
    assert [s.strftime("%H:%M") for s in plans[5].starts] == ["09:00", "10:15"]


def test_is_open_accepts_a_time_off_the_grid_but_nothing_taken():
    base = {"availability": _v2(), "time_off": [], "duration_minutes": 60, "now": MONDAY}
    assert is_open(**base, busy=[], starts_at=_at(21, 17, 30))
    assert not is_open(**base, busy=[Interval(_at(21, 18), _at(21, 19))], starts_at=_at(21, 17, 30))
    assert not is_open(**base, busy=[], starts_at=_at(21, 20, 30))  # runs past the range
    assert not is_open(**base, busy=[], starts_at=_at(26, 17))      # Saturday


def test_the_clock_change_keeps_local_hours():
    # New York springs forward on 2027-03-14: 5 PM stays 5 PM local.
    availability = _v2(timezone="America/New_York", windows=(EVENING,) * 7)
    plans = _plan(availability, now=datetime(2027, 3, 13, 12, tzinfo=UTC), days=2)
    assert [p.starts[0].hour for p in plans] == [22, 21]


SETTINGS = Settings(windows=[[[1020, 1260]]] * 5 + [[], []], max_per_day=2, min_notice_minutes=240,
                    gap_minutes=10, horizon_days=14, timezone="UTC")


def _answer(**fields):
    return {"intent": "change_hours", "days": [], "max_per_day": None, "no_daily_limit": False, "gap_minutes": None,
            "min_notice_minutes": None, "horizon_days": None, "date_from": None, "date_to": None,
            "window_from": None, "window_to": None, "note": ""} | fields


def test_the_models_change_is_applied_and_checked():
    today = date(2026, 12, 21)
    changed = interpret.apply(_answer(days=[{"day": "Friday", "ranges": []}], max_per_day=30), SETTINGS, today)
    assert changed.settings.windows[4] == [] and changed.settings.max_per_day == 10
    assert interpret.apply(_answer(), SETTINGS, today).intent == "unclear"
    away = interpret.apply(_answer(intent="close_dates", date_from="2026-12-28", date_to="2027-01-03"),
                           SETTINGS, today)
    assert (away.date_from, away.date_to) == (date(2026, 12, 28), date(2027, 1, 3))
    past = interpret.apply(_answer(intent="close_dates", date_from="2020-01-01"), SETTINGS, today)
    assert past.intent == "unclear"
    none = interpret.apply(_answer(days=[{"day": d, "ranges": []} for d in interpret.DAY_NAMES]), SETTINGS, today)
    assert none.settings is None


# --- the API ----------------------------------------------------------------

@pytest.fixture
def v2_on(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_availability_v2", "*")
    monkeypatch.setattr(get_settings().app, "expert_google_calendar_enabled", True)


class FakeGoogle:
    def __init__(self) -> None:
        self.events: list[dict] = []
        self.gone: set[str] = set()

    async def list_events(self, connection, now):
        return list(self.events)

    async def get_event(self, connection, event_id):
        return None if event_id in self.gone else {"id": event_id, "status": "cancelled"}


@pytest.fixture
def gcal(monkeypatch):
    fake = FakeGoogle()

    async def busy(session, expert_id, now, *, cache_only=False):
        from zoneinfo import ZoneInfo
        return google.Busy(True, google.busy_from_events(fake.events, ZoneInfo("UTC")))

    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(google, "list_events", fake.list_events)
    monkeypatch.setattr(google, "get_event", fake.get_event)
    monkeypatch.setattr(google, "prefetch_busy", busy)
    monkeypatch.setattr(google, "invalidate", nothing)
    monkeypatch.setattr(google, "create_event_for_consultation", nothing)
    monkeypatch.setattr(google, "delete_event_for_consultation", nothing)
    return fake


def _event(event_id: str, start: datetime, end: datetime, **more) -> dict:
    return {"id": event_id, "status": "confirmed", "start": {"dateTime": start.isoformat()},
            "end": {"dateTime": end.isoformat()}} | more


def _connect(live_db, world) -> None:
    connection = live_db.add(GoogleConnection(
        user_id=world.expert_user.id, google_subject_id=str(uuid.uuid4()), google_email="e@example.com",
        encrypted_refresh_token="unused", status=GoogleConnectionStatus.ACTIVE,
        granted_scopes=[next(iter(google.CALENDAR_SCOPES))]))
    live_db.sql("UPDATE experts SET calendar_google_connection_id = :c WHERE id = :e",
                c=connection.id, e=world.expert.id)


def _future(days: int, hour: int) -> datetime:
    return (datetime.now(UTC) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)


@requires_db
def test_the_new_screen_is_a_404_until_the_expert_is_listed(live_db, client, chats_on, calendar_on, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    signed = _as(client, world.expert_user)
    assert signed.get("/api/me/availability/setup").status_code == 404
    monkeypatch.setattr(get_settings().app, "expert_availability_v2", world.expert_user.phone_number)
    assert signed.get("/api/me/availability/setup").status_code == 200


@requires_db
def test_save_preview_pause_and_openings(live_db, client, chats_on, calendar_on, v2_on, gcal):  # noqa: F811
    world = _world(live_db, client, chats_on)
    signed = _as(client, world.expert_user)
    first = signed.get("/api/me/availability/setup").json()
    assert first["saved"] is False and first["settings"]["max_per_day"] == 2

    body = first["settings"] | {"timezone": "UTC", "max_per_day": None, "min_notice_minutes": 60,
                                "windows": [[[540, 720]]] * 7}
    assert signed.put("/api/me/availability/setup", json=body).status_code == 200
    row = live_db.get(ExpertAvailability, world.expert.id)
    assert (row.weekdays, row.start_minute, row.end_minute, row.max_per_day) == (127, 540, 720, None)

    gcal.events = [_event("lunch", _future(2, 9), _future(2, 12), summary="Secret lunch")]
    preview = signed.post("/api/me/availability/preview", json={"settings": body})
    assert preview.status_code == 200 and "Secret lunch" not in preview.text
    days = preview.json()["days"]
    assert len(days) == 14 and days[2]["reason"] == "busy" and days[2]["busy"] and days[3]["slots"]

    assert signed.put("/api/me/availability/paused", json={"paused": True}).status_code == 204
    paused = signed.post("/api/me/availability/preview", json={"settings": body}).json()
    assert not any(day["slots"] for day in paused["days"])

    opening = signed.post("/api/me/openings", json={"on_date": str(_future(5, 0).date()),
                                                    "start_minute": 840, "end_minute": 900})
    assert opening.status_code == 201
    assert signed.delete(f"/api/me/openings/{opening.json()['id']}").status_code == 204
    bad = signed.put("/api/me/availability/setup", json=body | {"windows": [[]] * 7})
    assert bad.status_code == 422


@requires_db
def test_tell_wi_returns_a_proposal_and_saves_nothing(live_db, client, chats_on, calendar_on, v2_on, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    signed = _as(client, world.expert_user)
    seen = {}

    async def model(client_, system, prompt, max_tokens, response_format):
        seen["prompt"] = prompt
        import json
        return json.dumps(_answer(days=[{"day": "Saturday", "ranges": [{"from": "09:00", "to": "12:00"}]}]))

    monkeypatch.setattr(interpret, "acomplete", model)
    monkeypatch.setattr(interpret, "_client", lambda user_id: None)
    answer = signed.post("/api/me/availability/interpret",
                         json={"text": "add Saturday mornings", "settings": SETTINGS.model_dump()})
    assert answer.json()["settings"]["windows"][5] == [[540, 720]]
    assert "add Saturday mornings" in seen["prompt"] and world.expert_user.phone_number not in seen["prompt"]
    assert live_db.get(ExpertAvailability, world.expert.id) is None

    async def broken(*args, **kwargs):
        raise RuntimeError("no key")

    monkeypatch.setattr(interpret, "acomplete", broken)
    failed = signed.post("/api/me/availability/interpret", json={"text": "x", "settings": SETTINGS.model_dump()})
    assert failed.status_code == 503


@requires_db
def test_changes_in_google_raise_one_alert_each_and_can_be_resolved(live_db, client, chats_on, calendar_on, v2_on, gcal):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _connect(live_db, world)
    signed = _as(client, world.expert_user)
    start = _future(2, 10)
    end = start + timedelta(minutes=30)
    call = _consultation(live_db, world, start)
    live_db.sql("UPDATE expert_consultations SET google_event_id = 'wi1' WHERE id = :i", i=call.id)
    own = _event("wi1", start, end)
    gcal.events = [own]
    assert signed.get("/api/me/calendar-alerts").json()["alerts"] == []

    gcal.events = [own, _event("dentist", start, end)]
    found = signed.get("/api/me/calendar-alerts").json()["alerts"]
    assert [a["kind"] for a in found] == ["conflict"]
    assert run(alerts.reconcile(world.expert.id)) == 0  # the same change is not raised twice
    assert signed.post(f"/api/me/calendar-alerts/{found[0]['id']}/resolve", json={"action": "keep"}).status_code == 204
    assert signed.get("/api/me/calendar-alerts").json()["alerts"] == []  # dismissed stays dismissed

    gcal.events = [_event("wi1", start + timedelta(hours=1), end + timedelta(hours=1))]
    assert [a["kind"] for a in signed.get("/api/me/calendar-alerts").json()["alerts"]] == ["event_moved"]
    gcal.events = [own]  # moved back in Google: the alert goes away
    assert signed.get("/api/me/calendar-alerts").json()["alerts"] == []

    gcal.events = []
    deleted = signed.get("/api/me/calendar-alerts").json()["alerts"]
    assert [a["kind"] for a in deleted] == ["event_deleted"]
    done = signed.post(f"/api/me/calendar-alerts/{deleted[0]['id']}/resolve", json={"action": "cancel"})
    assert done.status_code == 204
    assert live_db.get(ExpertConsultation, call.id).status == "canceled"


@requires_db
def test_a_failed_google_read_raises_nothing(live_db, client, chats_on, calendar_on, v2_on, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _connect(live_db, world)
    call = _consultation(live_db, world, _future(2, 10))
    live_db.sql("UPDATE expert_consultations SET google_event_id = 'wi1' WHERE id = :i", i=call.id)

    async def down(connection, now):
        raise TimeoutError

    monkeypatch.setattr(google, "list_events", down)
    assert run(alerts.reconcile(world.expert.id)) == 0
    assert live_db.scalars(select(ExpertCalendarAlert)) == []


@requires_db
def test_the_push_is_checked_by_channel_and_token(live_db, client, chats_on, calendar_on, v2_on, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _connect(live_db, world)
    connection = live_db.scalars(select(GoogleConnection))[0]
    live_db.add(ExpertCalendarWatch(expert_id=world.expert.id, connection_id=connection.id, channel_id="ch1",
                                    token="right", expires_at=_future(5, 0)))
    ran = []
    monkeypatch.setattr(alerts, "_spawn", lambda job: (ran.append(1), job.close()))

    def push(channel, token):
        return client.post("/webhooks/expert-calendar", headers={
            "x-goog-channel-id": channel, "x-goog-channel-token": token, "x-goog-resource-state": "exists"})

    assert push("other", "right").json() == {"status": "ignored"}
    assert push("ch1", "wrong").status_code == 401
    assert push("ch1", "right").json() == {"status": "accepted"} and ran == [1]
    assert loader.MAX_HORIZON_DAYS == google.HORIZON_DAYS


# --- review fixes -------------------------------------------------------------

@pytest.mark.parametrize("now", [datetime(2027, 3, 13, 12, tzinfo=UTC), datetime(2026, 11, 1, 1, tzinfo=UTC)])
@pytest.mark.parametrize("windows", [((0, 6 * 60), (17 * 60, 24 * 60)), ((60, 4 * 60),)])
@pytest.mark.parametrize("packed", [True, False])
def test_every_offered_time_across_a_clock_change_can_be_booked(now, windows, packed):
    """New York: spring forward 2027-03-14, fall back 2026-11-01. Offering and
    checking must agree, or a client is offered a time the booking refuses."""
    day_windows = (windows,) * 7
    availability = _v2(timezone="America/New_York", gap_minutes=0,
                       windows=day_windows if packed else None, weekdays=127,
                       start_minute=windows[0][0], end_minute=windows[0][1])
    plans = _plan(availability, now=now, days=3, duration=60)
    starts = [s for p in plans for s in p.starts]
    assert starts
    for start in starts:
        assert is_open(availability=availability, time_off=[], busy=[], starts_at=start,
                       duration_minutes=60, now=now), start


def test_a_call_may_not_run_past_a_range_that_a_clock_change_shortened():
    # 01:00-03:30 on the spring-forward day is only 1h30 of real time: no 2-hour call fits.
    availability = _v2(timezone="America/New_York", windows=(((60, 210),),) * 7)
    plan = _plan(availability, now=datetime(2027, 3, 14, 4, tzinfo=UTC), days=1, duration=120)
    assert plan[0].starts == []


@requires_db
def test_a_booking_is_refused_when_the_calendar_cannot_be_read(live_db, client, chats_on, calendar_on, v2_on, monkeypatch):  # noqa: F811
    from wi_expert.expert_chats import router as chats_router
    world = _world(live_db, client, chats_on)
    _connect(live_db, world)

    async def unreadable(session, expert_id, now):
        raise google.CalendarUnreadable

    monkeypatch.setattr(google, "busy_for_booking", unreadable)
    signed = _as(client, world.consumer)
    picked = signed.post(f"/api/chats/{world.chat_id}/slots/{uuid.uuid4()}", json={"option_id": "slot-1"})
    assert picked.status_code == 503 and picked.json()["detail"]["code"] == "calendar_unavailable"
    assert live_db.scalars(select(ExpertConsultation)) == []
    assert chats_router  # the route reads the calendar itself, before the chat lock


@requires_db
def test_busy_for_booking_reuses_a_read_from_the_last_minute(live_db, client, chats_on, calendar_on, v2_on, monkeypatch, fake_redis):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _connect(live_db, world)
    reads = []

    def fetch(connection, now, zone):
        reads.append(now)
        return [Interval(_future(1, 9), _future(1, 10))]

    monkeypatch.setattr(google, "_fetch_busy_sync", fetch)
    from wi_common.db.session import db_manager

    async def ask(now):
        async with db_manager.session() as session:
            return await google.busy_for_booking(session, world.expert.id, now)

    now = datetime.now(UTC)
    assert len(run(ask(now))) == 1 and len(run(ask(now + timedelta(seconds=30)))) == 1
    assert len(reads) == 1                                   # the second used the fresh read
    run(ask(now + timedelta(seconds=90)))
    assert len(reads) == 2                                   # older than a minute: read again

    def broken(connection, now, zone):
        raise TimeoutError

    monkeypatch.setattr(google, "_fetch_busy_sync", broken)
    with pytest.raises(google.CalendarUnreadable):
        run(ask(now + timedelta(seconds=200)))


# --- second review ---------------------------------------------------------------

@requires_db
def test_a_booking_is_refused_when_google_and_redis_both_fail(live_db, client, chats_on, calendar_on, v2_on, monkeypatch):  # noqa: F811
    from wi_common.db.session import db_manager
    from wi_expert.expert_chats import events as chat_events
    world = _world(live_db, client, chats_on)
    _connect(live_db, world)

    class DownRedis:
        def __getattr__(self, name):
            async def fail(*args, **kwargs):
                raise ConnectionError("redis down")
            return fail

    def broken(connection, now, zone):
        raise TimeoutError

    monkeypatch.setattr(chat_events, "_redis", lambda: DownRedis())
    monkeypatch.setattr(google, "_fetch_busy_sync", broken)

    async def ask():
        async with db_manager.session() as session:
            return await google.busy_for_booking(session, world.expert.id, datetime.now(UTC))

    with pytest.raises(google.CalendarUnreadable):
        run(ask())


@requires_db
def test_revoked_google_access_refuses_bookings(live_db, client, chats_on, calendar_on, v2_on):  # noqa: F811
    from wi_common.db.session import db_manager
    world = _world(live_db, client, chats_on)
    _connect(live_db, world)
    live_db.sql("UPDATE google_connections SET status = 'REAUTH_REQUIRED'")

    async def ask():
        async with db_manager.session() as session:
            return await google.busy_for_booking(session, world.expert.id, datetime.now(UTC))

    with pytest.raises(google.CalendarUnreadable):
        run(ask())


@requires_db
def test_someone_elses_chat_is_refused_before_google_is_read(live_db, client, chats_on, calendar_on, v2_on, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    read = []

    async def spy(session, expert_id, now):
        read.append(expert_id)
        return []

    monkeypatch.setattr(google, "busy_for_booking", spy)
    stranger = live_db.user(name="Eve", phone_number="+15550190777")
    answer = _as(client, stranger).post(f"/api/chats/{world.chat_id}/slots/{uuid.uuid4()}", json={"option_id": "slot-1"})
    assert answer.status_code in (403, 404) and read == []


class _Events:
    """A fake events() API with Google's own rule: an id is taken for ever, even once deleted."""

    def __init__(self) -> None:
        self.store: dict[str, dict] = {}
        self.inserts = 0

    def insert(self, calendarId, body, conferenceDataVersion):
        import httplib2
        from googleapiclient.errors import HttpError

        def run():
            self.inserts += 1
            if body["id"] in self.store:
                raise HttpError(httplib2.Response({"status": 409}), b"duplicate")
            self.store[body["id"]] = body | {"status": "confirmed", "hangoutLink": "https://meet.google.com/a-b-c"}
            return self.store[body["id"]]
        return type("Call", (), {"execute": staticmethod(run)})()

    def get(self, calendarId, eventId):
        return type("Call", (), {"execute": staticmethod(lambda: self.store[eventId])})()

    def delete(self, calendarId, eventId):
        return type("Call", (), {"execute": staticmethod(lambda: self.store.pop(eventId, None))})()

    def patch(self, calendarId, eventId, body):
        def run():
            self.store[eventId] |= body
            return self.store[eventId]
        return type("Call", (), {"execute": staticmethod(run)})()


def test_two_creates_for_one_call_make_one_event_and_a_deleted_one_comes_back(monkeypatch):
    fake = _Events()
    monkeypatch.setattr(google.oauth_manager, "refresh_access_token_sync", lambda *a, **k: {"access_token": "t"})
    monkeypatch.setattr(google.oauth_manager, "build_service", lambda *a: type("S", (), {"events": lambda self: fake})())
    consultation_id = uuid.uuid4()
    body = {"id": google.event_id_for(consultation_id), "start": {"dateTime": "x"}, "end": {"dateTime": "y"}}
    connection = type("C", (), {"id": None, "encrypted_refresh_token": "", "granted_scopes": []})()
    first = google._insert_event_sync(connection, body)
    second = google._insert_event_sync(connection, body)
    assert first.event_id == second.event_id and len(fake.store) == 1 and fake.inserts == 2
    fake.store[body["id"]]["status"] = "cancelled"          # the expert deleted it
    again = google._insert_event_sync(connection, body)
    assert again.event_id == first.event_id and fake.store[body["id"]]["status"] == "confirmed"


# --- the client's calendar and the booking notices ------------------------------

from wi_common.db.models import ExpertBookingJob  # noqa: E402
from wi_expert.expert_calendar import booked, details, jobs  # noqa: E402


def test_the_header_is_short_or_absent():
    assert details.fits("dog diet after surgery") == "Dog diet after surgery"
    assert details.fits("one two three four five six seven") is None
    assert details.fits("NONE") is None and details.fits("") is None
    assert details.subject("Pedro Expert", "Dog diet") == "Pedro Expert · Dog diet"
    assert details.subject("Pedro Expert", None) == "Pedro Expert"


@requires_db
def test_the_title_is_written_once_per_call_and_stored(live_db, client, chats_on, calendar_on, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    first, second = _consultation(live_db, world, _future(3, 10)), _consultation(live_db, world, _future(4, 10))
    calls = []

    async def shorten(user_id, topic, question):
        calls.append(1)
        return "Puppy not eating after vaccine" if len(calls) == 1 else None

    monkeypatch.setattr(details, "_shorten", shorten)
    assert run(details.ensure_title(first.id)) == "Puppy not eating after vaccine"
    assert run(details.ensure_title(first.id)) == "Puppy not eating after vaccine" and len(calls) == 1
    assert run(details.ensure_title(second.id)) is None                       # its own call, not a shared cache
    assert live_db.get(ExpertConsultation, second.id).title == ""


@requires_db
def test_a_slow_model_gives_no_title(live_db, client, chats_on, calendar_on, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    call = _consultation(live_db, world, _future(3, 10))
    monkeypatch.setattr(details, "TITLE_TIMEOUT_SECONDS", 0.05)

    async def slow(*args):
        await __import__("asyncio").sleep(1)
        return "Too late"

    monkeypatch.setattr(details, "_shorten", slow)
    assert run(details.ensure_title(call.id)) is None


def test_the_model_title_must_fit():
    assert details.fits("A very long title that keeps on going past six words") is None


def _steps(consultation_id, kinds):
    from wi_common.db.session import db_manager

    async def add():
        async with db_manager.session() as session:
            await jobs.add(session, consultation_id, kinds)
    run(add())


def _due_now(live_db):
    live_db.sql("UPDATE expert_booking_jobs SET next_at = now() - interval '1 second' WHERE status = 'pending'")


def _job(live_db, kind):
    return live_db.scalars(select(ExpertBookingJob).where(ExpertBookingJob.kind == kind))[0]


@pytest.fixture
def two_calendars(live_db, client, chats_on, calendar_on, v2_on, monkeypatch):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _connect(live_db, world)
    live_db.add(GoogleConnection(
        user_id=world.consumer.id, google_subject_id=str(uuid.uuid4()), google_email="c@example.com",
        encrypted_refresh_token="unused", status=GoogleConnectionStatus.ACTIVE,
        granted_scopes=["https://www.googleapis.com/auth/calendar.events"]))
    calendars: dict[str, _Events] = {}
    monkeypatch.setattr(google.oauth_manager, "refresh_access_token_sync", lambda *a, **k: {"access_token": "t"})
    monkeypatch.setattr(google.oauth_manager, "build_service", lambda connection, *a: type(
        "S", (), {"events": lambda self: calendars.setdefault(connection.google_email, _Events())})())
    monkeypatch.setattr(details, "_shorten", lambda *a: _title())
    monkeypatch.setattr(jobs, "WAIT", timedelta(0))
    sent: list = []

    async def notify(messages):
        sent.extend(messages)
        return [True] * len(messages)

    monkeypatch.setattr(booked, "notify", notify)
    return world, calendars, sent


async def _title():
    return "Dog diet after surgery"


def _drain(live_db, rounds=6):
    for _ in range(rounds):
        _due_now(live_db)
        run(jobs.run_once())


@requires_db
def test_a_booking_lands_in_both_calendars_and_both_are_told_once(live_db, two_calendars):  # noqa: F811
    world, calendars, sent = two_calendars
    call = _consultation(live_db, world, _future(3, 10))
    _steps(call.id, jobs.BOOKING)
    _drain(live_db)

    expert_event = next(iter(calendars["e@example.com"].store.values()))
    client_event = next(iter(calendars["c@example.com"].store.values()))
    assert expert_event["source"]["title"] == "Wi" and client_event["source"]["title"] == "Wi"
    assert client_event["summary"] == f"{world.expert.first_name} {world.expert.last_name} · Dog diet after surgery"
    assert "Join: https://meet.google.com/" in client_event["description"]
    assert "Join: https://meet.google.com/" in expert_event["description"]
    row = live_db.get(ExpertConsultation, call.id)
    assert row.google_event_id == call.id.hex and row.client_google_event_id == call.id.hex + "c1"
    assert sorted(str(u) for u, _ in sent) == sorted([str(world.consumer.id), str(world.expert_user.id)])
    texts = {user: text for user, text in sent}
    assert "in your Google Calendar with the Meet link" in texts[world.consumer.id]
    assert "with a Meet link" in texts[world.expert_user.id]
    assert {j.status for j in live_db.scalars(select(ExpertBookingJob))} == {"done"}

    # A restart in the middle of making the event: the step runs again and Google's
    # "already exists" for the fixed id means still one event.
    live_db.sql("UPDATE expert_consultations SET google_event_id = NULL")
    live_db.sql("UPDATE expert_booking_jobs SET status = 'running', updated_at = now() - interval '1 hour' "
                "WHERE kind = 'expert_event'")
    _drain(live_db)
    assert len(sent) == 2
    assert len(calendars["e@example.com"].store) == 1 and len(calendars["c@example.com"].store) == 1
    assert live_db.get(ExpertConsultation, call.id).google_event_id == call.id.hex


@requires_db
def test_a_finished_notice_is_never_sent_again(live_db, two_calendars):  # noqa: F811
    world, calendars, sent = two_calendars
    call = _consultation(live_db, world, _future(3, 10))
    _steps(call.id, jobs.BOOKING)
    _drain(live_db)
    _steps(call.id, jobs.BOOKING)            # the booking's steps saved again: ignored
    _drain(live_db)
    assert len(sent) == 2


@requires_db
def test_a_failing_expert_calendar_holds_up_nothing_else(live_db, two_calendars, monkeypatch):  # noqa: F811
    world, calendars, sent = two_calendars
    call = _consultation(live_db, world, _future(3, 10))

    async def broken(consultation_id):
        raise TimeoutError

    monkeypatch.setattr(google, "create_event_for_consultation", broken)
    _steps(call.id, jobs.BOOKING)
    run(jobs.run_once())                 # first round: the expert event fails once
    run(jobs.run_once())                 # the rest go ahead without it
    run(jobs.run_once())
    run(jobs.run_once())
    assert _job(live_db, "client_event").status == "done"
    texts = {user: text for user, text in sent}
    assert "Connect Google Calendar in Wi Experts" in texts[world.expert_user.id]   # honest: no event
    assert _job(live_db, "expert_event").status == "pending" and _job(live_db, "expert_event").attempts == 1


@requires_db
def test_a_pending_meet_link_is_fetched_later_into_both_events(live_db, two_calendars, monkeypatch):  # noqa: F811
    world, calendars, sent = two_calendars
    call = _consultation(live_db, world, _future(3, 10))
    pending = {"on": True}
    original = _Events.insert

    def insert(self, calendarId, body, conferenceDataVersion):
        call_ = original(self, calendarId, body, conferenceDataVersion)
        run_ = call_.execute

        def execute():
            event = run_()
            if pending["on"]:
                event.pop("hangoutLink", None)
            return event
        return type("Call", (), {"execute": staticmethod(execute)})()

    monkeypatch.setattr(_Events, "insert", insert)
    _steps(call.id, jobs.BOOKING)
    _drain(live_db, rounds=3)
    assert _job(live_db, "meet_link").status == "pending"            # still waiting for Google
    for event in calendars["e@example.com"].store.values():  # noqa: B007
        event["hangoutLink"] = "https://meet.google.com/x-y-z"           # Google finished the room
    _drain(live_db, rounds=4)
    assert live_db.get(ExpertConsultation, call.id).meet_url == "https://meet.google.com/x-y-z"
    for fake in calendars.values():
        assert "https://meet.google.com/x-y-z" in next(iter(fake.store.values()))["description"]


@requires_db
def test_a_cancel_removes_both_events_and_forgets_them(live_db, two_calendars):  # noqa: F811
    world, calendars, sent = two_calendars
    call = _consultation(live_db, world, _future(3, 10))
    _steps(call.id, jobs.BOOKING)
    _drain(live_db)
    live_db.sql("UPDATE expert_consultations SET status = 'canceled', canceled_by = 'expert', canceled_at = now()")
    _steps(call.id, jobs.CANCEL)
    _drain(live_db)
    row = live_db.get(ExpertConsultation, call.id)
    assert row.google_event_id is None and row.client_google_event_id is None
    assert all(len(fake.store) == 0 for fake in calendars.values())


async def _none():
    return None


# --- third review: the P0s ------------------------------------------------------

@requires_db
def test_the_meet_link_waits_for_an_expert_event_that_succeeds_on_retry(live_db, two_calendars, monkeypatch):  # noqa: F811
    world, calendars, sent = two_calendars
    call = _consultation(live_db, world, _future(3, 10))
    real = google.create_event_for_consultation
    tries = {"n": 0}

    async def flaky(consultation_id):
        tries["n"] += 1
        if tries["n"] == 1:
            raise TimeoutError
        return await real(consultation_id)

    monkeypatch.setattr(google, "create_event_for_consultation", flaky)
    _steps(call.id, jobs.BOOKING)
    _drain(live_db)
    assert _job(live_db, "expert_event").status == "done"
    assert _job(live_db, "meet_link").status == "done" and _job(live_db, "meet_link").result == "linked"
    assert live_db.get(ExpertConsultation, call.id).meet_url


@requires_db
def test_an_event_made_during_a_cancel_is_removed_by_its_fixed_id(live_db, two_calendars, monkeypatch):  # noqa: F811
    world, calendars, sent = two_calendars
    call = _consultation(live_db, world, _future(3, 10))
    real_delete = google._delete_event_sync
    broken = {"on": True}

    def delete(connection, event_id):
        if broken["on"]:
            raise TimeoutError                  # the create's own clean-up fails
        return real_delete(connection, event_id)

    real_insert = google._insert_event_sync

    def insert_then_cancel(connection, body):
        made = real_insert(connection, body)
        live_db.sql("UPDATE expert_consultations SET status = 'canceled', canceled_by = 'expert', canceled_at = now()")
        return made

    monkeypatch.setattr(google, "_delete_event_sync", delete)
    monkeypatch.setattr(google, "_insert_event_sync", insert_then_cancel)
    _steps(call.id, ("expert_event",))
    _drain(live_db, rounds=1)
    assert len(calendars["e@example.com"].store) == 1                   # the orphan exists
    assert live_db.get(ExpertConsultation, call.id).google_event_id is None
    broken["on"] = False
    _steps(call.id, jobs.CANCEL)
    _drain(live_db)
    assert len(calendars["e@example.com"].store) == 0                   # removed by the fixed id


@requires_db
def test_a_notice_whose_send_was_interrupted_is_never_sent_again(live_db, two_calendars):  # noqa: F811
    world, calendars, sent = two_calendars
    call = _consultation(live_db, world, _future(3, 10))
    _steps(call.id, jobs.BOOKING)
    # A crash right after the send started: the mark is there, the job was left running.
    live_db.sql("UPDATE expert_booking_jobs SET result = 'sending', status = 'running', "
                "updated_at = now() - interval '1 hour' WHERE kind = 'notify_client'")
    _drain(live_db)
    assert [user for user, _ in sent] == [world.expert_user.id]
    assert _job(live_db, "notify_client").result == "unknown"


@requires_db
@pytest.mark.parametrize(("error", "resent"), [
    (__import__("httpx").ReadTimeout("no answer"), False),      # may have gone out: never twice
    (__import__("httpx").ConnectError("refused"), True),        # never reached: retried
])
def test_an_unclear_send_is_not_retried_and_an_unsent_one_is(live_db, two_calendars, monkeypatch, error, resent):  # noqa: F811
    world, calendars, sent = two_calendars
    call = _consultation(live_db, world, _future(3, 10))
    calls = []

    async def notify(messages):
        calls.append(messages[0][0])
        if len(calls) == 1:
            raise error
        return [True]

    monkeypatch.setattr(booked, "notify", notify)
    _steps(call.id, ("notify_client",))
    _drain(live_db)
    job = _job(live_db, "notify_client")
    if resent:
        assert len(calls) == 2 and job.result == "delivered"
    else:
        assert len(calls) == 1 and job.result == "unknown" and job.status == "done"


# --- fourth review: concurrency ------------------------------------------------

@requires_db
def test_two_workers_on_one_notice_send_it_once(live_db, two_calendars, monkeypatch):  # noqa: F811
    import asyncio as aio
    world, calendars, sent = two_calendars
    call = _consultation(live_db, world, _future(3, 10))
    _steps(call.id, ("notify_client",))

    async def slow(messages):
        await aio.sleep(0.2)
        sent.extend(messages)
        return [True]

    monkeypatch.setattr(booked, "notify", slow)

    async def both():
        return await aio.gather(jobs._run("notify_client", call.id), jobs._run("notify_client", call.id))

    outcomes = run(both())
    assert len(sent) == 1
    assert sorted(o.result for o in outcomes) == ["delivered", "unknown"]


@requires_db
def test_an_event_google_makes_after_the_cancel_is_removed_on_the_recheck(live_db, two_calendars):  # noqa: F811
    world, calendars, sent = two_calendars
    call = _consultation(live_db, world, _future(3, 10))
    live_db.sql("UPDATE expert_consultations SET status = 'canceled', canceled_by = 'expert', canceled_at = now()")
    _steps(call.id, ("delete_expert_event",))
    _drain(live_db, rounds=1)
    assert _job(live_db, "delete_expert_event").status == "pending"        # a recheck is due later
    # The create that timed out on our side lands at Google only now.
    calendars.setdefault("e@example.com", _Events()).store[call.id.hex] = {"id": call.id.hex, "status": "confirmed"}
    _drain(live_db, rounds=2)
    assert calendars["e@example.com"].store == {}
    assert _job(live_db, "delete_expert_event").status == "done"
