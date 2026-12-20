"""Booking straight from Wi's expert card (expert_chats/booking.py, owner
2026-12-19): one step books the time, the note is the user's message the
expert sees, a held card question is replaced, and no twin reply starts."""
import uuid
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
    card = client.post(EXPERT_SUGGEST_PATH, json=ASKED).json()              # the card holds the question
    assert [m.status for m in live_db.scalars(select(ExpertChatMessage))] == ["held"]
    response = client.post(f"/api/experts/{expert_id}/book",
                           json={"duration_minutes": 30, "starts_at": _first_free(client, expert_id), "note": NOTE,
                                 "suggestion_id": card["suggestion_id"]})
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
    client.post(f"/api/experts/{expert_id}/book", json={"duration_minutes": 30, "starts_at": starts_at, "note": NOTE,
                                                         "suggestion_id": card["suggestion_id"]})
    card, = client.get(EXPERT_SUGGESTIONS_PATH).json()["cards"]
    assert datetime.fromisoformat(card["booked_starts_at"]) == datetime.fromisoformat(starts_at)
    live_db.sql("UPDATE expert_consultations SET status = 'canceled'")       # canceled: Book again
    card, = client.get(EXPERT_SUGGESTIONS_PATH).json()["cards"]
    assert card["booked_starts_at"] is None


OTHER = {"question": "Should my dog get the lepto vaccine?", "answer": "Lepto is worth it when your dog swims..."}


def _book(client, expert_id, **extra):  # noqa: F811
    body = {"duration_minutes": 30, "starts_at": _first_free(client, expert_id), "note": NOTE} | extra
    return client.post(f"/api/experts/{expert_id}/book", json=body)


@requires_db
def test_two_cards_for_one_expert_booking_one_touches_only_that_card(live_db, client, bookable, monkeypatch):  # noqa: F811
    # Codex review, 2026-12-20: one chat per user and expert, so a booking must name its card.
    expert_id, _ = bookable
    _picks(monkeypatch, 1)
    first = client.post(EXPERT_SUGGEST_PATH, json=ASKED).json()
    second = client.post(EXPERT_SUGGEST_PATH, json=OTHER).json()
    assert first["chat_id"] == second["chat_id"] and first["suggestion_id"] != second["suggestion_id"]
    assert _book(client, expert_id, suggestion_id=second["suggestion_id"]).status_code == 200
    held = [m.body for m in live_db.scalars(select(ExpertChatMessage).where(ExpertChatMessage.status == "held"))]
    assert held == [ASKED["question"]]                                      # the other card's question stays held
    cards = {c["suggestion_id"]: c for c in client.get(EXPERT_SUGGESTIONS_PATH).json()["cards"]}
    assert cards[second["suggestion_id"]]["booked_starts_at"] is not None
    assert cards[first["suggestion_id"]]["booked_starts_at"] is None       # only the card it was booked from
    consultation, = live_db.scalars(select(ExpertConsultation))
    assert str(consultation.suggestion_id) == second["suggestion_id"]


@requires_db
def test_a_retried_booking_returns_the_same_booking(live_db, client, bookable):  # noqa: F811
    expert_id, _ = bookable
    first = _book(client, expert_id, booking_key="sheet-key-0001")
    again = _book(client, expert_id, booking_key="sheet-key-0001")
    assert first.status_code == again.status_code == 200 and first.json() == again.json()
    assert len(live_db.scalars(select(ExpertConsultation))) == 1


@requires_db
def test_a_bare_time_and_too_many_upcoming_calls_are_refused(live_db, client, bookable, monkeypatch):  # noqa: F811
    from wi_expert.expert_chats import booking

    expert_id, _ = bookable
    bare = _first_free(client, expert_id)[:19]                              # no offset: never guessed as UTC
    assert _book(client, expert_id, starts_at=bare).status_code == 422
    monkeypatch.setattr(booking, "MAX_UPCOMING", 1)
    assert _book(client, expert_id).status_code == 200
    refused = _book(client, expert_id)
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "too_many_bookings"


@requires_db
def test_another_users_card_cannot_be_booked_from(live_db, client, bookable):  # noqa: F811
    from wi_common.db.models import ExpertSuggestion

    expert_id, _ = bookable
    other = live_db.user(name="Someone Else", phone_number="+15550190777")
    theirs = live_db.add(ExpertSuggestion(user_id=other.id, expert_id=expert_id, answer_digest="d" * 64, reason="r"))
    assert _book(client, expert_id, suggestion_id=str(theirs.id)).status_code == 404
    assert _book(client, expert_id, suggestion_id=str(uuid.uuid4())).status_code == 404
    assert live_db.scalars(select(ExpertConsultation)) == []


@requires_db
def test_the_sheet_offers_only_times_free_in_the_experts_google_calendar(live_db, client, bookable, monkeypatch):  # noqa: F811
    # Found in the 2026-12-20 browser check: the public page ignores Google, so the sheet
    # offered a time Book then refused ("taken") again and again.
    from datetime import timedelta

    from wi_expert.expert_calendar import google as google_calendar
    from wi_expert.expert_calendar.slots import Interval

    expert_id, _ = bookable
    blocked = datetime.fromisoformat(_first_free(client, expert_id))

    async def busy(*_a, **_k):
        return [Interval(starts_at=blocked, ends_at=blocked + timedelta(minutes=30))]
    monkeypatch.setattr(google_calendar, "busy_for_booking", busy)
    options = client.get(f"/api/experts/{expert_id}/booking-options").json()
    offered = [datetime.fromisoformat(t["starts_at"]) for t in options["open_times_by_length"]["30"]]
    assert offered and blocked not in offered
    assert [o["duration_minutes"] for o in options["offerings"]] == [30, 60]
    book = client.post(f"/api/experts/{expert_id}/book", json={
        "duration_minutes": 30, "starts_at": options["open_times_by_length"]["30"][0]["starts_at"], "note": NOTE})
    assert book.status_code == 200, book.text


def _parallel(client, calls):  # noqa: F811
    """Send the requests at the same time (one thread each), like a double click."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(lambda body: client.post(body[0], json=body[1]), calls))


@requires_db
def test_parallel_bookings_never_pass_the_limit(live_db, client, bookable, monkeypatch):  # noqa: F811
    # Codex review, 2026-12-20: the limit was counted before any lock.
    from wi_expert.expert_chats import booking

    expert_id, _ = bookable
    monkeypatch.setattr(booking, "MAX_UPCOMING", 1)
    times = client.get(f"/api/experts/{expert_id}/booking-options").json()["open_times_by_length"]["30"]
    url = f"/api/experts/{expert_id}/book"
    results = _parallel(client, [(url, {"duration_minutes": 30, "starts_at": t["starts_at"], "note": NOTE})
                                 for t in times[:3]])
    assert sorted(r.status_code for r in results) == [200, 409, 409]
    assert len(live_db.scalars(select(ExpertConsultation))) == 1


@requires_db
def test_the_same_request_twice_at_once_books_once(live_db, client, bookable):  # noqa: F811
    expert_id, _ = bookable
    body = {"duration_minutes": 30, "starts_at": _first_free(client, expert_id), "note": NOTE,
            "booking_key": "double-click-0001"}
    first, second = _parallel(client, [(f"/api/experts/{expert_id}/book", body)] * 2)
    assert first.status_code == second.status_code == 200 and first.json() == second.json()
    assert len(live_db.scalars(select(ExpertConsultation))) == 1


@requires_db
def test_booking_from_the_same_card_again_returns_its_call(live_db, client, bookable, monkeypatch):  # noqa: F811
    # The sheet closed and reopened (a new key) after a lost response: still one call per card.
    expert_id, _ = bookable
    _picks(monkeypatch, 1)
    card = client.post(EXPERT_SUGGEST_PATH, json=ASKED).json()
    first = _book(client, expert_id, suggestion_id=card["suggestion_id"], booking_key="sheet-one-0001")
    again = _book(client, expert_id, suggestion_id=card["suggestion_id"], booking_key="sheet-two-0002")
    assert first.status_code == again.status_code == 200 and first.json() == again.json()
    assert len(live_db.scalars(select(ExpertConsultation))) == 1


@requires_db
def test_card_history_returns_only_the_answers_asked_for(live_db, client, bookable, monkeypatch):  # noqa: F811
    from wi_common.security.gate import answer_digest

    _picks(monkeypatch, 1)
    client.post(EXPERT_SUGGEST_PATH, json=ASKED)
    client.post(EXPERT_SUGGEST_PATH, json=OTHER)
    shown = client.get(EXPERT_SUGGESTIONS_PATH, params={"digest": answer_digest(OTHER["answer"])}).json()["cards"]
    assert [c["answer_digest"] for c in shown] == [answer_digest(OTHER["answer"])]
