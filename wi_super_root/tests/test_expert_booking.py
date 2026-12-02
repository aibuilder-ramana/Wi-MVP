"""A Wi Expert call booked on wi-web-service: the WhatsApp confirmation and
the reminder 15 minutes before (demo/expert_booking.py), and the internal
endpoint that triggers them. The database, wi_nudges and Meta are faked."""
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from wi_common.db.models import ExpertRecommendation, User
from wi_super_root.demo import expert_booking as booking

NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)
SLOT = datetime(2026, 12, 3, 10, 30, tzinfo=UTC)


@pytest.fixture
def world(monkeypatch):
    user = User(id=uuid.uuid4(), phone_number="+919800000000")
    rec = ExpertRecommendation(token="tok", user_id=user.id, expert_id="priya-raman", question="q", reason="r",
                               expires_at=NOW + timedelta(hours=5))
    state = SimpleNamespace(rows={(ExpertRecommendation, "tok"): rec, (User, user.id): user}, texts=[], reminders=[],
                            enabled=True, reminder_result=True, zone=("Asia/Kolkata", "user"), user=user, rec=rec)

    class _Session:
        async def get(self, model, key):
            return state.rows.get((model, key))

    class _Ctx:
        async def __aenter__(self):
            return _Session()

        async def __aexit__(self, *exc):
            return False

    async def resolve(user_id, phone):
        return state.zone

    async def create_reminder_at(user_id, title, due, tz, source, now):
        state.reminders.append((user_id, title, due, tz, source))
        return state.reminder_result

    def send(to, text):
        state.texts.append((to, text))
        return "wamid.1"

    monkeypatch.setattr(booking, "db_manager", SimpleNamespace(session=lambda: _Ctx()))
    monkeypatch.setattr(booking, "resolve_timezone", resolve)
    monkeypatch.setattr(booking, "send_text_message", send)
    monkeypatch.setattr(booking.nudges_service, "create_reminder_at", create_reminder_at)
    monkeypatch.setattr(booking.nudges_service, "nudges_enabled_for", lambda phone: state.enabled)
    return state


async def test_a_booking_is_confirmed_on_whatsapp_with_a_reminder_15_minutes_before(world):
    result = await booking.booked("tok", SLOT, None, NOW)
    assert result == booking.Booked(sent=True, reminder=True, when="tomorrow at 4:00 PM IST")
    (user_id, title, due, tz, source), = world.reminders
    assert user_id == world.user.id and due == SLOT - timedelta(minutes=15) and tz == "Asia/Kolkata"
    assert title == "Call with Priya Raman (Startup fundraising advisor)" and source == "expert_booking"
    (to, text), = world.texts
    assert to == "+919800000000"
    assert "You're booked with Priya Raman" in text and "Tomorrow at 4:00 PM IST · 30-min call" in text
    assert "$59 paid (demo - nothing was charged)" in text and "15 minutes before" in text


async def test_without_reminders_the_confirmation_does_not_promise_one(world):
    world.enabled = False
    result = await booking.booked("tok", SLOT, None, NOW)
    assert result.reminder is False and world.reminders == []
    assert "remind" not in world.texts[0][1]


async def test_when_the_reminder_was_refused_the_confirmation_does_not_promise_one(world):
    world.reminder_result = False
    assert (await booking.booked("tok", SLOT, None, NOW)).reminder is False
    assert "remind" not in world.texts[0][1]


@pytest.mark.parametrize(("known", "browser", "expected"), [
    (None, "Europe/London", "Europe/London"),
    (None, "Not/AZone", "UTC"),
    (None, None, "UTC"),
    ("Asia/Kolkata", "Europe/London", "Asia/Kolkata"),
])
async def test_the_users_zone_wins_then_the_browsers_then_utc(world, known, browser, expected):
    world.zone = (known, "user" if known else "unknown")
    await booking.booked("tok", SLOT, browser, NOW)
    assert world.reminders[0][3] == expected


async def test_an_unknown_or_expired_link_books_nothing(world):
    with pytest.raises(booking.BookingNotFound):
        await booking.booked("other", SLOT, None, NOW)
    world.rec.expires_at = NOW - timedelta(seconds=1)
    with pytest.raises(booking.BookingNotFound):
        await booking.booked("tok", SLOT, None, NOW)
    assert world.texts == [] and world.reminders == []


async def test_a_failed_send_is_reported(world, monkeypatch):
    monkeypatch.setattr(booking, "send_text_message", lambda to, text: None)
    assert (await booking.booked("tok", SLOT, None, NOW)).sent is False


def test_the_internal_endpoint_needs_the_service_token_and_books(monkeypatch):
    from wi_common.security import service_auth
    from wi_super_root import internal_api

    seen = {}

    async def booked(token, slot, browser_tz):
        seen.update(token=token, slot=slot, tz=browser_tz)
        if token == "gone":
            raise booking.BookingNotFound(token)
        return booking.Booked(sent=True, reminder=True, when="tomorrow at 4:00 PM IST")

    monkeypatch.setattr(internal_api.expert_booking, "booked", booked)
    app = FastAPI()
    app.include_router(internal_api.router)
    client = TestClient(app)
    body = {"token": "tok", "slot_utc": "2026-12-03T10:30:00", "browser_tz": "Asia/Kolkata"}

    monkeypatch.setattr(service_auth, "service_token_ok", lambda presented: presented == "secret")
    assert client.post("/internal/expert-booked", json=body).status_code == 401
    assert seen == {}

    token = {"X-Service-Token": "secret"}
    response = client.post("/internal/expert-booked", json=body, headers=token)
    assert response.json() == {"sent": True, "reminder": True, "when": "tomorrow at 4:00 PM IST"}
    assert seen == {"token": "tok", "slot": SLOT, "tz": "Asia/Kolkata"}     # a zone-less time is UTC
    assert client.post("/internal/expert-booked", json={**body, "token": "gone"}, headers=token).status_code == 404
