"""The expert's Home fields (X11): "needs you" with its three reasons and
"today", behind EXPERT_HOME_ENABLED. The user never receives them.

Real Postgres, chats opened through the internal endpoint; the twin's job is
recorded, not started (autouse fixture), so every row here is deterministic.
"""
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from wi_common.tests.test_expert_chats_api import _as, _msg, _open_for, _reset_chat, _world
from wi_common.tests.test_expert_chats_open import chats_on  # noqa: F401 - fixture
from wi_common.tests.test_web_live_db import client, live_db, requires_db  # noqa: F401 - fixtures
from wi_web_service.config import get_settings


@pytest.fixture
def home_on(chats_on, monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_home_enabled", True)
    return chats_on


def _row_of(body: dict, chat_id: uuid.UUID) -> dict:
    return next(chat for chat in body["chats"] if chat["id"] == str(chat_id))


def _book(live_db, chat_id: uuid.UUID, starts_at: datetime, *, duration: int = 30) -> None:
    message = _msg(live_db, chat_id, "system", "Consultation booked", minutes=1, kind="system")
    live_db.sql(
        "UPDATE expert_chat_messages SET meta = CAST(:meta AS jsonb) WHERE id = :id",
        meta=f'{{"event": "booked", "starts_at": "{starts_at.isoformat()}", "duration": {duration}}}',
        id=message.id,
    )


@requires_db
def test_a_twin_that_could_not_answer_needs_the_expert(live_db, client, home_on):
    world = _world(live_db, client, home_on)
    _reset_chat(live_db, world.chat_id, expert_read_at=None)
    twin = _msg(live_db, world.chat_id, "twin", "That depends on details I don't have.", minutes=1)
    live_db.sql("UPDATE expert_chat_messages SET meta = CAST(:meta AS jsonb) WHERE id = :id",
                meta='{"cannot_answer": true}', id=twin.id)

    me = _as(client, world.expert_user)
    row = _row_of(me.get("/api/chats").json(), world.chat_id)
    assert row["needs_you"] is True and row["needs_you_reason"] == "twin_cannot_answer"
    user_row = _row_of(_as(client, world.consumer).get("/api/chats").json(), world.chat_id)
    assert "needs_you" not in user_row and "needs_you_reason" not in user_row

    me = _as(client, world.expert_user)
    read = me.post(f"/api/chats/{world.chat}/read", json={"through_seq": 999_999})
    assert read.status_code == 200 and read.json()["needs_you"] is False
    assert _row_of(me.get("/api/chats").json(), world.chat_id)["needs_you"] is False


@requires_db
def test_unread_messages_with_the_twin_paused_need_the_expert(live_db, client, home_on):
    world = _world(live_db, client, home_on)
    _reset_chat(live_db, world.chat_id, expert_read_at=None)
    live_db.sql("UPDATE expert_chats SET twin_enabled = false WHERE id = :id", id=world.chat_id)
    _msg(live_db, world.chat_id, "user", "Are you there?", minutes=1)

    me = _as(client, world.expert_user)
    row = _row_of(me.get("/api/chats").json(), world.chat_id)
    assert row["needs_you"] is True and row["needs_you_reason"] == "unread_twin_paused"

    read = me.post(f"/api/chats/{world.chat}/read", json={"through_seq": 999_999})
    assert read.status_code == 200 and read.json()["needs_you"] is False


@requires_db
def test_writing_also_turns_needs_you_off(live_db, client, home_on):
    world = _world(live_db, client, home_on)
    _reset_chat(live_db, world.chat_id, expert_read_at=None)
    live_db.sql("UPDATE expert_chats SET twin_enabled = false WHERE id = :id", id=world.chat_id)
    _msg(live_db, world.chat_id, "user", "Are you there?", minutes=1)

    me = _as(client, world.expert_user)
    assert _row_of(me.get("/api/chats").json(), world.chat_id)["needs_you"] is True
    sent = me.post(f"/api/chats/{world.chat}/messages", json={"body": "On it", "client_id": "home-write-1"})
    assert sent.status_code == 200
    assert _row_of(me.get("/api/chats").json(), world.chat_id)["needs_you"] is False


@requires_db
def test_a_booking_needs_the_expert(live_db, client, home_on):
    world = _world(live_db, client, home_on)
    _reset_chat(live_db, world.chat_id, expert_read_at=None)
    _book(live_db, world.chat_id, datetime.now(UTC) + timedelta(days=1))

    me = _as(client, world.expert_user)
    row = _row_of(me.get("/api/chats").json(), world.chat_id)
    assert row["needs_you"] is True and row["needs_you_reason"] == "booking_unconfirmed"

    read = me.post(f"/api/chats/{world.chat}/read", json={"through_seq": 999_999})
    assert read.status_code == 200 and read.json()["needs_you"] is False


@requires_db
def test_today_lists_the_bookings_in_the_expert_zone(live_db, client, home_on):
    world = _world(live_db, client, home_on)
    live_db.sql("UPDATE users SET timezone = 'UTC' WHERE id = :id", id=world.expert_user.id)
    _reset_chat(live_db, world.chat_id, expert_read_at=None)
    today_noon = datetime.now(UTC).replace(hour=12, minute=0, second=0, microsecond=0)
    _book(live_db, world.chat_id, today_noon, duration=45)

    other = live_db.user(name="Second User", phone_number="+15550190004")
    other_chat = _open_for(live_db, client, home_on, other, world.expert)
    _book(live_db, other_chat, today_noon + timedelta(days=1))

    body = _as(client, world.expert_user).get("/api/chats").json()
    assert [item["chat_id"] for item in body["today"]] == [str(world.chat_id)]
    [item] = body["today"]
    assert item["title"] == (world.consumer.name or "Wi user") and item["duration_minutes"] == 45
    starts = datetime.fromisoformat(item["starts_at"].replace("Z", "+00:00"))
    assert starts == today_noon and starts.utcoffset() == timedelta(0)
    assert "today" not in _as(client, world.consumer).get("/api/chats").json()


@requires_db
def test_the_flag_off_hides_the_home_fields(live_db, client, chats_on):
    world = _world(live_db, client, chats_on)
    _reset_chat(live_db, world.chat_id, expert_read_at=None)
    live_db.sql("UPDATE expert_chats SET twin_enabled = false WHERE id = :id", id=world.chat_id)
    _msg(live_db, world.chat_id, "user", "Are you there?", minutes=1)
    _book(live_db, world.chat_id, datetime.now(UTC))

    body = _as(client, world.expert_user).get("/api/chats").json()
    assert "today" not in body
    row = _row_of(body, world.chat_id)
    assert "needs_you" not in row and "needs_you_reason" not in row
