"""The user app's experts (wi_expert/expert_chats/directory.py): the listed
experts come from EXPERT_DIRECTORY_IDS, the first question opens the real
chat, and a second question joins the same chat."""
import uuid

import pytest
from sqlalchemy import select

from wi_common.db.models import ExpertChat, ExpertChatMessage, User
from wi_expert.config import get_settings
from wi_expert.tests.support import client, live_db, requires_db, sign_in  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_chats_open import _seed, seed_script


@pytest.fixture
def chats_on(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", True)


def _listed(monkeypatch, *ids):
    monkeypatch.setattr(get_settings().app, "expert_directory_ids", ",".join(str(i) for i in ids))


def _consumer(live_db) -> User:
    return live_db.scalars(select(User).where(User.phone_number == seed_script.TEST_USER_PHONE))[0]


@requires_db
def test_everything_is_a_404_while_chats_are_off(live_db, client, monkeypatch):
    expert_id = _seed(live_db)
    _listed(monkeypatch, expert_id)
    sign_in(client, _consumer(live_db).id)
    assert client.get("/api/experts").status_code == 404


@requires_db
def test_only_the_configured_experts_are_listed_with_their_public_profile(live_db, client, chats_on, monkeypatch):
    expert_id = _seed(live_db)
    sign_in(client, _consumer(live_db).id)
    _listed(monkeypatch)
    assert client.get("/api/experts").json() == {"experts": []}
    _listed(monkeypatch, expert_id, "not-a-uuid", uuid.uuid4())
    experts = client.get("/api/experts").json()["experts"]
    assert [e["id"] for e in experts] == [str(expert_id)] and experts[0]["chat_id"] is None
    assert experts[0]["profile"]["name"] and "email" not in experts[0]["profile"]


@requires_db
def test_the_first_question_opens_the_real_chat_and_the_next_joins_it(live_db, client, chats_on, monkeypatch):
    expert_id = _seed(live_db)
    _listed(monkeypatch, expert_id)
    user = _consumer(live_db)
    sign_in(client, user.id)
    first = client.post(f"/api/experts/{expert_id}/chats", json={"question": "My lower back hurts after sitting"})
    assert first.status_code == 200
    chat_id = first.json()["chat_id"]
    assert client.get("/api/experts").json()["experts"][0]["chat_id"] == chat_id
    again = client.post(f"/api/experts/{expert_id}/chats", json={"question": "Also my neck"})
    assert again.json()["chat_id"] == chat_id
    chat, = live_db.scalars(select(ExpertChat).where(ExpertChat.user_id == user.id))
    bodies = [m.body for m in live_db.scalars(select(ExpertChatMessage).where(ExpertChatMessage.chat_id == chat.id))]
    assert bodies == ["My lower back hurts after sitting", "Also my neck"]
    # The same chat as /api/chats: the user reads it there.
    assert client.get(f"/api/chats/{chat_id}").status_code == 200


@requires_db
def test_an_expert_outside_the_list_can_be_started_from_their_public_page(live_db, client, chats_on, monkeypatch):
    # The list decides whom Wi shows; the public page's Chat works for any finished expert.
    expert_id = _seed(live_db)
    _listed(monkeypatch)
    sign_in(client, _consumer(live_db).id)
    assert client.post(f"/api/experts/{expert_id}/chats", json={"question": "hi"}).status_code == 200
    assert client.post("/api/experts/nope/chats", json={"question": "hi"}).status_code == 404
    assert client.post(f"/api/experts/{uuid.uuid4()}/chats", json={"question": "hi"}).status_code == 404


@requires_db
def test_an_empty_question_is_refused(live_db, client, chats_on, monkeypatch):
    expert_id = _seed(live_db)
    _listed(monkeypatch, expert_id)
    sign_in(client, _consumer(live_db).id)
    assert client.post(f"/api/experts/{expert_id}/chats", json={"question": ""}).status_code == 422
