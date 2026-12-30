"""The simulated one-to-one consultation (wi_expert/expert_chats/consultation.py,
expert_profile.py, E08) against the disposable Postgres: the public profile
(nothing private), the consultation (Wi's pending bubble, fixed text, three slots
on business days in the P8 zone, signed by Wi and not a twin turn, works with the
twin paused or done), picking a slot (409 the second time), the `client_id` echo and the twin
answering a question that reopens a chat. `twin_jobs` (conftest) records the
background jobs; `_run_jobs` runs them.
"""
import json
import uuid
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from wi_common.db.models import Expert, ExpertChat, ExpertChatMessage, ExpertOffering, User
from wi_expert.expert_chats import consultation, events
from wi_expert.expert_chats.expert_profile import format_price
from wi_expert.tests.support import client, live_db, requires_db, run  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_chats_api import _as, _send, _world
from wi_expert.tests.test_expert_chats_open import QUESTION, _open, chats_on  # noqa: F401 - fixture
from wi_expert.tests.test_expert_chats_twin import _arrive, _chat, _messages, _quick_mock, _run_jobs  # noqa: F401 - fixtures


@pytest.fixture(autouse=True)
def _no_delay(monkeypatch):
    monkeypatch.setattr(consultation, "CONSULTATION_DELAY_SECONDS", 0)


def _consult(client, world, minutes=30, who=None):
    return _as(client, who or world.consumer).post(f"/api/chats/{world.chat}/consultation",
                                                    json={"duration_minutes": minutes})


def _slots(live_db, chat_id) -> ExpertChatMessage:  # noqa: F811
    [slots] = [m for m in _messages(live_db, chat_id) if m.kind == "slots"]
    return slots


def _booked(client, world, slots, option="slot-1", who=None):
    return _as(client, who or world.consumer).post(f"/api/chats/{world.chat}/slots/{slots.id}", json={"option_id": option})


def _booked_chat(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _world(live_db, client, chats_on)
    assert _consult(client, world).status_code == 200
    _run_jobs(twin_jobs)
    return world, _slots(live_db, world.chat_id)


# ---------------------------------------------------------------- pure helpers

def test_slots_are_the_next_three_business_days_at_10_15_and_17():
    # Wednesday 2026-12-09 12:00 UTC.
    options = consultation.next_slots(datetime(2026, 12, 9, 12, 0, tzinfo=UTC), "UTC")
    assert [o["starts_at"] for o in options] == ["2026-12-10T10:00:00+00:00", "2026-12-11T15:00:00+00:00",
                                                 "2026-12-14T17:00:00+00:00"]   # Thu, Fri, then Monday
    assert [o["id"] for o in options] == ["slot-1", "slot-2", "slot-3"]
    assert [o["label"] for o in options] == ["Thu 10 Dec, 10:00 AM", "Fri 11 Dec, 3:00 PM", "Mon 14 Dec, 5:00 PM"]


@pytest.mark.parametrize("now,first", [
    (datetime(2026, 12, 11, 9, 0, tzinfo=UTC), "2026-12-14"),   # Friday: Monday first
    (datetime(2026, 12, 12, 9, 0, tzinfo=UTC), "2026-12-14"),   # Saturday
    (datetime(2026, 12, 13, 23, 0, tzinfo=UTC), "2026-12-14"),  # Sunday
])
def test_weekends_are_skipped(now, first):
    options = consultation.next_slots(now, "UTC")
    assert options[0]["starts_at"].startswith(first)
    assert all(datetime.fromisoformat(o["starts_at"]).weekday() < 5 for o in options)  # noqa: PLR2004


def test_today_in_the_users_zone_decides_the_first_day():
    # 22:00 UTC on Friday is already Saturday in Kolkata (03:30): the first business day is Monday.
    options = consultation.next_slots(datetime(2026, 12, 11, 22, 0, tzinfo=UTC), "Asia/Kolkata")
    assert options[0]["starts_at"] == "2026-12-14T10:00:00+05:30"
    assert consultation.next_slots(datetime(2026, 12, 11, 22, 0, tzinfo=UTC), "UTC")[0]["starts_at"].startswith("2026-12-14")
    assert consultation.next_slots(datetime(2026, 12, 9, 22, 0, tzinfo=UTC), "Asia/Kolkata")[0]["starts_at"].startswith("2026-12-11")


def test_fixed_hours_are_the_experts_then_their_markets_then_the_users():
    assert consultation.hours_zone("America/Chicago", "US", "Asia/Kolkata") == "America/Chicago"
    assert consultation.hours_zone(None, "US", "Asia/Kolkata") == "America/New_York"
    assert consultation.hours_zone("Not/AZone", "IN", "America/New_York") == "Asia/Kolkata"
    assert consultation.hours_zone(None, "XX", "Asia/Kolkata") == "Asia/Kolkata"
    assert consultation.hours_zone(None, None, None) == "UTC"


def test_fixed_slots_can_be_labelled_in_another_zone():
    # Wednesday 2026-12-09 12:00 UTC; the expert's 10:00 in New York is 8:30 PM in Kolkata.
    options = consultation.next_slots(datetime(2026, 12, 9, 12, 0, tzinfo=UTC), "America/New_York", "Asia/Kolkata")
    assert options[0]["starts_at"] == "2026-12-10T10:00:00-05:00"
    assert options[0]["label"] == "Thu 10 Dec, 8:30 PM"


def test_the_zone_is_the_users_then_the_experts_then_utc():
    assert consultation.resolve_zone("Asia/Kolkata", "America/New_York") == "Asia/Kolkata"
    assert consultation.resolve_zone(None, "America/New_York") == "America/New_York"
    assert consultation.resolve_zone("Not/AZone", "America/New_York") == "America/New_York"
    assert consultation.resolve_zone("", "nonsense") == "UTC"
    assert consultation.resolve_zone(None, None) == "UTC"


@pytest.mark.parametrize("minor,currency,text", [
    (150000, "INR", "₹1,500"), (4000, "USD", "$40"), (4050, "USD", "$40.50"), (15000000, "INR", "₹1,50,000"),
    (99900, "INR", "₹999"), (123456700, "USD", "$1,234,567"),
])
def test_prices_are_formatted_with_their_currency(minor, currency, text):
    assert format_price(minor, currency) == text


# ---------------------------------------------------------------- GET /expert

@requires_db
def test_the_expert_profile_is_public_and_has_nothing_private(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    live_db.sql("UPDATE experts SET email = 'secret@example.com', google_sub = 'google-secret', "
                "verified_name = 'Verified Name', "
                "profile = CAST(:p AS jsonb) WHERE id = :id", id=world.expert.id,
                p=json.dumps({"headline": "Dog walker and vet", "about": "I love dogs " * 5, "city": "Austin",
                              "years_experience": 8, "expertise": ["dogs"]}))
    response = _as(client, world.consumer).get(f"/api/chats/{world.chat}/expert")
    assert response.status_code == 200
    body = response.json()
    assert (body["first_name"], body["headline"], body["city"], body["years_experience"]) == (
        world.expert.first_name, "Dog walker and vet", "Austin", 8)
    assert body["about"].startswith("I love dogs") and body["avatar"]["initials"]
    # Only what Wi backs; the vet licence is not verified, so it is left out. No per-expertise badge.
    assert body["expertises"] == [{"id": "dog_walker", "name": body["expertises"][0]["name"]}]
    assert [(o["duration_minutes"], o["currency"]) for o in body["offerings"]] == [(30, "USD"), (60, "USD")]
    assert all(o["price"].startswith("$") and o["price_minor"] > 0 for o in body["offerings"])
    dump = response.text
    for private in ("secret@example.com", "google-secret", "Verified Name", str(world.expert_user.phone_number),
                    str(world.expert.id), str(world.expert.user_id)):
        assert private not in dump
    assert set(body) == {"slug", "first_name", "name", "headline", "city", "years_experience", "about", "avatar",
                         "verified", "expertises", "offerings"}


@requires_db
def test_only_the_user_of_the_chat_sees_the_profile(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    expert = _as(client, world.expert_user).get(f"/api/chats/{world.chat}/expert")
    assert expert.status_code == 403 and expert.json()["detail"] == {"code": "not_the_user"}
    stranger = _as(client, live_db.user(name="Stranger", phone_number="+15550190077"))
    for response in (stranger.get(f"/api/chats/{world.chat}/expert"), stranger.get("/api/chats/wi/expert"),
                     stranger.get(f"/api/chats/{uuid.uuid4()}/expert")):
        assert response.status_code == 404 and response.json()["detail"] == {"code": "chat_not_found"}
    client.cookies.clear()
    assert client.get(f"/api/chats/{world.chat}/expert").status_code == 401


@requires_db
def test_the_profile_shows_only_expertises_wi_backs(live_db, client, chats_on):  # noqa: F811
    from wi_common.db.models import ExpertCredential, ExpertExpertise
    world = _world(live_db, client, chats_on)
    # The seeded vet expertise needs a US licence (test taxonomy): confirmed, no credential yet.
    vet = live_db.scalars(select(ExpertExpertise).where(ExpertExpertise.expertise_id == "veterinarian"))[0]
    get = lambda: [e["id"] for e in _as(client, world.consumer).get(f"/api/chats/{world.chat}/expert").json()["expertises"]]  # noqa: E731
    assert get() == ["dog_walker"]                       # the licence is not verified: Wi does not back it
    credential = live_db.add(ExpertCredential(expert_expertise_id=vet.id, register="State veterinary board",
                                              registration_number="123", status="pending"))
    assert get() == ["dog_walker"]                       # pending is not verified either
    live_db.sql("UPDATE expert_credentials SET status = 'verified' WHERE id = :id", id=credential.id)
    assert sorted(get()) == ["dog_walker", "veterinarian"]
    live_db.sql("UPDATE expert_expertises SET status = 'not_me' WHERE id = :id", id=vet.id)
    assert get() == ["dog_walker"]                       # unconfirmed: never shown


@requires_db
@pytest.mark.parametrize("lifecycle,verified", [("onboarding", False), ("registered", False), ("silver", True), ("gold", True)])
def test_the_profile_is_verified_when_the_expert_is_silver_or_gold(live_db, client, chats_on, lifecycle, verified):  # noqa: F811
    world = _world(live_db, client, chats_on)
    live_db.sql("UPDATE experts SET lifecycle = :l WHERE id = :id", l=lifecycle, id=world.expert.id)
    body = _as(client, world.consumer).get(f"/api/chats/{world.chat}/expert").json()
    assert body["verified"] is verified
    assert all(set(e) == {"id", "name"} for e in body["expertises"])   # no badge per expertise


@requires_db
def test_an_expert_without_consultations_has_an_empty_list(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    live_db.sql("DELETE FROM expert_offerings WHERE expert_id = :id", id=world.expert.id)
    assert _as(client, world.consumer).get(f"/api/chats/{world.chat}/expert").json()["offerings"] == []


# ---------------------------------------------------------------- POST /consultation

def _wi(live_db, chat_id):
    """The booking's bubbles: Wi's (`sender="system"`), not system lines."""
    return [m for m in _messages(live_db, chat_id) if m.sender == "system" and m.kind != "system"]


@requires_db
def test_the_consultation_shows_a_spinner_then_the_fixed_text_then_the_slots(live_db, client, chats_on, twin_jobs, fake_redis):  # noqa: F811
    world = _world(live_db, client, chats_on)
    response = _consult(client, world, 60)
    assert response.status_code == 200
    bubble = response.json()["message"]
    assert (bubble["sender"], bubble["status"], bubble["body"], bubble["kind"]) == ("system", "pending", "", "text")
    [job] = twin_jobs
    assert job[0] == world.chat_id
    chat = _chat(live_db, world.chat_id)
    last_before = chat.last_message_at

    _run_jobs(twin_jobs)
    text, slots = _wi(live_db, world.chat_id)
    assert text.id == uuid.UUID(bubble["id"]) and text.status == "done"
    assert text.body == "Great — let me find a time for our 60-minute consultation."
    assert (slots.kind, slots.status, slots.seq > text.seq) == ("slots", "done", True)
    assert text.created_at < slots.created_at
    assert slots.meta["duration"] == 60 and slots.meta["picked"] is None and slots.meta["timezone"] == "UTC"
    options = slots.meta["options"]
    assert [o["starts_at"][11:16] for o in options] == ["10:00", "15:00", "17:00"]
    days = [datetime.fromisoformat(o["starts_at"]) for o in options]
    assert days == sorted(days) and all(d.weekday() < 5 for d in days) and days[0] > datetime.now(UTC)  # noqa: PLR2004
    chat = _chat(live_db, world.chat_id)
    assert chat.last_message_at == slots.created_at > last_before
    # Not a twin turn: the counters and the stop rules did not move.
    assert (chat.twin_turns, chat.twin_stop_at, chat.twin_extended, chat.one_to_one_offered_at) == (0, 10, False, None)

    # Both sides got: the spinner, the finished text, the slots message.
    for who in (world.consumer, world.expert_user):
        seen = []
        for channel, data in fake_redis.published:
            if channel == events.channel(who.id) and data.startswith("event: message"):
                payload = json.loads(data.split("\n")[1][len("data: "):])["message"]
                if payload["sender"] == "system" and payload["kind"] != "system":
                    seen.append((payload["kind"], payload["status"]))
        assert seen == [("text", "pending"), ("text", "done"), ("slots", "done")]
    # It reads back as part of the thread.
    detail = _as(client, world.consumer).get(f"/api/chats/{world.chat}").json()
    assert [(m["sender"], m["kind"]) for m in detail["messages"]][-2:] == [("system", "text"), ("system", "slots")]
    assert detail["twin"]["turns"] == 0


@requires_db
def test_the_consultation_validates_the_offering(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _world(live_db, client, chats_on)
    for minutes in (45, 0, -30):
        response = _consult(client, world, minutes)
        assert response.status_code == 422
        assert response.json()["detail"] == {"code": "invalid_offering", "field": "duration_minutes"}
    for body in ({}, {"duration_minutes": "x"}, {"duration_minutes": 30, "extra": 1}):
        assert _as(client, world.consumer).post(f"/api/chats/{world.chat}/consultation", json=body).status_code == 422
    # Another expert's duration is not this expert's.
    live_db.sql("DELETE FROM expert_offerings WHERE expert_id = :id AND duration_minutes = 60", id=world.expert.id)
    assert _consult(client, world, 60).status_code == 422
    assert not twin_jobs
    assert _wi(live_db, world.chat_id) == []


@requires_db
def test_only_the_user_starts_a_consultation(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _world(live_db, client, chats_on)
    response = _consult(client, world, 30, who=world.expert_user)
    assert response.status_code == 403 and response.json()["detail"] == {"code": "not_the_user"}
    stranger = live_db.user(name="Stranger", phone_number="+15550190078")
    response = _consult(client, world, 30, who=stranger)
    assert response.status_code == 404 and response.json()["detail"] == {"code": "chat_not_found"}
    client.cookies.clear()
    assert client.post(f"/api/chats/{world.chat}/consultation", json={"duration_minutes": 30}).status_code == 401
    assert not twin_jobs


@requires_db
@pytest.mark.parametrize("how", ["chat_switch", "global", "finished"])
def test_it_works_with_the_twin_paused_or_done(live_db, client, chats_on, twin_jobs, how):  # noqa: F811
    world = _world(live_db, client, chats_on)
    if how == "chat_switch":
        live_db.sql("UPDATE expert_chats SET twin_enabled = false WHERE id = :id", id=world.chat_id)
    elif how == "global":
        _as(client, world.expert_user).post("/api/chats/twin", json={"enabled": False})
    else:
        live_db.sql("UPDATE expert_chats SET twin_turns = twin_stop_at WHERE id = :id", id=world.chat_id)
    twin_jobs.clear()
    assert _consult(client, world).status_code == 200
    _run_jobs(twin_jobs)
    assert _slots(live_db, world.chat_id).status == "done"
    assert _chat(live_db, world.chat_id).twin_turns == (10 if how == "finished" else 0)


@requires_db
def test_the_zone_comes_from_the_user_then_the_expert(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _world(live_db, client, chats_on)
    live_db.sql("UPDATE users SET timezone = 'America/New_York' WHERE id = :id", id=world.expert_user.id)
    live_db.sql("UPDATE users SET timezone = 'Not/AZone' WHERE id = :id", id=world.consumer.id)
    assert _consult(client, world).status_code == 200
    _run_jobs(twin_jobs)
    assert _slots(live_db, world.chat_id).meta["timezone"] == "America/New_York"   # the user's is invalid
    live_db.sql("DELETE FROM expert_chat_messages WHERE kind = 'slots'")
    live_db.sql("UPDATE users SET timezone = 'Asia/Kolkata' WHERE id = :id", id=world.consumer.id)
    assert _consult(client, world).status_code == 200
    _run_jobs(twin_jobs)
    slots = _slots(live_db, world.chat_id)
    assert slots.meta["timezone"] == "Asia/Kolkata"
    # The times are the expert's (10:00, 15:00, 17:00 in New York), labelled in the user's zone (Kolkata).
    for option, hour in zip(slots.meta["options"], (10, 15, 17), strict=True):
        start = datetime.fromisoformat(option["starts_at"]).astimezone(ZoneInfo("America/New_York"))
        assert (start.hour, start.minute) == (hour, 0)
        assert option["label"] == consultation.slot_label(start.astimezone(ZoneInfo("Asia/Kolkata")))


@requires_db
def test_an_expert_without_a_zone_gets_their_markets_hours(live_db, client, chats_on, twin_jobs):  # noqa: F811
    # D7: a user in India and an expert in the US with no zone saved. The fixed times are 10:00/15:00/17:00
    # in the US (Eastern), never the user's 10:00 (the expert's middle of the night).
    world = _world(live_db, client, chats_on)
    live_db.sql("UPDATE users SET timezone = NULL WHERE id = :id", id=world.expert_user.id)
    live_db.sql("UPDATE experts SET market = 'US' WHERE id = :id", id=world.expert.id)
    live_db.sql("UPDATE users SET timezone = 'Asia/Kolkata' WHERE id = :id", id=world.consumer.id)
    assert _consult(client, world).status_code == 200
    _run_jobs(twin_jobs)
    starts = [datetime.fromisoformat(o["starts_at"]).astimezone(ZoneInfo("America/New_York"))
              for o in _slots(live_db, world.chat_id).meta["options"]]
    assert [(s.hour, s.minute) for s in starts] == [(10, 0), (15, 0), (17, 0)]


@requires_db
def test_a_spinner_that_failed_before_the_text_stays_failed(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _world(live_db, client, chats_on)
    assert _consult(client, world).status_code == 200
    live_db.sql("UPDATE expert_chat_messages SET status = 'failed', body = 'Sorry' WHERE status = 'pending'")
    _run_jobs(twin_jobs)
    assert [m.kind for m in _wi(live_db, world.chat_id)] == ["text"]


# ---------------------------------------------------------------- POST /slots/{id}

@requires_db
def test_picking_a_slot_books_the_simulated_consultation(live_db, client, chats_on, twin_jobs, fake_redis):  # noqa: F811
    world, slots = _booked_chat(live_db, client, chats_on, twin_jobs)
    last_before = _chat(live_db, world.chat_id).last_message_at
    fake_redis.published.clear()
    option = slots.meta["options"][1]
    response = _booked(client, world, slots, "slot-2")
    assert response.status_code == 200
    body = response.json()
    assert body["slots"]["id"] == str(slots.id) and body["slots"]["meta"]["picked"] == "slot-2"
    line = body["booked"]
    assert line["sender"] == "system" and line["kind"] == "system" and line["mine"] is False
    assert line["body"] == f"Consultation booked: {option['label']} (simulated — nothing is charged)."
    assert line["meta"] == {"event": "booked", "option_id": "slot-2", "starts_at": option["starts_at"],
                            "duration": 30, "simulated": True}
    chat = _chat(live_db, world.chat_id)
    assert chat.booked_simulated_at is not None
    assert chat.last_message_at == _messages(live_db, world.chat_id)[-1].created_at > last_before   # booking is news
    assert _slots(live_db, world.chat_id).meta["picked"] == "slot-2"
    # The list shows the booking as the chat's last message, on both sides; the expert's without the
    # user's local time (D40: they may live in another zone).
    previews = {}
    for who in (world.consumer, world.expert_user):
        rows = [r for r in _as(client, who).get("/api/chats").json()["chats"] if r["id"] == world.chat]
        previews[who.id] = rows[0]["last_message"]["preview"]
    assert previews[world.consumer.id].startswith("Consultation booked:")
    assert previews[world.expert_user.id] == "Consultation booked"
    # Both sides are told: the slots message (now picked) and the line.
    for who in (world.consumer, world.expert_user):
        got = [json.loads(d.split("\n")[1][len("data: "):])["message"] for c, d in fake_redis.published
               if c == events.channel(who.id) and d.startswith("event: message")]
        assert [(m["kind"], m["meta"].get("picked", "-")) for m in got] == [("slots", "slot-2"), ("system", "-")]


@requires_db
def test_a_second_pick_is_a_409_and_changes_nothing(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world, slots = _booked_chat(live_db, client, chats_on, twin_jobs)
    assert _booked(client, world, slots, "slot-1").status_code == 200
    for option in ("slot-1", "slot-3"):
        again = _booked(client, world, slots, option)
        assert again.status_code == 409 and again.json()["detail"] == {"code": "already_picked"}
    assert _slots(live_db, world.chat_id).meta["picked"] == "slot-1"
    assert len([m for m in _messages(live_db, world.chat_id) if m.kind == "system"]) == 1


@requires_db
def test_slot_errors(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world, slots = _booked_chat(live_db, client, chats_on, twin_jobs)
    bad = _booked(client, world, slots, "slot-9")
    assert bad.status_code == 422 and bad.json()["detail"] == {"code": "validation", "field": "option_id"}
    text = [m for m in _wi(live_db, world.chat_id) if m.kind == "text"][0]
    for message_id in (text.id, uuid.uuid4(), "not-a-uuid"):
        response = _as(client, world.consumer).post(f"/api/chats/{world.chat}/slots/{message_id}",
                                                    json={"option_id": "slot-1"})
        assert response.status_code == 404 and response.json()["detail"] == {"code": "message_not_found"}
    assert _as(client, world.consumer).post(f"/api/chats/{world.chat}/slots/{slots.id}", json={}).status_code == 422
    assert _chat(live_db, world.chat_id).booked_simulated_at is None
    assert _slots(live_db, world.chat_id).meta["picked"] is None


@requires_db
def test_slot_permissions(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world, slots = _booked_chat(live_db, client, chats_on, twin_jobs)
    expert = _booked(client, world, slots, who=world.expert_user)
    assert expert.status_code == 403 and expert.json()["detail"] == {"code": "not_the_user"}
    stranger = live_db.user(name="Stranger", phone_number="+15550190079")
    assert _booked(client, world, slots, who=stranger).status_code == 404
    # A slots message of another chat is not found through this one.
    other = _world_two(live_db, client, chats_on)
    response = _as(client, other.consumer).post(f"/api/chats/{other.chat}/slots/{slots.id}", json={"option_id": "slot-1"})
    assert response.status_code == 404 and response.json()["detail"] == {"code": "message_not_found"}
    client.cookies.clear()
    assert client.post(f"/api/chats/{world.chat}/slots/{slots.id}", json={"option_id": "slot-1"}).status_code == 401
    assert _slots(live_db, world.chat_id).meta["picked"] is None


def _world_two(live_db, client, chats_on):  # noqa: F811
    """The same user with another expert (another chat)."""
    from wi_expert.tests.test_expert_chats_api import World, _extra_expert, _open_for
    user, expert = _extra_expert(live_db, 5)
    consumer = live_db.scalars(select(User).join(ExpertChat, ExpertChat.user_id == User.id))[0]
    chat_id = _open_for(live_db, client, chats_on, consumer, expert)
    return World(expert, user, consumer, chat_id)


@requires_db
def test_two_taps_at_once_book_once(live_db, client, chats_on, twin_jobs):  # noqa: F811
    import asyncio

    from wi_common.db.session import db_manager
    from wi_expert.expert_chats.access import load_chat_for
    world, slots = _booked_chat(live_db, client, chats_on, twin_jobs)

    async def tap() -> str:
        from fastapi import HTTPException
        async with db_manager.session() as session:
            user = await session.get(User, world.consumer.id)
            access = await load_chat_for(session, user, world.chat_id, lock=True)
            try:
                await consultation.pick(session, access, slots.id, "slot-1")
            except HTTPException as error:
                return str(error.status_code)
            return "ok"

    async def both() -> list[str]:
        return list(await asyncio.gather(tap(), tap()))
    assert sorted(run(both())) == ["409", "ok"]


# ---------------------------------------------------------------- client_id echo (E12)

@requires_db
def test_my_messages_echo_their_client_id(live_db, client, chats_on, fake_redis):  # noqa: F811
    world = _world(live_db, client, chats_on)
    sent = _send(_as(client, world.consumer), world.chat, "Hello", client_id="cid-1").json()
    assert sent["client_id"] == "cid-1"
    assert _send(_as(client, world.consumer), world.chat, "Hello", client_id="cid-1").json()["client_id"] == "cid-1"
    mine = _as(client, world.consumer).get(f"/api/chats/{world.chat}").json()["messages"]
    assert [(m["mine"], m["client_id"]) for m in mine] == [(True, None), (True, "cid-1")]   # the opening question has none
    page = _as(client, world.consumer).get(f"/api/chats/{world.chat}/messages").json()["messages"]
    assert page[-1]["client_id"] == "cid-1"
    # The events carry it to the sender's tabs, and not to the other side.
    frames = {}
    for channel, data in fake_redis.published:
        if data.startswith("event: message"):
            frames.setdefault(channel, []).append(json.loads(data.split("\n")[1][len("data: "):])["message"])
    assert [m["client_id"] for m in frames[events.channel(world.consumer.id)]] == ["cid-1"]
    assert [m["client_id"] for m in frames[events.channel(world.expert_user.id)]] == [None]
    # The expert sees the user's messages without it, and gets their own back.
    theirs = _as(client, world.expert_user).get(f"/api/chats/{world.chat}").json()["messages"]
    assert [m["client_id"] for m in theirs] == [None, None]
    reply = _send(_as(client, world.expert_user), world.chat, "Hi", client_id="cid-2").json()
    assert reply["client_id"] == "cid-2"


# ---------------------------------------------------------------- /open reopens a chat (step 6)

@requires_db
def test_reopening_a_chat_after_its_first_reply_makes_the_twin_answer(live_db, client, chats_on, twin_jobs, fake_redis):  # noqa: F811
    world = _world(live_db, client, chats_on)
    assert _arrive(client, world).json()["started"] is True
    _run_jobs(twin_jobs)
    assert _chat(live_db, world.chat_id).twin_turns == 1
    fake_redis.published.clear()

    again = _open(client, chats_on, world.expert.id, question="A new question from WhatsApp?")
    assert again.status_code == 200 and again.json()["chat_id"] == world.chat
    assert len(twin_jobs) == 1
    # Both sides see the new question live.
    assert {c for c, d in fake_redis.published if d.startswith("event: message")} >= {
        events.channel(world.consumer.id), events.channel(world.expert_user.id)}
    _run_jobs(twin_jobs)
    messages = [(m.sender, m.status) for m in _messages(live_db, world.chat_id)]
    assert messages == [("user", "done"), ("twin", "done"), ("user", "done"), ("twin", "done")]
    assert _chat(live_db, world.chat_id).twin_turns == 2
    # The detail shows the twin read the new question.
    last_user = _as(client, world.consumer).get(f"/api/chats/{world.chat}").json()["messages"][2]
    assert last_user["body"].startswith("A new question") and last_user["ticks"] == "read_ai"


@requires_db
def test_reopening_before_the_first_reply_leaves_it_to_arrive(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _open(client, chats_on, world.expert.id, question="Second question")
    assert not twin_jobs
    assert _arrive(client, world).json()["started"] is True
    _run_jobs(twin_jobs)
    assert [m.sender for m in _messages(live_db, world.chat_id)] == ["user", "user", "twin"]   # one reply to both


@requires_db
@pytest.mark.parametrize("pause", ["chat_switch", "global", "finished"])
def test_reopening_with_the_twin_off_or_done_starts_nothing(live_db, client, chats_on, twin_jobs, pause):  # noqa: F811
    world = _world(live_db, client, chats_on)
    assert _arrive(client, world).json()["started"] is True
    _run_jobs(twin_jobs)
    if pause == "chat_switch":
        live_db.sql("UPDATE expert_chats SET twin_enabled = false WHERE id = :id", id=world.chat_id)
    elif pause == "global":
        live_db.sql("UPDATE expert_twins SET enabled = false")
    else:
        live_db.sql("UPDATE expert_chats SET twin_turns = twin_stop_at WHERE id = :id", id=world.chat_id)
    _open(client, chats_on, world.expert.id, question="Anyone there?")
    _run_jobs(twin_jobs)   # the global pause is only seen by begin(): it starts a job and finds nothing
    assert [m.sender for m in _messages(live_db, world.chat_id)] == ["user", "twin", "user"]
