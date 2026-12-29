"""The profile an assistant (Claude, ChatGPT) sends through Wi's connector
after the user approved it (agent/memory/user_profile_imports.py, /internal/claude/profile
and /internal/claude/save-profile). The model check is faked: no live calls."""
import json
import uuid
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from wi_common.db.models import UserMemory, UserPreference, UserProfileImport
from wi_super_root import claude_connector as cc
from wi_super_root import internal_api as api
from wi_super_root.agent.memory import user_profile_imports as imported
from wi_super_root.agent.tools.user.about_me_tool import describe_imports
from wi_super_root.tests._pg import add_user, bound_database, needs_db


def _item(reason="ok", place="memory", text="", key="", importance=5, triggers=()):
    return {"reason": reason, "place": place, "text": text, "key": key, "importance": importance,
            "triggers": list(triggers)}


def test_an_item_the_model_skipped_is_not_saved():
    raw = json.dumps({"summary": "Builds getWi.", "items": [_item(text="Vegetarian", key="diet", place="preference")]})
    checked = imported.parse_checked(raw, 2)
    assert checked.summary == "Builds getWi."
    assert [s.ok for s in checked.items] == [True, False]


def test_the_summary_is_capped():
    checked = imported.parse_checked(json.dumps({"summary": "x" * 9000, "items": []}), 0)
    assert len(checked.summary) == imported.SUMMARY_MAX


def test_the_summary_reads_as_approved_in_that_assistant():
    row = UserProfileImport(source="chatgpt", summary="Backend engineer.\n\nBuilds getWi.")
    row.updated_at = datetime(2026, 12, 5, tzinfo=UTC)
    lines = describe_imports([row])
    assert lines[0] == "About them, from ChatGPT (they approved sending it, 05 December 2026):"
    assert lines[1:] == ["  Backend engineer.", "  Builds getWi."]


# --- internal API ---------------------------------------------------------------------------------------------

USER = uuid.uuid4()


@pytest.fixture
def client(monkeypatch):
    from wi_common.config import get_settings

    monkeypatch.setattr(get_settings().security, "internal_service_token", "test-token")

    async def lookup(user_id):
        if user_id != USER:
            raise cc.UnknownUser(str(user_id))

    monkeypatch.setattr(cc, "_user", lookup)
    app = FastAPI()
    app.include_router(api.router)
    return TestClient(app), {"X-Service-Token": "test-token"}


def test_save_profile_needs_the_service_token(client):
    http, _ = client
    body = {"user_id": str(USER), "summary": "x", "items": []}
    assert http.post("/internal/claude/save-profile", json=body).status_code == 401


def test_an_empty_profile_is_refused(client):
    http, headers = client
    body = {"user_id": str(USER), "summary": " ", "items": ["  "]}
    assert http.post("/internal/claude/save-profile", json=body, headers=headers).status_code == 400


def test_an_unknown_user_cannot_save(client):
    http, headers = client
    body = {"user_id": str(uuid.uuid4()), "summary": "x", "items": []}
    assert http.post("/internal/claude/save-profile", json=body, headers=headers).status_code == 404


def test_save_profile_reports_what_was_and_wasnt_saved(client, monkeypatch):
    async def save(user_id, source, summary, items):
        assert (user_id, source, summary, items) == (USER, "claude", "About Asha.", ["Vegetarian", "PIN 1234"])
        return imported.Result(True, ["Vegetarian"], [{"item": "PIN 1234", "why": "sensitive"}])

    monkeypatch.setattr(imported, "save", save)
    http, headers = client
    body = {"user_id": str(USER), "source": "claude", "summary": "About Asha.", "items": ["Vegetarian", "PIN 1234"]}
    data = http.post("/internal/claude/save-profile", json=body, headers=headers).json()
    assert data == {"summary_saved": True, "saved": ["Vegetarian"],
                    "not_saved": [{"item": "PIN 1234", "why": "sensitive"}]}


def test_get_my_profile_has_place_time_zone_and_background(client, monkeypatch):
    """Owner, 2026-12-29: ChatGPT's "Get my profile" - what Wi knows about them: area and city (never a
    street), time zone, LinkedIn background and approved "about me", preferences and memories."""
    from wi_super_root.agent.memory import user_attributes

    async def place(user_id):
        return user_attributes.Location("Koramangala", "Bengaluru", "India")

    async def zone(user_id):
        return "Asia/Kolkata"

    async def background(user_id):
        return "Works as a backend engineer on AI systems."

    async def current(user_id, source):
        assert (user_id, source) == (USER, "chatgpt")
        return {"preferences": ["Short answers"], "memories": ["Vegetarian"],
                "summary_from_this_assistant": None, "summary_updated": None}

    monkeypatch.setattr(user_attributes, "stored_location", place)
    monkeypatch.setattr(user_attributes, "stored_timezone", zone)
    monkeypatch.setattr(user_attributes, "background", background)
    monkeypatch.setattr(imported, "current", current)
    http, headers = client
    data = http.post("/internal/claude/profile", json={"user_id": str(USER), "source": "chatgpt"}, headers=headers).json()
    assert data["location"] == "Koramangala, Bengaluru, India" and data["time_zone"] == "Asia/Kolkata"
    assert data["background"].startswith("Works as a backend engineer")
    assert data["preferences"] == ["Short answers"] and data["memories"] == ["Vegetarian"]


# --- with a database ------------------------------------------------------------------------------------------

@needs_db
async def test_save_then_read_back_with_sensitive_items_dropped(monkeypatch):
    async def check(summary, items, saved, *, user_id):
        return imported.Checked(summary.replace(" PIN 1234", ""), (
            imported.parse_shape(json.dumps(_item(place="preference", text="Vegetarian", key="diet"))),
            imported.parse_shape(json.dumps(_item(text="Builds getWi", key="project:getwi", triggers=["getWi"]))),
            imported.parse_shape(json.dumps(_item(reason="sensitive"))),
        )[:len(items)])

    monkeypatch.setattr(imported, "check", check)
    async with bound_database(UserPreference, UserMemory, UserProfileImport) as db:
        user_id = await add_user(db)
        result = await imported.save(user_id, "claude", "Asha builds getWi. PIN 1234",
                                     ["Vegetarian", "Builds getWi", "PIN 1234"])
        assert result.summary_saved and result.saved == ["Vegetarian", "Builds getWi"]
        assert result.skipped == [{"item": "PIN 1234", "why": "sensitive"}]

        now = await imported.current(user_id, "claude")
        assert now["preferences"] == ["Vegetarian"] and now["memories"] == ["Builds getWi"]
        assert now["summary_from_this_assistant"] == "Asha builds getWi."
        async with db.session() as session:                                   # P11: traced to the import
            [row] = (await session.execute(select(UserProfileImport))).scalars().all()
            refs = {*(await session.execute(select(UserPreference.source_ref))).scalars(),
                    *(await session.execute(select(UserMemory.source_ref))).scalars()}
        assert refs == {str(row.id)}
        assert (await imported.current(user_id, "chatgpt"))["summary_from_this_assistant"] is None

        await imported.save(user_id, "claude", "Asha builds getWi and SlazySloth.", ["Vegetarian"])
        assert (await imported.current(user_id, "claude"))["summary_from_this_assistant"] == \
            "Asha builds getWi and SlazySloth."                                   # replaced, one per assistant
