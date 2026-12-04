"""What the Claude connector can do on wi-super-root (claude_connector.py and
its /internal/claude/* routes): only with the service token, only for a
real user, the reminders envelope passed through unchanged, and never the
user's phone, email or Google account in about_me."""
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from wi_nudges.schemas import NudgeReply, NudgeStatus
from wi_super_root import claude_connector as cc
from wi_super_root import internal_api as api

USER = uuid.uuid4()
PERSON = SimpleNamespace(id=USER, name="Asha", phone_number="+919800000000", email="asha@example.com",
                         invite_code="abc123")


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
        return PERSON
    monkeypatch.setattr(cc, "_user", lookup)


@pytest.mark.parametrize("path", ["about-me", "reminders", "find-expert"])
def test_every_route_needs_the_service_token(client, path):
    http, _ = client
    assert http.post(f"/internal/claude/{path}", json={"user_id": str(USER)}).status_code == 401


def test_an_unknown_user_is_a_404(client, user):
    http, headers = client
    assert http.post("/internal/claude/about-me", json={"user_id": str(uuid.uuid4())}, headers=headers).status_code == 404


def test_about_me_never_shares_phone_email_or_google(client, user, monkeypatch):
    async def tz(user_id, phone):
        return "Asia/Kolkata", "phone"

    async def identity(user_id, tz_name):
        return SimpleNamespace(text=lambda: "Lives in: Indiranagar, Bangalore, India\nTime zone: Asia/Kolkata")

    async def saved(user_id):
        return [SimpleNamespace(text="Vegetarian")], [SimpleNamespace(text="Has a dog called Bruno")]

    import wi_super_root.agent.tools.user.about_me_tool as about_me_tool
    monkeypatch.setattr(cc, "resolve_timezone", tz)
    monkeypatch.setattr(cc.user_identity, "load", identity)
    monkeypatch.setattr(about_me_tool, "_saved", saved)
    http, headers = client
    text = http.post("/internal/claude/about-me", json={"user_id": str(USER)}, headers=headers).json()["text"]
    assert "Name: Asha" in text and "Bangalore" in text and "Vegetarian" in text and "Bruno" in text
    for private in ("+919800000000", "asha@example.com", "abc123", "Google"):
        assert private not in text


def test_reminders_pass_the_envelope_to_wi_nudges(client, user, monkeypatch):
    seen = {}

    async def handle(ctx, command, llm_complete=None):
        seen.update(ctx=ctx, command=command)
        return NudgeReply(status=NudgeStatus.COMPLETED, text="Done - I'll remind you tomorrow at 9:00 to call mom.")

    monkeypatch.setattr(cc, "handle_command", handle)
    monkeypatch.setattr(cc.get_data_access_settings().feature_flags.__class__, "nudges_enabled_for", lambda self, p: True)
    http, headers = client
    body = {"user_id": str(USER), "action": "create", "request": "remind me to call mom tomorrow at 9am",
            "title": "call mom", "when_text": "tomorrow at 9am", "request_id": "r1"}
    reply = http.post("/internal/claude/reminders", json=body, headers=headers).json()
    assert reply["text"].startswith("Done") and reply["status"] == "completed"
    ctx, command = seen["ctx"], seen["command"]
    assert ctx.user_id == USER and ctx.from_number == "+919800000000" and ctx.inbound_message_id == "claude:r1"
    assert ctx.now.tzinfo == UTC and ctx.now <= datetime.now(UTC)
    assert (command.action, command.title, command.when_text) == ("create", "call mom", "tomorrow at 9am")


def test_reminders_off_for_the_number_says_so(client, user, monkeypatch):
    monkeypatch.setattr(cc.get_data_access_settings().feature_flags.__class__, "nudges_enabled_for", lambda self, p: False)
    http, headers = client
    body = {"user_id": str(USER), "action": "list", "request": "list", "request_id": "r2"}
    assert "aren't available" in http.post("/internal/claude/reminders", json=body, headers=headers).json()["text"]


def test_a_failure_in_reminders_never_reads_as_done(client, user, monkeypatch):
    async def broken(ctx, command, llm_complete=None):
        raise RuntimeError("db down")

    monkeypatch.setattr(cc, "handle_command", broken)
    monkeypatch.setattr(cc.get_data_access_settings().feature_flags.__class__, "nudges_enabled_for", lambda self, p: True)
    http, headers = client
    body = {"user_id": str(USER), "action": "cancel", "request": "cancel 3", "target_text": "3", "request_id": "r3"}
    assert "nothing was changed" in http.post("/internal/claude/reminders", json=body, headers=headers).json()["text"]


def test_only_known_reminder_actions_are_accepted(client, user):
    http, headers = client
    body = {"user_id": str(USER), "action": "settings", "request": "stop messaging me", "request_id": "r4"}
    assert http.post("/internal/claude/reminders", json=body, headers=headers).status_code == 422


def test_find_expert_returns_the_link(client, user, monkeypatch):
    async def result(user_id, question):
        card = {"token": "tok123", "reason": "Fits", "profile": {"name": "Dr Meera Rao", "title": "Veterinarian"}}
        return SimpleNamespace(candidates=[card])

    monkeypatch.setattr(cc, "get_expert_result", result)
    monkeypatch.setattr(cc.get_settings().app, "web_service_url", "https://beta.getwi.app")
    http, headers = client
    data = http.post("/internal/claude/find-expert", json={"user_id": str(USER), "question": "my dog ate grapes"},
                     headers=headers).json()
    assert data == {"found": True, "name": "Dr Meera Rao", "title": "Veterinarian", "why": "Fits",
                    "link": "https://beta.getwi.app/expert/tok123"}


def test_find_expert_with_no_expert(client, user, monkeypatch):
    async def none(user_id, question):
        return SimpleNamespace(candidates=[])

    monkeypatch.setattr(cc, "get_expert_result", none)
    http, headers = client
    data = http.post("/internal/claude/find-expert", json={"user_id": str(USER), "question": "what's 2+2"},
                     headers=headers).json()
    assert data == {"found": False}
