"""Google Calendar for the expert's Calendar (G01): the OAuth flow, the busy
read (cache, filters, pagination, failure), the event write, and the
integration with free slots and bookings. Google is always faked."""
import threading
import uuid
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select

from wi_common.config import get_settings as get_common_settings
from wi_common.db.models import (
    Expert,
    ExpertChatMessage,
    ExpertConsultation,
    GoogleConnection,
    GoogleConnectionStatus,
)
from wi_common.db.session import db_manager
from wi_expert.config import get_settings
from wi_expert.expert_calendar import google, google_routes
from wi_expert.expert_calendar.slots import Interval
from wi_expert.expert_chats import consultation
from wi_expert.tests.support import client, live_db, requires_db, run  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_chats_api import _as, _world
from wi_expert.tests.test_expert_chats_consultation import _booked, _booked_chat, _consult, _slots  # noqa: F401
from wi_expert.tests.test_expert_chats_open import chats_on  # noqa: F401 - fixture
from wi_expert.tests.test_expert_chats_twin import _run_jobs  # noqa: F401 - fixture

CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar.events"
GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


@pytest.fixture(autouse=True)
def _google_calendar_flag(monkeypatch):
    """EXPERT_GOOGLE_CALENDAR_ENABLED on for this file (off by default)."""
    monkeypatch.setattr(get_settings().app, "expert_google_calendar_enabled", True)


@pytest.fixture
def google_on(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_calendar_enabled", True)
    monkeypatch.setattr(get_common_settings().feature_flags, "google_connectors_enabled", True)


def _connection(live_db, user, **fields):
    values = {
        "user_id": user.id,
        "google_subject_id": uuid.uuid4().hex,
        "google_email": "expert@example.com",
        "encrypted_refresh_token": "unused-in-tests",
        "granted_scopes": [CALENDAR_SCOPE],
        "status": GoogleConnectionStatus.ACTIVE,
    } | fields
    return live_db.add(GoogleConnection(**values))


def _expert_with_google(live_db, n: int = 1):
    user = live_db.user(name=f"Priya {n}", phone_number=f"+1555018{n:04d}", timezone="UTC")
    expert = live_db.add(Expert(user_id=user.id, market="IN", lifecycle="silver", first_name="Priya"))
    connection = _connection(live_db, user)
    live_db.sql("UPDATE experts SET calendar_google_connection_id = :cid WHERE id = :id",
                cid=connection.id, id=expert.id)
    return user, expert, connection


async def _status(expert_id: uuid.UUID):
    async with db_manager.session() as session:
        expert = await session.get(Expert, expert_id)
        return await google.status(session, expert)


async def _prefetch(expert_id: uuid.UUID, *, cache_only: bool = False, now: datetime | None = None):
    async with db_manager.session() as session:
        return await google.prefetch_busy(session, expert_id, now or datetime.now(UTC), cache_only=cache_only)


async def _create_event(consultation_id: uuid.UUID):
    await google.create_event_for_consultation(consultation_id)


async def _delete_event(consultation_id: uuid.UUID):
    await google.delete_event_for_consultation(consultation_id)


async def _invalidate(expert_id: uuid.UUID):
    await google.invalidate(expert_id)


# ---------------------------------------------------------------- OAuth flow

CONNECT = "/api/me/expert/calendar/google/connect"


@requires_db
def test_google_paths_are_404_while_the_calendar_flag_is_off(live_db, client):  # noqa: F811
    user, _expert, _connection_row = _expert_with_google(live_db)
    signed = _as(client, user)
    assert signed.get(CONNECT, follow_redirects=False).status_code == 404
    assert signed.get("/auth/expert-calendar/callback", params={"code": "c", "state": "s"}).status_code == 404


@requires_db
def test_google_paths_are_404_while_google_calendar_is_off(live_db, client, google_on, monkeypatch):  # noqa: F811
    user, _expert, _connection_row = _expert_with_google(live_db)
    monkeypatch.setattr(get_settings().app, "expert_google_calendar_enabled", False)
    signed = _as(client, user)
    assert signed.get(CONNECT, follow_redirects=False).status_code == 404
    assert signed.get("/auth/expert-calendar/callback", params={"code": "c", "state": "s"}).status_code == 404


@requires_db
def test_no_google_call_while_google_calendar_is_off(live_db, monkeypatch):  # noqa: F811
    _user, expert, _connection_row = _expert_with_google(live_db)
    monkeypatch.setattr(get_settings().app, "expert_google_calendar_enabled", False)
    monkeypatch.setattr(google, "_fetch_busy_sync", lambda *a: pytest.fail("Google was called"))
    busy = run(_prefetch(expert.id))
    assert (busy.connected, busy.intervals) == (False, [])


@requires_db
def test_the_connect_needs_an_expert(live_db, client, google_on):  # noqa: F811
    stranger = live_db.user(name="Not An Expert", phone_number="+15550189001")
    assert _as(client, stranger).get(CONNECT, follow_redirects=False).status_code == 404


@requires_db
def test_the_connect_starts_google_with_state_and_pkce(live_db, client, google_on):  # noqa: F811
    user, _expert, _connection_row = _expert_with_google(live_db)
    signed = _as(client, user)
    review = signed.get(CONNECT, follow_redirects=False)
    assert review.headers["location"] == "/experts/calendar/google/connect" and not review.cookies
    response = signed.get(CONNECT, params={"sources": "calendar"}, follow_redirects=False)
    assert response.status_code == 303
    target = urlparse(response.headers["location"])
    assert target.netloc == "accounts.google.com"
    query = parse_qs(target.query)
    assert query["state"] == [signed.cookies.get(google_routes.STATE_COOKIE)]
    assert "calendar.events" in query["scope"][0]
    assert query["redirect_uri"] == [get_settings().app.public_link("/auth/expert-calendar/callback")]
    assert signed.cookies.get(google_routes.VERIFIER_COOKIE)


@requires_db
def test_the_connect_comes_back_to_the_domain_the_gate_names(live_db, client, google_on, monkeypatch):  # noqa: F811
    # W-163: an expert on askwi.ai comes back to askwi.ai, where the flow's cookies are.
    monkeypatch.setattr(get_settings().app, "public_base_url", "https://beta.getwi.app")
    user, _expert, _connection_row = _expert_with_google(live_db)
    signed = _as(client, user)
    for named, expected in (("askwi.ai", "https://askwi.ai"), ("evil.example", "https://beta.getwi.app")):
        response = signed.get(CONNECT, params={"sources": "calendar"}, headers={"x-wi-public-host": named},
                              follow_redirects=False)
        query = parse_qs(urlparse(response.headers["location"]).query)
        assert query["redirect_uri"] == [expected + "/auth/expert-calendar/callback"], named


@requires_db
def test_the_callback_checks_state_cancel_session_and_expert(live_db, client, google_on, monkeypatch):  # noqa: F811
    user, expert, _connection_row = _expert_with_google(live_db)
    signed = _as(client, user)
    signed.cookies.set(google_routes.STATE_COOKIE, "expected", path=google_routes.CALLBACK_PATH)

    wrong = signed.get("/auth/expert-calendar/callback", params={"code": "c", "state": "other"},
                       follow_redirects=False)
    assert wrong.headers["location"] == "/experts/calendar?google=error"

    denied = signed.get("/auth/expert-calendar/callback",
                        params={"error": "access_denied", "state": "expected"}, follow_redirects=False)
    assert denied.headers["location"] == "/experts/calendar?google=cancelled"
    assert any(value.startswith(f'{google_routes.STATE_COOKIE}=""') for value in denied.headers.get_list("set-cookie"))

    complete = AsyncMock(return_value=(_connection_row, True))
    monkeypatch.setattr(google_routes.connections, "complete_connection", complete)
    # No session: Google's redirect lands on a user with an expired cookie.
    client.cookies.clear()
    client.cookies.set(google_routes.STATE_COOKIE, "expected", path=google_routes.CALLBACK_PATH)
    no_session = client.get("/auth/expert-calendar/callback", params={"code": "c", "state": "expected"},
                            follow_redirects=False)
    assert no_session.headers["location"] == "/experts/calendar?google=error"
    complete.assert_not_awaited()

    # Signed in but not an expert.
    stranger = live_db.user(name="Ana", phone_number="+15550180099")
    other = _as(client, stranger)
    other.cookies.set(google_routes.STATE_COOKIE, "expected", path=google_routes.CALLBACK_PATH)
    not_expert = other.get("/auth/expert-calendar/callback", params={"code": "c", "state": "expected"},
                           follow_redirects=False)
    assert not_expert.headers["location"] == "/experts/calendar?google=error"
    complete.assert_not_awaited()

    # A code Google refuses.
    signed = _as(client, user)
    signed.cookies.set(google_routes.STATE_COOKIE, "expected", path=google_routes.CALLBACK_PATH)
    complete.side_effect = ValueError("bad code")
    expired = signed.get("/auth/expert-calendar/callback", params={"code": "c", "state": "expected"},
                         follow_redirects=False)
    assert expired.headers["location"] == "/experts/calendar?google=error"
    assert any(value.startswith(f'{google_routes.STATE_COOKIE}=""') for value in expired.headers.get_list("set-cookie"))


@requires_db
def test_callback_does_not_claim_calendar_connected_when_permission_declined(live_db, client, google_on, monkeypatch):  # noqa: F811
    user, expert, connection = _expert_with_google(live_db)
    live_db.sql("UPDATE experts SET calendar_google_connection_id = NULL WHERE id = :id", id=expert.id)
    connection.granted_scopes = [GMAIL_SCOPE]
    monkeypatch.setattr(google_routes.connections, "complete_connection", AsyncMock(return_value=(connection, False)))
    signed = _as(client, user)
    signed.cookies.set(google_routes.STATE_COOKIE, "expected", path=google_routes.CALLBACK_PATH)
    response = signed.get("/auth/expert-calendar/callback", params={"code": "c", "state": "expected"}, follow_redirects=False)
    assert response.headers["location"] == "/experts/calendar?google=permission"
    assert live_db.get(Expert, expert.id).calendar_google_connection_id is None


@requires_db
def test_the_callback_links_the_connection_to_the_expert(live_db, client, google_on, monkeypatch):  # noqa: F811
    user, expert, connection = _expert_with_google(live_db)
    live_db.sql("UPDATE experts SET calendar_google_connection_id = NULL WHERE id = :id", id=expert.id)
    monkeypatch.setattr(google_routes.connections, "complete_connection", AsyncMock(return_value=(connection, True)))
    signed = _as(client, user)
    signed.cookies.set(google_routes.STATE_COOKIE, "expected", path=google_routes.CALLBACK_PATH)
    signed.cookies.set(google_routes.VERIFIER_COOKIE, "verifier", path=google_routes.CALLBACK_PATH)
    response = signed.get("/auth/expert-calendar/callback", params={"code": "c", "state": "expected"},
                          follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/experts/calendar?google=connected"
    assert live_db.get(Expert, expert.id).calendar_google_connection_id == connection.id
    assert any(value.startswith(f'{google_routes.STATE_COOKIE}=""') for value in response.headers.get_list("set-cookie"))


def test_connecting_calendar_keeps_the_connections_previous_scopes(live_db, monkeypatch):  # noqa: F811
    user = live_db.user(name="Priya", phone_number="+15550181001")
    existing = _connection(live_db, user, granted_scopes=[GMAIL_SCOPE])
    profile = SimpleNamespace(email=existing.google_email, email_verified=True, name="Priya",
                              picture=None, subject_id=existing.google_subject_id)
    monkeypatch.setattr(
        google_routes.connections.oauth_manager, "exchange_code_for_tokens",
        AsyncMock(return_value={"profile": profile, "refresh_token": "refresh-2", "scopes": [CALENDAR_SCOPE]}),
    )
    connection, is_new = run(google_routes.connections.complete_connection(
        "code", "https://testserver/auth/expert-calendar/callback", ["calendar"],
        onboarding_user_id=user.id, merge_scopes=True,
    ))
    assert is_new is False
    assert set(connection.granted_scopes) == {GMAIL_SCOPE, CALENDAR_SCOPE}


@requires_db
def test_disconnect_unlinks_calendar_and_keeps_the_google_connection(live_db, client, google_on):  # noqa: F811
    user, expert, connection = _expert_with_google(live_db)
    signed = _as(client, user)
    assert signed.get("/api/me/calendar").json()["google"]["connected"] is True
    assert signed.post("/api/me/calendar/google/disconnect").status_code == 204
    assert live_db.get(Expert, expert.id).calendar_google_connection_id is None
    assert live_db.get(GoogleConnection, connection.id).status == GoogleConnectionStatus.ACTIVE
    assert signed.get("/api/me/calendar").json()["google"] == {"connected": False, "email": None, "error": None}


# ---------------------------------------------------------------- status and busy read

@requires_db
def test_calendar_reports_the_account_and_its_last_error(live_db, google_on, fake_redis):  # noqa: F811
    _user, expert, connection = _expert_with_google(live_db)
    status = run(_status(expert.id))
    assert status.connected is True and status.email == connection.google_email and status.error is None

    fake_redis.values[google._error_key(expert.id)] = ("read_failed", None)
    assert run(_status(expert.id)).error == "read_failed"

    live_db.sql("UPDATE google_connections SET status = 'REAUTH_REQUIRED' WHERE id = :id", id=connection.id)
    revoked = run(_status(expert.id))
    assert revoked.connected is True and revoked.error == "reconnect"

    # Another user's connection is not this expert's: treated as not connected.
    other = live_db.user(name="Other", phone_number="+15550181002")
    foreign = _connection(live_db, other)
    live_db.sql("UPDATE experts SET calendar_google_connection_id = :cid WHERE id = :id",
                cid=foreign.id, id=expert.id)
    assert run(_status(expert.id)).connected is False


@requires_db
def test_busy_is_read_once_in_a_worker_thread_and_cached(live_db, monkeypatch):  # noqa: F811
    _user, expert, _connection_row = _expert_with_google(live_db)
    now = datetime.now(UTC)
    starts_at = (now + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
    calls: list[int] = []
    expected = [Interval(starts_at, starts_at + timedelta(minutes=30))]

    def fake_fetch(connection, moment, zone_name):
        calls.append(threading.get_ident())
        return expected

    monkeypatch.setattr(google, "_fetch_busy_sync", fake_fetch)
    first = run(_prefetch(expert.id, now=now))
    second = run(_prefetch(expert.id, now=now))
    assert first == second == google.Busy(connected=True, intervals=expected)
    assert len(calls) == 1
    assert calls[0] != threading.get_ident()   # the blocking Google read ran in a thread


@requires_db
def test_a_failed_read_keeps_offering_and_sets_the_error(live_db, monkeypatch, fake_redis):  # noqa: F811
    _user, expert, _connection_row = _expert_with_google(live_db)
    calls: list[int] = []

    def failing_fetch(connection, moment, zone_name):
        calls.append(1)
        raise RuntimeError("google is down")

    monkeypatch.setattr(google, "_fetch_busy_sync", failing_fetch)
    first = run(_prefetch(expert.id))
    assert first.connected is True and first.intervals == []
    assert fake_redis.values[google._error_key(expert.id)][0] == "read_failed"
    # The revalidation under the lock reads the cached empty result: no second Google call.
    again = run(_prefetch(expert.id, cache_only=True))
    assert again.intervals == [] and len(calls) == 1


@requires_db
def test_no_connection_means_no_google_call(live_db, monkeypatch):  # noqa: F811
    user = live_db.user(name="Priya", phone_number="+15550181003")
    expert = live_db.add(Expert(user_id=user.id, market="IN", lifecycle="silver", first_name="Priya"))
    calls: list[int] = []

    def fake_fetch(connection, moment, zone_name):
        calls.append(1)
        return []

    monkeypatch.setattr(google, "_fetch_busy_sync", fake_fetch)
    assert run(_prefetch(expert.id)) == google.Busy(connected=False, intervals=[])
    assert calls == []


def test_busy_events_are_filtered_the_way_calendar_needs():
    zone = google.zone_or_utc("Asia/Kolkata")
    day = date(2026, 12, 14)
    events = [
        {"start": {"dateTime": "2026-12-14T10:00:00+05:30"},
         "end": {"dateTime": "2026-12-14T10:30:00+05:30"}},
        {"status": "cancelled", "start": {"dateTime": "2026-12-14T11:00:00+05:30"},
         "end": {"dateTime": "2026-12-14T12:00:00+05:30"}},
        {"transparency": "transparent", "start": {"dateTime": "2026-12-14T11:00:00+05:30"},
         "end": {"dateTime": "2026-12-14T12:00:00+05:30"}},
        {"eventType": "workingLocation", "start": {"date": "2026-12-14"}, "end": {"date": "2026-12-15"}},
        {"eventType": "birthday", "start": {"date": "2026-12-14"}, "end": {"date": "2026-12-15"}},
        {"attendees": [{"self": True, "responseStatus": "declined"}],
         "start": {"dateTime": "2026-12-14T13:00:00+05:30"},
         "end": {"dateTime": "2026-12-14T14:00:00+05:30"}},
        {"eventType": "outOfOffice", "start": {"date": "2026-12-15"}, "end": {"date": "2026-12-16"}},
        {"start": {"dateTime": "2026-12-14T15:00:00+05:30"},
         "end": {"dateTime": "2026-12-14T16:00:00+05:30"}},
    ]
    intervals = google.busy_from_events(events, zone)
    assert [(item.starts_at.isoformat(), item.ends_at.isoformat()) for item in intervals] == [
        ("2026-12-14T10:00:00+05:30", "2026-12-14T10:30:00+05:30"),
        ("2026-12-14T15:00:00+05:30", "2026-12-14T16:00:00+05:30"),
        ("2026-12-15T00:00:00+05:30", "2026-12-16T00:00:00+05:30"),
    ]
    assert day.isoformat() == "2026-12-14"


def test_the_busy_read_follows_next_page_token(monkeypatch):
    pages = [
        {"items": [{"start": {"dateTime": "2026-12-14T10:00:00+00:00"},
                    "end": {"dateTime": "2026-12-14T10:30:00+00:00"}}],
         "nextPageToken": "page-2"},
        {"items": [{"start": {"dateTime": "2026-12-15T10:00:00+00:00"},
                    "end": {"dateTime": "2026-12-15T10:30:00+00:00"}}]},
    ]
    seen: list[dict] = []

    class _Request:
        def __init__(self, result):
            self.result = result

        def execute(self):
            return self.result

    class _Events:
        def list(self, **params):
            seen.append(params)
            return _Request(pages[len(seen) - 1])

    class _Service:
        def events(self):
            return _Events()

    connection = SimpleNamespace(id=uuid.uuid4(), encrypted_refresh_token="x", granted_scopes=[CALENDAR_SCOPE])
    monkeypatch.setattr(google.oauth_manager, "refresh_access_token_sync", lambda *a, **k: {"access_token": "t"})
    monkeypatch.setattr(google.oauth_manager, "build_service", lambda *a, **k: _Service())
    intervals = google._fetch_busy_sync(connection, datetime.now(UTC), "UTC")
    assert len(intervals) == 2
    assert seen[0]["calendarId"] == "primary" and seen[0]["singleEvents"] is True
    assert "pageToken" not in seen[0] and seen[1]["pageToken"] == "page-2"


# ---------------------------------------------------------------- slots and bookings

@requires_db
def test_finish_without_availability_skips_google_busy(live_db, client, chats_on, twin_jobs, google_on,  # noqa: F811
                                                       monkeypatch):
    world = _world(live_db, client, chats_on)
    live_db.sql("UPDATE users SET timezone = 'UTC'")
    connection = _connection(live_db, world.expert_user)
    live_db.sql("UPDATE experts SET calendar_google_connection_id = :cid WHERE id = :id",
                cid=connection.id, id=world.expert.id)
    fixed = consultation.next_slots(datetime.now(UTC), "UTC")
    blocked = datetime.fromisoformat(fixed[0]["starts_at"])
    monkeypatch.setattr(google, "_fetch_busy_sync",
                        lambda conn, now, zone: [Interval(blocked, blocked + timedelta(minutes=30))])
    assert _consult(client, world).status_code == 200
    _run_jobs(twin_jobs)
    options = _slots(live_db, world.chat_id).meta["options"]
    assert blocked.isoformat() not in {option["starts_at"] for option in options}
    assert len(options) == 3


@requires_db
def test_a_google_busy_slot_is_a_conflict_with_a_fresh_proposal(live_db, client, chats_on, twin_jobs,  # noqa: F811
                                                                google_on, monkeypatch):
    world, slots = _booked_chat(live_db, client, chats_on, twin_jobs)
    live_db.sql("UPDATE users SET timezone = 'UTC'")
    connection = _connection(live_db, world.expert_user)
    live_db.sql("UPDATE experts SET calendar_google_connection_id = :cid WHERE id = :id",
                cid=connection.id, id=world.expert.id)
    monkeypatch.setattr(google, "_fetch_busy_sync", lambda conn, now, zone: [])
    first = datetime.fromisoformat(slots.meta["options"][0]["starts_at"])
    run(_invalidate(world.expert.id))
    monkeypatch.setattr(google, "_fetch_busy_sync",
                        lambda conn, now, zone: [Interval(first, first + timedelta(minutes=30))])
    response = _booked(client, world, slots, "slot-1")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "slot_taken"
    renewal = live_db.scalars(
        select(ExpertChatMessage).where(
            ExpertChatMessage.chat_id == world.chat_id,
            ExpertChatMessage.kind == "slots",
        ).order_by(ExpertChatMessage.seq.desc())
    )[0]
    assert all(option["starts_at"] != first.isoformat() for option in renewal.meta["options"])


@requires_db
def test_booking_schedules_the_event_and_cancel_schedules_its_deletion(live_db, client, chats_on, twin_jobs,  # noqa: F811
                                                                       google_on, monkeypatch):
    world, slots = _booked_chat(live_db, client, chats_on, twin_jobs)
    connection = _connection(live_db, world.expert_user)
    live_db.sql("UPDATE experts SET calendar_google_connection_id = :cid WHERE id = :id",
                cid=connection.id, id=world.expert.id)
    monkeypatch.setattr(google, "_fetch_busy_sync", lambda conn, now, zone: [])
    from wi_common.db.models import ExpertBookingJob
    from wi_expert.expert_calendar import jobs
    kicked: list[int] = []
    monkeypatch.setattr(jobs, "kick", lambda: kicked.append(1))
    booked = _booked(client, world, slots)
    assert booked.status_code == 200
    consultation_id = uuid.UUID(booked.json()["booked"]["meta"]["consultation_id"])
    # The booking's steps are saved with it (a restart loses none) and started right away.
    kinds = {j.kind for j in live_db.scalars(select(ExpertBookingJob).where(
        ExpertBookingJob.consultation_id == consultation_id))}
    assert kinds == set(jobs.BOOKING) and kicked == [1]
    assert _as(client, world.expert_user).post(f"/api/me/consultations/{consultation_id}/cancel").status_code == 200
    kinds = {j.kind for j in live_db.scalars(select(ExpertBookingJob).where(
        ExpertBookingJob.consultation_id == consultation_id))}
    assert kinds == set(jobs.BOOKING) | set(jobs.CANCEL) and kicked == [1, 1]


def _consultation_row(live_db, expert, user, *, status="booked", event_id=None):
    starts_at = (datetime.now(UTC) + timedelta(days=2)).replace(hour=10, minute=0, second=0, microsecond=0)
    return live_db.add(ExpertConsultation(
        expert_id=expert.id, user_id=user.id, starts_at=starts_at,
        ends_at=starts_at + timedelta(minutes=30), duration_minutes=30,
        price_minor=9_000, currency="INR", status=status, simulated=True, google_event_id=event_id,
    ))


@requires_db
def test_a_booking_creates_the_event_and_saves_its_id(live_db, monkeypatch):  # noqa: F811
    user, expert, _connection_row = _expert_with_google(live_db)
    consumer = live_db.user(name="Rahul", phone_number="+15550181004")
    consultations = _consultation_row(live_db, expert, consumer)
    monkeypatch.setattr(google, "_insert_event_sync", lambda connection, body: google.CreatedEvent("event-1", None))
    run(_create_event(consultations.id))
    assert live_db.get(ExpertConsultation, consultations.id).google_event_id == "event-1"


@requires_db
def test_a_canceled_booking_never_creates_an_event(live_db, monkeypatch):  # noqa: F811
    user, expert, _connection_row = _expert_with_google(live_db)
    consumer = live_db.user(name="Rahul", phone_number="+15550181005")
    consultations = _consultation_row(live_db, expert, consumer, status="canceled")
    calls: list[int] = []
    monkeypatch.setattr(google, "_insert_event_sync", lambda connection, body: calls.append(1) or google.CreatedEvent("event-1", None))
    run(_create_event(consultations.id))
    assert calls == []
    assert live_db.get(ExpertConsultation, consultations.id).google_event_id is None


@requires_db
def test_an_event_created_right_after_the_cancel_is_deleted(live_db, monkeypatch):  # noqa: F811
    user, expert, _connection_row = _expert_with_google(live_db)
    consumer = live_db.user(name="Rahul", phone_number="+15550181006")
    consultations = _consultation_row(live_db, expert, consumer)
    deleted: list[str] = []

    def insert_then_cancel(connection, body):
        live_db.sql("UPDATE expert_consultations SET status = 'canceled', canceled_at = now(), "
                    "canceled_by = 'expert' WHERE id = :id", id=consultations.id)
        return google.CreatedEvent("event-2", MEET)

    monkeypatch.setattr(google, "_insert_event_sync", insert_then_cancel)
    monkeypatch.setattr(google, "_delete_event_sync", lambda connection, event_id: deleted.append(event_id) or True)
    run(_create_event(consultations.id))
    assert deleted == ["event-2"]
    assert live_db.get(ExpertConsultation, consultations.id).google_event_id is None


@requires_db
def test_canceling_deletes_the_event_and_clears_the_id(live_db, monkeypatch):  # noqa: F811
    user, expert, _connection_row = _expert_with_google(live_db)
    consumer = live_db.user(name="Rahul", phone_number="+15550181007")
    consultations = _consultation_row(live_db, expert, consumer, status="canceled", event_id="event-3")
    deleted: list[str] = []
    monkeypatch.setattr(google, "_delete_event_sync", lambda connection, event_id: deleted.append(event_id) or True)
    run(_delete_event(consultations.id))
    assert deleted == ["event-3"]
    assert live_db.get(ExpertConsultation, consultations.id).google_event_id is None


# ---------------------------------------------------------------- Google Meet (D37)

MEET = "https://meet.google.com/abc-defg-hij"


def test_the_event_asks_google_for_a_meet():
    consultation_id = uuid.uuid4()
    starts_at = datetime(2026, 12, 14, 10, tzinfo=UTC)
    row = SimpleNamespace(id=consultation_id, starts_at=starts_at, ends_at=starts_at + timedelta(minutes=30))
    body = google._event_body(row, "Rahul · Dog diet", "Wi consultation")
    request = body["conferenceData"]["createRequest"]
    assert request == {"requestId": str(consultation_id), "conferenceSolutionKey": {"type": "hangoutsMeet"}}


def test_the_meet_link_is_read_from_the_event_and_only_a_meet_url():
    assert google.meet_url_of({"hangoutLink": MEET}) == MEET
    video = {"conferenceData": {"entryPoints": [{"entryPointType": "phone", "uri": "tel:+1-555"},
                                                {"entryPointType": "video", "uri": MEET}]}}
    assert google.meet_url_of(video) == MEET
    assert google.meet_url_of({"hangoutLink": "https://evil.example.com/meet"}) is None
    assert google.meet_url_of({"hangoutLink": MEET + "x" * 300}) is None
    assert google.meet_url_of({}) is None


def test_the_insert_asks_for_conference_data_and_rereads_a_pending_meet(monkeypatch):
    calls: list[tuple[str, dict]] = []

    class _Request:
        def __init__(self, result):
            self.result = result

        def execute(self):
            return self.result

    class _Events:
        def insert(self, **params):
            calls.append(("insert", params))
            return _Request({"id": "event-9", "conferenceData": {"createRequest": {"status": {"statusCode": "pending"}}}})

        def get(self, **params):
            calls.append(("get", params))
            return _Request({"id": "event-9", "hangoutLink": MEET})

    class _Service:
        def events(self):
            return _Events()

    connection = SimpleNamespace(id=uuid.uuid4(), encrypted_refresh_token="x", granted_scopes=[CALENDAR_SCOPE])
    monkeypatch.setattr(google.oauth_manager, "refresh_access_token_sync", lambda *a, **k: {"access_token": "t"})
    monkeypatch.setattr(google.oauth_manager, "build_service", lambda *a, **k: _Service())
    created = google._insert_event_sync(connection, {"summary": "Wi consultation"})
    assert created == google.CreatedEvent("event-9", MEET)
    assert calls[0][1]["conferenceDataVersion"] == 1
    assert calls[1] == ("get", {"calendarId": "primary", "eventId": "event-9"})


@requires_db
def test_a_booking_gets_the_meet_link_saved_and_sent_in_the_chat(live_db, client, chats_on, twin_jobs,  # noqa: F811
                                                                 google_on, monkeypatch):
    world, slots = _booked_chat(live_db, client, chats_on, twin_jobs)
    connection = _connection(live_db, world.expert_user)
    live_db.sql("UPDATE experts SET calendar_google_connection_id = :cid WHERE id = :id",
                cid=connection.id, id=world.expert.id)
    monkeypatch.setattr(google, "_fetch_busy_sync", lambda conn, now, zone: [])
    from wi_expert.expert_calendar import jobs
    monkeypatch.setattr(jobs, "kick", lambda: None)
    monkeypatch.setattr(google, "_insert_event_sync", lambda conn, body: google.CreatedEvent("event-7", MEET))
    booked = _booked(client, world, slots)
    consultation_id = uuid.UUID(booked.json()["booked"]["meta"]["consultation_id"])
    notified = AsyncMock()
    monkeypatch.setattr(google.hooks, "notify_saved", notified)

    run(_create_event(consultation_id))

    row = live_db.get(ExpertConsultation, consultation_id)
    assert (row.google_event_id, row.meet_url) == ("event-7", MEET)
    message = live_db.scalars(
        select(ExpertChatMessage).where(ExpertChatMessage.chat_id == row.chat_id).order_by(ExpertChatMessage.seq.desc())
    )[0]
    assert (message.sender, message.kind) == ("system", "text")
    assert message.body == google.MEET_MESSAGE
    assert message.meta == {"consultation_id": str(consultation_id), "event": "meet"}
    notified.assert_awaited_once()
    # The link is handed out only inside the window (D41): move the consultation into it.
    now = datetime.now(UTC)
    live_db.sql("UPDATE expert_consultations SET starts_at = :s, ends_at = :e WHERE id = :id",
                s=now - timedelta(minutes=5), e=now + timedelta(minutes=25), id=consultation_id)
    detail = _as(client, world.expert_user).get(f"/api/me/consultations/{consultation_id}")
    body = detail.json()
    assert "meet_url" not in body
    assert body["join"]["state"] == "open" and body["join"]["meet_url"] == MEET
    # The user gets it from the endpoint, for the two sides of the chat.
    joined = _as(client, world.consumer).get(
        f"/api/chats/{world.chat}/consultations/{consultation_id}/join")
    assert joined.status_code == 200
    assert joined.json()["state"] == "open" and joined.json()["meet_url"] == MEET

    # A second run (a retry) never sends the link twice.
    run(_create_event(consultation_id))
    assert notified.await_count == 1


@requires_db
def test_no_meet_link_means_no_chat_message(live_db, monkeypatch):  # noqa: F811
    user, expert, _connection_row = _expert_with_google(live_db)
    consumer = live_db.user(name="Rahul", phone_number="+15550181008")
    consultations = _consultation_row(live_db, expert, consumer)
    notified = AsyncMock()
    monkeypatch.setattr(google.hooks, "notify_saved", notified)
    monkeypatch.setattr(google, "_insert_event_sync", lambda connection, body: google.CreatedEvent("event-8", None))
    run(_create_event(consultations.id))
    row = live_db.get(ExpertConsultation, consultations.id)
    assert (row.google_event_id, row.meet_url) == ("event-8", None)
    notified.assert_not_awaited()


@requires_db
def test_calendar_retry_without_event_access_keeps_the_old_grant(live_db, client, google_on, monkeypatch):  # noqa: F811
    user, expert, connection = _expert_with_google(live_db)
    profile = SimpleNamespace(email=connection.google_email, email_verified=True, name="Priya", picture=None,
                              subject_id=connection.google_subject_id)
    monkeypatch.setattr(
        google_routes.connections.oauth_manager, "exchange_code_for_tokens",
        AsyncMock(return_value={"profile": profile, "refresh_token": "replacement", "scopes": [GMAIL_SCOPE]}),
    )
    signed = _as(client, user)
    signed.cookies.set(google_routes.STATE_COOKIE, "expected", path=google_routes.CALLBACK_PATH)
    response = signed.get("/auth/expert-calendar/callback?code=code&state=expected", follow_redirects=False)
    assert response.headers["location"] == "/experts/calendar?google=permission"
    assert live_db.get(Expert, expert.id).calendar_google_connection_id == connection.id
    kept = live_db.get(GoogleConnection, connection.id)
    assert kept.granted_scopes == connection.granted_scopes
    assert kept.encrypted_refresh_token == connection.encrypted_refresh_token
