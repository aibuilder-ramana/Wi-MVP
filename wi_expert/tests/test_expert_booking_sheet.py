"""Booking straight from Wi's expert card (expert_chats/booking.py, owner
2026-12-19): one step books the time, the note is the user's message the
expert sees, a held card question is replaced, and no twin reply starts."""
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from wi_common.db.models import ExpertAvailability, ExpertChat, ExpertChatMessage, ExpertConsultation
from wi_common.security.gate import EXPERT_SUGGEST_PATH, EXPERT_SUGGESTIONS_PATH
from wi_expert.config import get_settings
from wi_expert.expert_chats import twin
from wi_expert.tests.support import client, live_db, requires_db  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_suggest import ASKED, _picks, listed  # noqa: F401 - fixture

NOTE = "How do we get our LLM agents production ready? We're a 40-person fintech."


@pytest.fixture
def bookable(live_db, listed, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings().app, "expert_calendar_enabled", True)
    live_db.sql("UPDATE users SET timezone = 'UTC'")
    live_db.add(ExpertAvailability(expert_id=listed, weekdays=127, start_minute=9 * 60, end_minute=18 * 60,
                                   max_per_day=5, min_notice_minutes=120, timezone="UTC"))
    started: list[object] = []
    monkeypatch.setattr(twin, "start", lambda chat_id: started.append(chat_id))
    return listed, started


def _first_free(client, expert_id, minutes=30) -> str:  # noqa: F811
    times = client.get(f"/api/public/experts/{expert_id}").json()["open_times_by_length"][str(minutes)]
    return times[0]["starts_at"]


@requires_db
def test_booking_from_the_card_books_shares_the_note_and_starts_no_twin(live_db, client, bookable):  # noqa: F811
    expert_id, started = bookable
    starts_at = _first_free(client, expert_id)
    response = client.post(f"/api/experts/{expert_id}/book",
                           json={"duration_minutes": 30, "starts_at": starts_at, "note": NOTE})
    assert response.status_code == 200, response.text
    body = response.json()
    consultation, = live_db.scalars(select(ExpertConsultation))
    assert str(consultation.chat_id) == body["chat_id"] and consultation.duration_minutes == 30
    assert consultation.starts_at == datetime.fromisoformat(starts_at).astimezone(UTC)
    mine = live_db.scalars(select(ExpertChatMessage).where(ExpertChatMessage.sender == "user"))
    assert [(m.body, m.status) for m in mine] == [(NOTE, "done")]          # the expert sees the note
    chat, = live_db.scalars(select(ExpertChat))
    assert chat.first_reply_at is not None and started == []                # no twin reply, now or on arrival
    # The same time again: taken.
    again = client.post(f"/api/experts/{expert_id}/book",
                        json={"duration_minutes": 30, "starts_at": starts_at, "note": NOTE})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "slot_taken"


@requires_db
def test_the_note_replaces_the_question_a_card_held(live_db, client, bookable, monkeypatch):  # noqa: F811
    expert_id, _ = bookable
    _picks(monkeypatch, 1)
    client.post(EXPERT_SUGGEST_PATH, json=ASKED)                            # the card holds the question
    assert [m.status for m in live_db.scalars(select(ExpertChatMessage))] == ["held"]
    response = client.post(f"/api/experts/{expert_id}/book",
                           json={"duration_minutes": 30, "starts_at": _first_free(client, expert_id), "note": NOTE})
    assert response.status_code == 200, response.text
    mine = live_db.scalars(select(ExpertChatMessage).where(ExpertChatMessage.sender == "user"))
    assert [(m.body, m.status) for m in mine] == [(NOTE, "done")]
    assert len(live_db.scalars(select(ExpertChat))) == 1                    # the same chat


@requires_db
def test_a_time_that_is_not_free_or_a_length_not_offered_is_refused(live_db, client, bookable):  # noqa: F811
    expert_id, _ = bookable
    night = datetime.now(UTC).replace(hour=2, minute=0, second=0, microsecond=0).isoformat()
    assert client.post(f"/api/experts/{expert_id}/book",
                       json={"duration_minutes": 30, "starts_at": night, "note": NOTE}).status_code == 409
    assert client.post(f"/api/experts/{expert_id}/book",
                       json={"duration_minutes": 45, "starts_at": _first_free(client, expert_id),
                             "note": NOTE}).status_code == 422
    assert live_db.scalars(select(ExpertConsultation)) == [] and live_db.scalars(select(ExpertChat)) == []


@requires_db
def test_the_card_still_says_booked_after_a_reload(live_db, client, bookable, monkeypatch):  # noqa: F811
    expert_id, _ = bookable
    _picks(monkeypatch, 1)
    client.post(EXPERT_SUGGEST_PATH, json=ASKED)
    card, = client.get(EXPERT_SUGGESTIONS_PATH).json()["cards"]
    assert card["booked_starts_at"] is None
    starts_at = _first_free(client, expert_id)
    client.post(f"/api/experts/{expert_id}/book", json={"duration_minutes": 30, "starts_at": starts_at, "note": NOTE})
    card, = client.get(EXPERT_SUGGESTIONS_PATH).json()["cards"]
    assert datetime.fromisoformat(card["booked_starts_at"]) == datetime.fromisoformat(starts_at)
    live_db.sql("UPDATE expert_consultations SET status = 'canceled'")       # canceled: Book again
    card, = client.get(EXPERT_SUGGESTIONS_PATH).json()["cards"]
    assert card["booked_starts_at"] is None
