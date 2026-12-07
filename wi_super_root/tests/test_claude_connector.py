"""The Claude connector on wi-super-root (claude_connector.py, /internal/claude/*):
find-expert (profile and save-profile: test_imported_profile.py), with the service token, for a real user. The
about-me and reminder routes are gone (owner's choice, 2026-12-04)."""
import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from wi_super_root import claude_connector as cc
from wi_super_root import internal_api as api

USER = uuid.uuid4()


@pytest.fixture
def client(monkeypatch):
    from wi_common.config import get_settings

    monkeypatch.setattr(get_settings().security, "internal_service_token", "test-token")
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app), {"X-Service-Token": "test-token"}


@pytest.fixture
def user(monkeypatch):
    async def lookup(user_id):
        if user_id != USER:
            raise cc.UnknownUser(str(user_id))
        return SimpleNamespace(id=USER)

    async def wi_knows(user_id):
        return ""
    monkeypatch.setattr(cc, "_user", lookup)
    monkeypatch.setattr(cc, "_wi_knows", wi_knows)


def test_find_expert_needs_the_service_token(client):
    http, _ = client
    assert http.post("/internal/claude/find-expert", json={"user_id": str(USER), "question": "q?"}).status_code == 401


@pytest.mark.parametrize("path", ["about-me", "reminders"])
def test_only_experts_are_offered(client, path):
    http, headers = client
    assert http.post(f"/internal/claude/{path}", json={"user_id": str(USER)}, headers=headers).status_code == 404


def test_an_unknown_user_is_a_404(client, user):
    http, headers = client
    body = {"user_id": str(uuid.uuid4()), "question": "my dog ate grapes"}
    assert http.post("/internal/claude/find-expert", json=body, headers=headers).status_code == 404


def test_find_expert_returns_the_link(client, user, monkeypatch):
    async def result(user_id, question, **_):
        card = {"token": "tok123", "reason": "Fits", "profile": {"name": "Dr Meera Rao", "title": "Veterinarian"}}
        return SimpleNamespace(candidates=[card])

    monkeypatch.setattr(cc, "get_expert_result", result)
    monkeypatch.setattr(cc.get_settings().app, "web_service_url", "https://beta.getwi.app")
    http, headers = client
    data = http.post("/internal/claude/find-expert", json={"user_id": str(USER), "question": "my dog ate grapes"},
                     headers=headers).json()
    assert data == {"found": True, "name": "Dr Meera Rao", "title": "Veterinarian", "why": "Fits",
                    "link": "https://beta.getwi.app/expert/tok123"}


def test_find_expert_returns_wis_card_for_a_known_expert(client, user, monkeypatch):
    from wi_common.experts.catalog import EXPERTS
    expert = EXPERTS[0]

    async def result(user_id, question, **_):
        return SimpleNamespace(candidates=[{"token": "tok9", "expert_id": expert.id, "reason": "Fits"}])

    monkeypatch.setattr(cc, "get_expert_result", result)
    monkeypatch.setattr(cc.get_settings().app, "web_service_url", "https://beta.getwi.app")
    http, headers = client
    data = http.post("/internal/claude/find-expert", json={"user_id": str(USER), "question": "my dog ate grapes"},
                     headers=headers).json()
    # The same fields as Wi's WhatsApp expert card (whatsapp/cards/carousel_cards.py).
    assert data["name"] == expert.name and data["title"] == expert.title and data["why"] == "Fits"
    assert data["first_name"] == expert.first_name
    assert data["rating"] == expert.rating and data["price"] == expert.price and data["price_unit"] == expert.price_unit
    assert data["image_url"].startswith("https://beta.getwi.app/")
    assert data["link"] == "https://beta.getwi.app/expert/tok9"
    assert data["profile_link"] == "https://beta.getwi.app/expert/tok9/profile"


def test_find_expert_with_no_expert(client, user, monkeypatch):
    async def none(user_id, question, **_):
        return SimpleNamespace(candidates=[])

    monkeypatch.setattr(cc, "get_expert_result", none)
    http, headers = client
    data = http.post("/internal/claude/find-expert", json={"user_id": str(USER), "question": "what's 2+2"},
                     headers=headers).json()
    assert data == {"found": False}


def test_a_question_too_short_or_too_long_is_refused(client, user):
    http, headers = client
    for question in ("a", "x" * 1001):
        body = {"user_id": str(USER), "question": question}
        assert http.post("/internal/claude/find-expert", json=body, headers=headers).status_code == 422


def test_find_expert_uses_the_chat_and_what_is_known_and_keeps_it_with_the_link(client, user, monkeypatch):
    seen = {}

    async def result(user_id, question, *, decided=False, context="", keep=None):
        seen.update(context=context, keep=keep, decided=decided)
        return SimpleNamespace(candidates=[])

    async def wi_knows(user_id):
        return "- Vegetarian"

    monkeypatch.setattr(cc, "get_expert_result", result)
    monkeypatch.setattr(cc, "_wi_knows", wi_knows)
    http, headers = client
    body = {"user_id": str(USER), "question": "How do I prepare for system design interviews?",
            "conversation": "Has 6 weeks; weak on distributed caching.", "about_user": "Backend engineer, 8 years."}
    assert http.post("/internal/claude/find-expert", json=body, headers=headers).status_code == 200
    assert seen["decided"] is True                  # asked for help: always an expert, never "no expert needed"
    assert "What was discussed:\nHas 6 weeks" in seen["context"]
    assert "What their assistant knows about them:\nBackend engineer" in seen["context"]
    assert "What Wi remembers about them:\n- Vegetarian" in seen["context"]
    # Only what the assistant sent is kept with the link (Wi's own memory stays where it is).
    assert seen["keep"] == {"conversation": "Has 6 weeks; weak on distributed caching.",
                            "about_user": "Backend engineer, 8 years."}


def test_context_from_the_assistant_is_capped(client, user):
    http, headers = client
    body = {"user_id": str(USER), "question": "help me plan", "about_user": "x" * 6001}
    assert http.post("/internal/claude/find-expert", json=body, headers=headers).status_code == 422


def test_no_context_means_no_context_block():
    assert cc.expert_context("", " ", "") == ""
