"""Entering the Google Meet only inside its window (D41, J01): the pure
window rule, the two-sided endpoint, the link hidden outside the window, and
the cancellation reaching the user too."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from wi_expert.config import get_settings
from wi_expert.expert_calendar.join import JOIN_CLOSES_AFTER, JOIN_OPENS_BEFORE, join_state
from wi_expert.tests.support import client, live_db, requires_db  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_calendar_api import _consultation
from wi_expert.tests.test_expert_chats_api import _as, _open_for, _world
from wi_expert.tests.test_expert_chats_open import chats_on  # noqa: F401 - fixture

MEET = "https://meet.google.com/abc-defg-hij"


@pytest.fixture
def calendar_on(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_calendar_enabled", True)


def _simple(*, starts_at: datetime | None = None, status: str = "booked", meet_url: str | None = MEET):
    starts_at = starts_at or datetime(2026, 12, 10, 15, 0, tzinfo=UTC)
    return SimpleNamespace(
        meet_url=meet_url, status=status, starts_at=starts_at, ends_at=starts_at + timedelta(minutes=30),
    )


def _with_meet(live_db, consultation, url: str = MEET):
    live_db.sql("UPDATE expert_consultations SET meet_url = :url WHERE id = :id", url=url, id=consultation.id)
    return consultation


def test_join_state_boundaries_and_seconds():
    consultation = _simple()
    opens_at = consultation.starts_at - JOIN_OPENS_BEFORE
    closes_at = consultation.ends_at + JOIN_CLOSES_AFTER

    before = join_state(consultation, opens_at - timedelta(seconds=1))
    assert before is not None
    assert before.state == "not_yet" and before.meet_url is None
    assert before.seconds_to_open == 1 and before.seconds_to_start == 601

    opened = join_state(consultation, opens_at)
    assert opened is not None
    assert opened.state == "open" and opened.meet_url == MEET
    assert opened.seconds_to_open == 0 and opened.seconds_to_start == 600

    started = join_state(consultation, consultation.starts_at)
    assert started is not None and started.seconds_to_start == 0 and started.state == "open"

    ended = join_state(consultation, consultation.ends_at)
    assert ended is not None
    assert ended.state == "open" and ended.seconds_to_end == 0
    assert ended.seconds_to_close == 15 * 60 and ended.meet_url == MEET

    closed = join_state(consultation, closes_at)
    assert closed is not None
    assert closed.state == "closed" and closed.seconds_to_close == 0 and closed.meet_url is None

    after = join_state(consultation, closes_at + timedelta(seconds=1))
    assert after is not None
    assert after.state == "closed" and after.seconds_to_open == after.seconds_to_start == 0
    assert after.seconds_to_close == after.seconds_to_end == 0


def test_join_state_fraction_of_a_second_before_a_boundary_still_has_one_second_left():
    # Regression (J03): a request 0.4 s before the room opens answered
    # "not_yet, 0 seconds left" and the front had nothing to wait for.
    consultation = _simple()
    opens_at = consultation.starts_at - JOIN_OPENS_BEFORE

    almost = join_state(consultation, opens_at - timedelta(milliseconds=400))
    assert almost is not None
    assert almost.state == "not_yet" and almost.seconds_to_open == 1
    assert almost.seconds_to_start == 601


def test_join_state_canceled_and_without_meet():
    consultation = _simple()
    canceled = join_state(_simple(status="canceled"), consultation.starts_at)
    assert canceled is not None and canceled.state == "canceled" and canceled.meet_url is None
    assert join_state(_simple(meet_url=None), consultation.starts_at) is None


@requires_db
def test_the_endpoint_serves_both_sides_inside_the_window(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    consultation = _with_meet(live_db, _consultation(live_db, world, datetime.now(UTC) + timedelta(minutes=2)))
    path = f"/api/chats/{world.chat}/consultations/{consultation.id}/join"
    for who in (world.consumer, world.expert_user):
        response = _as(client, who).get(path)
        assert response.status_code == 200
        assert response.json()["state"] == "open" and response.json()["meet_url"] == MEET


@requires_db
def test_the_endpoint_returns_the_state_and_hides_the_link_outside_the_window(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    now = datetime.now(UTC)
    cases = (
        (_with_meet(live_db, _consultation(live_db, world, now + timedelta(hours=2))), "not_yet"),
        (_with_meet(live_db, _consultation(live_db, world, now - timedelta(hours=2))), "closed"),
        (_with_meet(live_db, _consultation(live_db, world, now + timedelta(minutes=2), status="canceled")),
         "canceled"),
    )
    signed = _as(client, world.consumer)
    for consultation, state in cases:
        body = signed.get(f"/api/chats/{world.chat}/consultations/{consultation.id}/join").json()
        assert body["state"] == state and body["meet_url"] is None


@requires_db
def test_the_endpoint_404s_without_meet_for_a_stranger_or_for_another_chat(  # noqa: F811
        live_db, client, chats_on):
    world = _world(live_db, client, chats_on)
    no_meet = _consultation(live_db, world, datetime.now(UTC) + timedelta(minutes=2))
    path = f"/api/chats/{world.chat}/consultations/{no_meet.id}/join"
    assert _as(client, world.consumer).get(path).status_code == 404

    stranger = live_db.user(name="Stranger", phone_number="+15550190011")
    assert _as(client, stranger).get(path).status_code == 404

    other = live_db.user(name="Other", phone_number="+15550190012")
    other_chat = _open_for(live_db, client, chats_on, other, world.expert, question="Another question")
    other_consultation = _with_meet(live_db, _consultation(
        live_db, SimpleNamespace(expert=world.expert, consumer=other, chat_id=other_chat),
        datetime.now(UTC) + timedelta(minutes=2),
    ))
    # I am in this chat, but that consultation belongs to another one.
    assert _as(client, world.consumer).get(
        f"/api/chats/{world.chat}/consultations/{other_consultation.id}/join").status_code == 404


@requires_db
def test_the_endpoint_needs_a_session(live_db, client, chats_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    consultation = _with_meet(live_db, _consultation(live_db, world, datetime.now(UTC) + timedelta(minutes=2)))
    assert client.get(f"/api/chats/{world.chat}/consultations/{consultation.id}/join").status_code == 401


@requires_db
def test_the_page_and_calendar_replace_meet_url_with_join(live_db, client, chats_on, calendar_on):  # noqa: F811
    world = _world(live_db, client, chats_on)
    now = datetime.now(UTC)
    open_one = _with_meet(live_db, _consultation(live_db, world, now + timedelta(minutes=2)))
    future = _with_meet(live_db, _consultation(live_db, world, now + timedelta(hours=3)))
    signed = _as(client, world.expert_user)

    page = signed.get(f"/api/me/consultations/{open_one.id}").json()
    assert "meet_url" not in page
    assert page["join"]["state"] == "open" and page["join"]["meet_url"] == MEET
    later = signed.get(f"/api/me/consultations/{future.id}").json()
    assert later["join"]["state"] == "not_yet" and later["join"]["meet_url"] is None

    today = signed.get("/api/me/calendar").json()
    assert today["next"]["id"] == str(open_one.id)
    assert today["next"]["join"]["state"] == "open" and today["next"]["join"]["meet_url"] == MEET
    assert all("meet_url" not in item for day in today["days"] for item in day["consultations"])
