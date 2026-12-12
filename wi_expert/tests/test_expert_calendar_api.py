"""The Calendar API (N05): availability, time off, the calendar, the
consultation page, seen/cancel, "Needs you" from the table and the Twin's
"To teach". Against the disposable Postgres."""
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select

from wi_common.db.models import (
    ExpertAvailability,
    ExpertChatMessage,
    ExpertConsultation,
    ExpertOffering,
    ExpertTimeOff,
    TwinExample,
    TwinLearned,
    TwinSource,
    TwinTestRun,
    User,
)
from wi_expert.config import get_settings
from wi_expert.expert_chats import events
from wi_expert.tests.support import client, live_db, requires_db  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_chats_api import _as, _extra_expert, _world
from wi_expert.tests.test_expert_chats_consultation import _booked, _booked_chat  # noqa: F401
from wi_expert.tests.test_expert_chats_open import chats_on  # noqa: F401 - fixture
from wi_expert.tests.test_expert_chats_twin import _run_jobs  # noqa: F401 - fixture


@pytest.fixture
def calendar_on(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_calendar_enabled", True)


@pytest.fixture
def training_on(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_twin_training_enabled", True)


def _availability(live_db, expert_id: uuid.UUID, **fields: Any) -> ExpertAvailability:
    values = {
        "weekdays": 31, "start_minute": 9 * 60, "end_minute": 18 * 60, "max_per_day": 5,
        "min_notice_minutes": 120, "timezone": "UTC",
    } | fields
    return live_db.add(ExpertAvailability(expert_id=expert_id, **values))


def _offering(live_db, expert_id: uuid.UUID, minutes: int = 30) -> ExpertOffering:
    return live_db.scalars(select(ExpertOffering).where(
        ExpertOffering.expert_id == expert_id, ExpertOffering.duration_minutes == minutes))[0]


def _consultation(live_db, world, starts_at: datetime, *, minutes: int = 30, status: str = "booked",
                  seen: datetime | None = None, chat_id: uuid.UUID | None = None) -> ExpertConsultation:
    offering = _offering(live_db, world.expert.id, minutes)
    return live_db.add(ExpertConsultation(
        expert_id=world.expert.id, user_id=world.consumer.id,
        chat_id=chat_id if chat_id is not None else world.chat_id,
        starts_at=starts_at, ends_at=starts_at + timedelta(minutes=minutes), duration_minutes=minutes,
        price_minor=offering.price_minor, currency=offering.currency, status=status, simulated=True,
        seen_by_expert_at=seen,
    ))


def _utc(days: int = 1, hour: int = 10) -> datetime:
    return (datetime.now(UTC) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)


@requires_db
def test_every_route_is_a_404_while_the_flag_is_off(live_db, client, chats_on):  # noqa: F811
    user = live_db.user(name="Ana", phone_number="+15550190001")
    signed = _as(client, user)
    for method, path in (
        ("get", "/api/me/availability"), ("put", "/api/me/availability"),
        ("post", "/api/me/time-off"), ("delete", f"/api/me/time-off/{uuid.uuid4()}"),
        ("get", "/api/me/calendar"), ("get", "/api/me/consultations"),
        ("get", f"/api/me/consultations/{uuid.uuid4()}"),
        ("post", f"/api/me/consultations/{uuid.uuid4()}/seen"),
        ("post", f"/api/me/consultations/{uuid.uuid4()}/cancel"),
        ("get", "/api/me/expert/twin/to-teach"),
        ("post", f"/api/me/expert/twin/to-teach/{uuid.uuid4()}/dismiss"),
    ):
        body = {"starts_on": "2026-12-10", "ends_on": "2026-12-11"} if path == "/api/me/time-off" else None
        response = getattr(signed, method)(path, **({"json": body} if body else {}))
        assert response.status_code == 404, (method, path)


@requires_db
def test_signed_out_is_refused_and_a_user_is_not_an_expert(live_db, client, calendar_on):  # noqa: F811
    assert client.get("/api/me/availability").status_code == 401
    user = live_db.user(name="Ana", phone_number="+15550190002")
    assert _as(client, user).get("/api/me/availability").json()["detail"] == {"code": "no_expert"}


@requires_db
def test_availability_is_saved_with_the_users_zone(live_db, client, chats_on, calendar_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    live_db.sql("UPDATE users SET timezone = 'Asia/Kolkata' WHERE id = :id", id=world.expert_user.id)
    signed = _as(client, world.expert_user)
    assert signed.get("/api/me/availability").json() == {"availability": None, "time_off": [], "timezone": "Asia/Kolkata"}
    body = {"weekdays": 31, "start_minute": 540, "end_minute": 1080, "max_per_day": 5,
            "min_notice_minutes": 720}
    saved = signed.put("/api/me/availability", json=body)
    assert saved.status_code == 200
    assert saved.json() == body | {"timezone": "Asia/Kolkata"}
    again = signed.get("/api/me/availability").json()
    assert again["availability"]["timezone"] == "Asia/Kolkata"
    # The same row is updated, not duplicated.
    body["max_per_day"] = 3
    assert signed.put("/api/me/availability", json=body).json()["max_per_day"] == 3
    assert len(live_db.scalars(select(ExpertAvailability))) == 1


@requires_db
def test_availability_takes_the_devices_zone_then_the_market(live_db, client, chats_on, calendar_on):  # noqa: F811
    # D40: an expert with no zone saved must not get UTC hours (their 9:00 UTC is 4:00 AM in New York).
    world = _world(live_db, client, chats_on)
    live_db.sql("UPDATE users SET timezone = NULL WHERE id = :id", id=world.expert_user.id)
    live_db.sql("UPDATE experts SET market = 'US' WHERE id = :id", id=world.expert.id)
    signed = _as(client, world.expert_user)
    assert signed.get("/api/me/availability").json()["timezone"] == "America/New_York"
    body = {"weekdays": 31, "start_minute": 540, "end_minute": 1080, "max_per_day": 5, "min_notice_minutes": 720}
    assert signed.put("/api/me/availability", json=body).json()["timezone"] == "America/New_York"
    device = signed.put("/api/me/availability", json=body | {"timezone": "America/Los_Angeles"})
    assert device.json()["timezone"] == "America/Los_Angeles"
    bad = signed.put("/api/me/availability", json=body | {"timezone": "Not/AZone"})
    assert bad.json()["timezone"] == "America/New_York"


@requires_db
@pytest.mark.parametrize("field,value", [
    ("start_minute", 545), ("end_minute", 1085), ("start_minute", 1080), ("min_notice_minutes", 60),
])
def test_availability_validation(live_db, client, chats_on, calendar_on, field, value):  # noqa: F811
    world = _world(live_db, client, chats_on)
    body = {"weekdays": 31, "start_minute": 540, "end_minute": 1080, "max_per_day": 5,
            "min_notice_minutes": 720}
    body[field] = value
    response = _as(client, world.expert_user).put("/api/me/availability", json=body)
    assert response.status_code == 422


@requires_db
def test_time_off_add_list_and_delete(live_db, client, chats_on, calendar_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    signed = _as(client, world.expert_user)
    added = signed.post("/api/me/time-off", json={"starts_on": "2026-12-24", "ends_on": "2027-01-02"})
    assert added.status_code == 201
    row_id = added.json()["id"]
    assert signed.get("/api/me/availability").json()["time_off"] == [
        {"id": row_id, "starts_on": "2026-12-24", "ends_on": "2027-01-02"},
    ]
    assert signed.delete(f"/api/me/time-off/{row_id}").status_code == 204
    assert signed.get("/api/me/availability").json()["time_off"] == []
    assert signed.delete(f"/api/me/time-off/{row_id}").status_code == 404
    # Another expert cannot delete it.
    other_user, _ = _extra_expert(live_db, 7)
    assert _as(client, other_user).delete(f"/api/me/time-off/{row_id}").status_code == 404


@requires_db
def test_the_calendar_returns_the_range_next_and_the_google_stub(live_db, client, chats_on, calendar_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    live_db.sql("UPDATE users SET timezone = 'UTC'")
    _availability(live_db, world.expert.id)
    first = _utc(1, 10)
    _consultation(live_db, world, first)
    _consultation(live_db, world, _utc(2, 15))
    canceled = _consultation(live_db, world, _utc(3, 10))
    live_db.sql("UPDATE expert_consultations SET status = 'canceled', canceled_at = now(), "
                "canceled_by = 'expert' WHERE id = :id", id=canceled.id)
    body = _as(client, world.expert_user).get(
        "/api/me/calendar", params={"from": first.date().isoformat(), "days": 7}).json()
    assert body["timezone"] == "UTC"
    assert body["google"] == {"connected": False, "email": None, "error": None}
    assert body["month"] is None
    assert body["availability"]["weekdays"] == 31
    assert body["next"]["id"] == str(_consultation_id(live_db, first))
    days = {day["date"]: day["consultations"] for day in body["days"]}
    assert first.date().isoformat() in days and len(days[first.date().isoformat()]) == 1
    assert all(c["status"] == "booked" for day in days.values() for c in day)
    assert canceled.id not in {c["id"] for day in days.values() for c in day}


def _consultation_id(live_db, starts_at: datetime) -> uuid.UUID:
    return live_db.scalars(select(ExpertConsultation).where(ExpertConsultation.starts_at == starts_at))[0].id


@requires_db
def test_past_consultations_are_paginated_and_include_canceled(live_db, client, chats_on, calendar_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    base = datetime.now(UTC) - timedelta(days=30)
    for index in range(21):
        _consultation(live_db, world, base + timedelta(days=index))
    canceled = _consultation(live_db, world, _utc(3, 10))
    live_db.sql("UPDATE expert_consultations SET status = 'canceled', canceled_at = now(), "
                "canceled_by = 'expert' WHERE id = :id", id=canceled.id)
    signed = _as(client, world.expert_user)
    first = signed.get("/api/me/consultations", params={"when": "past"}).json()
    assert len(first["consultations"]) == 20 and first["next_cursor"] is not None
    second = signed.get("/api/me/consultations", params={"when": "past", "cursor": first["next_cursor"]}).json()
    assert len(second["consultations"]) == 2 and second["next_cursor"] is None
    assert any(c["status"] == "canceled" for c in first["consultations"] + second["consultations"])
    assert signed.get("/api/me/consultations", params={"cursor": str(uuid.uuid4())}).status_code == 422


@requires_db
def test_the_consultation_page_seen_and_permissions(live_db, client, chats_on, calendar_on, fake_redis):  # noqa: F811
    world = _world(live_db, client, chats_on)
    future = _utc(1, 10)
    consultation = _consultation(live_db, world, future)
    signed = _as(client, world.expert_user)
    page = signed.get(f"/api/me/consultations/{consultation.id}")
    assert page.status_code == 200
    body = page.json()
    assert body["client_name"] and body["topic"] and body["price"] and body["stage"] == "before"
    assert body["seen_by_expert_at"] is None and body["simulated"] is True
    fake_redis.published.clear()
    assert signed.post(f"/api/me/consultations/{consultation.id}/seen").status_code == 204
    assert signed.post(f"/api/me/consultations/{consultation.id}/seen").status_code == 204
    assert live_db.get(ExpertConsultation, consultation.id).seen_by_expert_at is not None
    assert any(channel == events.channel(world.expert_user.id) and data.startswith("event: consultation_changed")
               for channel, data in fake_redis.published)
    # "Seen" stays the expert's business: the user does not get the event.
    assert not any(channel == events.channel(world.consumer.id) and data.startswith("event: consultation_changed")
                   for channel, data in fake_redis.published)
    # Another expert and a stranger do not see it.
    other_user, _ = _extra_expert(live_db, 8)
    assert _as(client, other_user).get(f"/api/me/consultations/{consultation.id}").status_code == 404
    stranger = live_db.user(name="Stranger", phone_number="+15550190003")
    assert _as(client, stranger).get(f"/api/me/consultations/{consultation.id}").json()["detail"] == {"code": "no_expert"}


@requires_db
def test_canceling_writes_the_line_and_is_idempotent(live_db, client, chats_on, calendar_on, fake_redis):  # noqa: F811
    world = _world(live_db, client, chats_on)
    consultation = _consultation(live_db, world, _utc(1, 10))
    signed = _as(client, world.expert_user)
    fake_redis.published.clear()
    response = signed.post(f"/api/me/consultations/{consultation.id}/cancel")
    assert response.status_code == 200
    assert response.json()["status"] == "canceled" and response.json()["canceled_by"] == "expert"
    assert signed.post(f"/api/me/consultations/{consultation.id}/cancel").status_code == 409
    line = live_db.scalars(select(ExpertChatMessage).where(
        ExpertChatMessage.chat_id == world.chat_id, ExpertChatMessage.kind == "system",
        ExpertChatMessage.meta["event"].astext == "consultation_canceled"))[0]
    assert line.body.startswith("The consultation on ") and line.body.endswith(" was canceled.")
    for recipient in (world.expert_user, world.consumer):
        assert any(channel == events.channel(recipient.id) and data.startswith("event: consultation_changed")
                   for channel, data in fake_redis.published)
    # A past consultation cannot be canceled.
    past = _consultation(live_db, world, datetime.now(UTC) - timedelta(days=1))
    assert signed.post(f"/api/me/consultations/{past.id}/cancel").status_code == 409


@requires_db
def test_booking_publishes_consultation_changed(live_db, client, chats_on, twin_jobs, calendar_on, fake_redis):  # noqa: F811
    world, slots = _booked_chat(live_db, client, chats_on, twin_jobs)
    fake_redis.published.clear()
    assert _booked(client, world, slots, "slot-1").status_code == 200
    for recipient in (world.expert_user, world.consumer):
        frames = [data for channel, data in fake_redis.published
                  if channel == events.channel(recipient.id) and data.startswith("event: consultation_changed")]
        assert len(frames) == 1
        payload = json.loads(frames[0].split("\n")[1][len("data: "):])
        assert payload["status"] == "booked" and payload["chat_id"] == world.chat


@requires_db
def test_needs_you_reads_the_table_with_starting_soon_first(live_db, client, chats_on, calendar_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    now = datetime.now(UTC)
    starting = _consultation(live_db, world, now + timedelta(minutes=5))
    unseen = _consultation(live_db, world, _utc(2, 10))
    rows = _as(client, world.expert_user).get("/api/chats").json()["chats"]
    row = next(item for item in rows if item["id"] == world.chat)
    assert row["needs_you_reason"] == "starting_soon" and row["consultation_id"] == str(starting.id)
    assert "today" not in _as(client, world.expert_user).get("/api/chats").json()
    # Mark the starting one seen and past: the unseen future one is the reason.
    live_db.sql("UPDATE expert_consultations SET seen_by_expert_at = now(), ends_at = now() - interval '1 minute', "
                "starts_at = now() - interval '31 minutes' WHERE id = :id", id=starting.id)
    rows = _as(client, world.expert_user).get("/api/chats").json()["chats"]
    row = next(item for item in rows if item["id"] == world.chat)
    assert row["needs_you_reason"] == "booking_unconfirmed" and row["consultation_id"] == str(unseen.id)


@requires_db
def test_to_teach_counts_and_dismisses(live_db, client, chats_on, calendar_on, training_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    user_message = live_db.scalars(select(ExpertChatMessage).where(
        ExpertChatMessage.chat_id == world.chat_id, ExpertChatMessage.sender == "user"))[0]
    twin_message = live_db.add(ExpertChatMessage(
        chat_id=world.chat_id, sender="twin", kind="text", body="I'm not sure.", status="done",
        meta={"cannot_answer": True},
    ))
    source = live_db.add(TwinSource(expert_id=world.expert.id, kind="link", role="own", status="review",
                                    title="Ear care notes"))
    live_db.add(TwinLearned(source_id=source.id, text="A point", status="pending", position=0))
    example = live_db.add(TwinExample(expert_id=world.expert.id, kind="approved", question="Is it urgent?",
                                      answer="Call today.", origin="train_pick", in_test_set=True))
    live_db.add(TwinTestRun(expert_id=world.expert.id, example_id=example.id, answer="Wait.",
                            verdict="drifted", status="done"))
    signed = _as(client, world.expert_user)
    body = signed.get("/api/me/expert/twin/to-teach").json()
    assert body["count"] >= 3
    kinds = [item["kind"] for item in body["items"]]
    assert kinds[0] == "question" and "source" in kinds and "changed" in kinds
    question = next(item for item in body["items"] if item["kind"] == "question")
    assert question["question"] == user_message.body and question["wrong_answer"] == twin_message.body
    assert question["chat_id"] == world.chat
    before = body["count"]
    assert signed.post(f"/api/me/expert/twin/to-teach/{twin_message.id}/dismiss").status_code == 204
    after = signed.get("/api/me/expert/twin/to-teach").json()
    assert after["count"] == before - 1
    assert all(item["id"] != str(twin_message.id) for item in after["items"])
    me = signed.get("/api/chats/me").json()
    assert me["twin"]["to_teach"] == after["count"]
    # Training off: the endpoint is a 404.
    get_settings().app.expert_twin_training_enabled = False
    assert signed.get("/api/me/expert/twin/to-teach").status_code == 404
