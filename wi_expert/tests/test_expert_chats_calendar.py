"""The consultation with EXPERT_CALENDAR_ENABLED (N04): times from the
expert's availability, a consultation row on every pick, and a taken time as
a 409 `slot_taken` with a fresh proposal. The flag-off behavior is covered by
test_expert_chats_consultation.py and stays untouched."""
import asyncio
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
    User,
)
from wi_common.db.session import db_manager
from wi_expert.config import get_settings
from wi_expert.expert_chats import actions, consultation
from wi_expert.expert_chats.access import load_chat_for
from wi_expert.tests.support import client, live_db, requires_db, run  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_chats_api import _open_for, _world
from wi_expert.tests.test_expert_chats_consultation import _booked, _booked_chat, _consult, _messages, _slots  # noqa: F401
from wi_expert.tests.test_expert_chats_open import chats_on  # noqa: F401 - fixture
from wi_expert.tests.test_expert_chats_twin import _run_jobs  # noqa: F401 - fixture


@pytest.fixture
def calendar_on(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_calendar_enabled", True)


def _availability(live_db, expert_id: uuid.UUID, **fields: Any) -> ExpertAvailability:
    values = {
        "weekdays": 31, "start_minute": 9 * 60, "end_minute": 18 * 60, "max_per_day": 5,
        "min_notice_minutes": 120, "timezone": "UTC",
    } | fields
    return live_db.add(ExpertAvailability(expert_id=expert_id, **values))


def _utc_timezones(live_db) -> None:
    live_db.sql("UPDATE users SET timezone = 'UTC'")


def _offering(live_db, expert_id: uuid.UUID, minutes: int = 30) -> ExpertOffering:
    return live_db.scalars(select(ExpertOffering).where(
        ExpertOffering.expert_id == expert_id, ExpertOffering.duration_minutes == minutes))[0]


def _booked_consultation(live_db, world, start: datetime, minutes: int = 30) -> ExpertConsultation:
    offering = _offering(live_db, world.expert.id, minutes)
    return live_db.add(ExpertConsultation(
        expert_id=world.expert.id, user_id=world.consumer.id,
        starts_at=start, ends_at=start + timedelta(minutes=minutes),
        duration_minutes=minutes, price_minor=offering.price_minor, currency=offering.currency,
        status="booked", simulated=True,
    ))


@requires_db
def test_finish_with_availability_offers_the_experts_free_times(live_db, client, chats_on, twin_jobs, calendar_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _utc_timezones(live_db)
    _availability(live_db, world.expert.id)
    # Today off: with 2 hours' notice, a run after 07:00 UTC would start today's times later than 09:00.
    today = datetime.now(UTC).date()
    live_db.add(ExpertTimeOff(expert_id=world.expert.id, starts_on=today, ends_on=today))
    assert _consult(client, world).status_code == 200
    _run_jobs(twin_jobs)
    slots = _slots(live_db, world.chat_id)
    assert slots.meta["timezone"] == "UTC"
    options = slots.meta["options"]
    assert len(options) == 3
    # One free time per day: 09:00 in the expert's availability, from tomorrow.
    assert [option["starts_at"][11:16] for option in options] == ["09:00", "09:00", "09:00"]
    assert all(option["starts_at"].endswith("+00:00") for option in options)


@requires_db
def test_finish_with_availability_and_no_free_times_writes_the_text(live_db, client, chats_on, twin_jobs, calendar_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _utc_timezones(live_db)
    _availability(live_db, world.expert.id)
    today = datetime.now(UTC).date()
    live_db.add(ExpertTimeOff(expert_id=world.expert.id, starts_on=today, ends_on=today + timedelta(days=14)))
    assert _consult(client, world).status_code == 200
    _run_jobs(twin_jobs)
    messages = _messages(live_db, world.chat_id)
    assert not any(message.kind == "slots" for message in messages)
    texts = [message for message in messages if message.sender == "system" and message.kind == "text"
             and message.status == "done"]
    assert texts[-1].body == "I have no free times in the next two weeks. Write here and I'll get back to you."


@requires_db
def test_a_pick_without_availability_still_creates_the_consultation(live_db, client, chats_on, twin_jobs, calendar_on):  # noqa: F811
    world, slots = _booked_chat(live_db, client, chats_on, twin_jobs)
    option = slots.meta["options"][0]
    response = _booked(client, world, slots, "slot-1")
    assert response.status_code == 200
    meta = response.json()["booked"]["meta"]
    consultation_id = uuid.UUID(meta["consultation_id"])
    row = live_db.get(ExpertConsultation, consultation_id)
    offering = _offering(live_db, world.expert.id, 30)
    assert (row.expert_id, row.user_id, row.chat_id) == (world.expert.id, world.consumer.id, world.chat_id)
    assert row.starts_at.isoformat() == datetime.fromisoformat(option["starts_at"]).astimezone(UTC).isoformat()
    assert (row.duration_minutes, row.price_minor, row.currency) == (30, offering.price_minor, offering.currency)
    assert (row.status, row.simulated, row.slots_message_id, row.option_id) == ("booked", True, slots.id, "slot-1")


@requires_db
def test_a_pick_with_availability_creates_the_consultation(live_db, client, chats_on, twin_jobs, calendar_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    _utc_timezones(live_db)
    _availability(live_db, world.expert.id)
    assert _consult(client, world).status_code == 200
    _run_jobs(twin_jobs)
    slots = _slots(live_db, world.chat_id)
    assert _booked(client, world, slots, "slot-1").status_code == 200
    rows = live_db.scalars(select(ExpertConsultation))
    assert len(rows) == 1
    assert rows[0].starts_at.isoformat() == datetime.fromisoformat(slots.meta["options"][0]["starts_at"]).isoformat()


@requires_db
def test_without_the_flag_a_pick_creates_no_consultation(live_db, client, chats_on, twin_jobs):  # noqa: F811
    world, slots = _booked_chat(live_db, client, chats_on, twin_jobs)
    assert _booked(client, world, slots, "slot-1").status_code == 200
    assert live_db.scalars(select(ExpertConsultation)) == []


@requires_db
def test_a_taken_time_is_a_409_with_a_fresh_proposal(live_db, client, chats_on, twin_jobs, fake_redis, calendar_on):  # noqa: F811
    world, slots = _booked_chat(live_db, client, chats_on, twin_jobs)
    taken = datetime.fromisoformat(slots.meta["options"][0]["starts_at"])
    _booked_consultation(live_db, world, taken)
    fake_redis.published.clear()
    response = _booked(client, world, slots, "slot-1")
    assert response.status_code == 409
    assert response.json()["detail"] == {"code": "slot_taken"}

    old = live_db.get(ExpertChatMessage, slots.id)
    assert old.meta["expired"] is True and old.meta["picked"] is None
    slots_messages = [message for message in _messages(live_db, world.chat_id) if message.kind == "slots"]
    assert len(slots_messages) == 2
    fresh = slots_messages[-1]
    assert fresh.body == consultation.SLOT_TAKEN_BODY
    assert taken.isoformat() not in [option["starts_at"] for option in fresh.meta["options"]]
    assert len(fresh.meta["options"]) == 3
    assert len(live_db.scalars(select(ExpertConsultation))) == 1   # only the pre-inserted one
    # The fresh proposal reaches both sides as an event before the 409.
    for who in (world.consumer, world.expert_user):
        from wi_expert.expert_chats import events
        bodies = [json.loads(data.split("\n")[1][len("data: "):])["message"]["body"]
                  for channel, data in fake_redis.published
                  if channel == events.channel(who.id) and data.startswith("event: message")]
        assert consultation.SLOT_TAKEN_BODY in bodies


@pytest.mark.parametrize("second_offset_minutes", [0, 30])
@requires_db
def test_two_concurrent_picks_one_wins(live_db, client, chats_on, twin_jobs, calendar_on, second_offset_minutes):  # noqa: F811
    world = _world(live_db, client, chats_on)
    other_user = live_db.user(name="Bea", phone_number="+15550190081")
    other_chat = _open_for(live_db, client, chats_on, other_user, world.expert)
    base = (datetime.now(UTC) + timedelta(days=2)).replace(hour=10, minute=0, second=0, microsecond=0)

    def add_slots(chat_id: uuid.UUID, start: datetime) -> uuid.UUID:
        async def go() -> uuid.UUID:
            async with live_db.factory() as session:
                message = actions.new_message(
                    chat_id, sender="system", kind="slots", body=consultation.SLOTS_BODY,
                    meta={"duration": 60, "timezone": "UTC", "picked": None,
                          "options": [{"id": "slot-1", "starts_at": start.isoformat(), "label": "x"}]},
                )
                await actions.save_messages(session, [message])
                await session.commit()
                return message.id
        return run(go())

    message_a = add_slots(world.chat_id, base)
    message_b = add_slots(other_chat, base + timedelta(minutes=second_offset_minutes))

    async def tap(chat_id: uuid.UUID, user_id: uuid.UUID, message_id: uuid.UUID) -> str:
        async with db_manager.session() as session:
            user = await session.get(User, user_id)
            access = await load_chat_for(session, user, chat_id, lock=True)
            outcome = await consultation.pick(session, access, message_id, "slot-1")
            return "conflict" if isinstance(outcome, consultation.PickConflict) else "ok"

    async def both() -> list[str]:
        return list(await asyncio.gather(
            tap(world.chat_id, world.consumer.id, message_a),
            tap(other_chat, other_user.id, message_b),
        ))

    assert sorted(run(both())) == ["conflict", "ok"]
    assert len(live_db.scalars(select(ExpertConsultation))) == 1
