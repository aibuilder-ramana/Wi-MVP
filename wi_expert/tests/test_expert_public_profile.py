"""The expert's public page (wi_expert/expert_chats/public_profile.py): open to
anyone with the link, only for a finished, unblocked expert, and only the
public profile, the expert's own links and a few open times."""
import uuid

import pytest

from wi_expert.config import get_settings
from wi_expert.expert_chats import starters
from wi_expert.tests.support import client, live_db, requires_db  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_chats_open import _seed


@pytest.fixture(autouse=True)
def model(monkeypatch):
    """Stands in for the model that writes the starter questions (starters.py): none by default."""
    calls: list[str] = []
    reply: dict = {"value": ([], None)}

    async def write(user_id, profile):
        calls.append(profile.name)
        if isinstance(reply["value"], Exception):
            raise reply["value"]
        return reply["value"]

    monkeypatch.setattr(starters, "_write", write)
    return type("Model", (), {"calls": calls, "reply": reply})


@pytest.fixture
def chats_on(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", True)


@requires_db
def test_the_page_is_a_404_while_chats_are_off(live_db, client):
    expert_id = _seed(live_db)
    assert client.get(f"/api/public/experts/{expert_id}").status_code == 404


@requires_db
def test_anyone_sees_the_public_profile_without_signing_in(live_db, client, chats_on):
    expert_id = _seed(live_db)
    live_db.sql("UPDATE experts SET onboarding = '{\"links\": [{\"url\": \"https://example.com/me\", "
                "\"label\": \"Website\", \"title\": \"My site\"}, {\"url\": \"javascript:alert(1)\", \"label\": \"x\"}]}'")
    response = client.get(f"/api/public/experts/{expert_id}")
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(expert_id) and body["profile"]["name"]
    # Only http(s) links, as the expert kept them.
    assert body["links"] == [{"url": "https://example.com/me", "label": "Website", "title": "My site"}]
    # Never the private parts.
    text = response.text
    for private in ("email", "phone", "consents", "identity_check", "documents"):
        assert private not in text
    # No availability saved: no open times, and no zone.
    assert body["open_times"] == [] and body["timezone"] is None


@requires_db
@pytest.mark.parametrize("sql", [
    "UPDATE experts SET lifecycle='onboarding'",
    "UPDATE experts SET blocked_reason='fraud'",
])
def test_an_unfinished_or_blocked_expert_has_no_page(live_db, client, chats_on, sql):
    expert_id = _seed(live_db)
    live_db.sql(sql)
    assert client.get(f"/api/public/experts/{expert_id}").status_code == 404


@requires_db
def test_an_unknown_or_malformed_id_is_a_404(live_db, client, chats_on):
    _seed(live_db)
    assert client.get(f"/api/public/experts/{uuid.uuid4()}").status_code == 404
    assert client.get("/api/public/experts/not-an-id").status_code == 404



@requires_db
def test_links_are_linkedin_then_own_website_then_what_wi_found(live_db, client, chats_on):  # noqa: F811
    # Owner, 2026-12-19: LinkedIn first (any we have), then the expert's own website, then the rest.
    expert_id = _seed(live_db)
    ob = """{"links": [{"url": "https://village.ai/person/x", "label": "Village", "title": "x"},
                       {"url": "https://www.linkedin.com/in/found", "label": "LinkedIn", "title": "x"}],
             "websites": [{"url": "https://example.com/me", "label": "", "title": ""}]}"""
    live_db.sql("UPDATE experts SET onboarding = CAST(:ob AS jsonb)", ob=ob)
    urls = [x["url"] for x in client.get(f"/api/public/experts/{expert_id}").json()["links"]]
    assert urls == ["https://www.linkedin.com/in/found", "https://example.com/me", "https://village.ai/person/x"]
    # The LinkedIn the expert entered wins over a found one; only one LinkedIn is listed.
    live_db.sql("UPDATE experts SET onboarding = onboarding || '{\"linkedin_url\": \"https://www.linkedin.com/in/mine\"}'::jsonb")
    urls = [x["url"] for x in client.get(f"/api/public/experts/{expert_id}").json()["links"]]
    assert urls == ["https://www.linkedin.com/in/mine", "https://example.com/me", "https://village.ai/person/x"]
    # No LinkedIn and no website: what Wi found.
    live_db.sql("""UPDATE experts SET onboarding = '{"links": [{"url": "https://village.ai/person/x"}]}'::jsonb""")
    urls = [x["url"] for x in client.get(f"/api/public/experts/{expert_id}").json()["links"]]
    assert urls == ["https://village.ai/person/x"]


@requires_db
def test_the_page_is_found_by_the_experts_name_too(live_db, client, chats_on):
    # Owner, 2026-12-18: /experts/p/gourav-singal; links by id keep working.
    expert_id = _seed(live_db)
    live_db.sql("UPDATE experts SET public_slug = 'priya-sharma'")
    body = client.get("/api/public/experts/priya-sharma").json()
    assert body["id"] == str(expert_id) and body["slug"] == "priya-sharma"
    assert client.get("/api/public/experts/Priya-Sharma").json()["id"] == str(expert_id)
    assert client.get(f"/api/public/experts/{expert_id}").json()["slug"] == "priya-sharma"
    assert client.get("/api/public/experts/priya-sharma-2").status_code == 404


@requires_db
def test_the_card_line_starters_full_address_and_times_per_call_length(live_db, client, chats_on, monkeypatch):
    # The Wi card and the desktop page (Claude Design, 2026-12-19).
    monkeypatch.setattr(get_settings().app, "public_base_url", "https://beta.getwi.app")
    expert_id = _seed(live_db)
    live_db.sql("UPDATE experts SET public_slug = 'priya-sharma'")
    body = client.get(f"/api/public/experts/{expert_id}").json()
    # Nothing saved: no line (the card says "Scan to ask me a question") and no list.
    assert body["ask_me"] is None and body["starter_questions"] == []
    assert body["public_url"] == "https://beta.getwi.app/experts/p/priya-sharma"
    live_db.sql("""UPDATE experts SET profile = profile || '{"ask_me": "which AI projects are worth funding",
                   "starter_questions": ["Is my idea fundable?", " ", "How do I price a pilot?"]}'::jsonb""")
    live_db.sql("""INSERT INTO expert_availability (expert_id, weekdays, start_minute, end_minute, max_per_day,
                   min_notice_minutes, timezone, gap_minutes, horizon_days, paused, created_at, updated_at)
                   VALUES (:id, 127, 540, 1080, 5, 120, 'UTC', 0, 14, false, now(), now())""", id=expert_id)
    body = client.get(f"/api/public/experts/{expert_id}").json()
    assert body["ask_me"] == "which AI projects are worth funding"
    assert body["starter_questions"] == ["Is my idea fundable?", "How do I price a pilot?"]
    lengths = {o["duration_minutes"] for o in body["profile"]["offerings"]}
    assert set(body["open_times_by_length"]) == {str(n) for n in lengths} | {str(body["open_minutes"])}
    assert body["open_times"] == body["open_times_by_length"][str(body["open_minutes"])]


@requires_db
def test_the_model_writes_the_starters_once_per_profile(live_db, client, chats_on, model):
    # Owner, 2026-12-19: the questions come from the expert's profile, the ones that lead to a call.
    expert_id = _seed(live_db)
    model.reply["value"] = (["Which AI projects should we fund first?", "Is our data ready for AI?"],
                            "which AI projects are worth funding")
    body = client.get(f"/api/public/experts/{expert_id}").json()
    assert body["starter_questions"] == ["Which AI projects should we fund first?", "Is our data ready for AI?"]
    assert body["ask_me"] == "which AI projects are worth funding"
    client.get(f"/api/public/experts/{expert_id}")
    assert len(model.calls) == 1  # kept: later visits don't call the model
    live_db.sql("UPDATE experts SET profile = profile || '{\"headline\": \"A new headline\"}'::jsonb")
    client.get(f"/api/public/experts/{expert_id}")
    assert len(model.calls) == 2  # a changed profile writes them again


@requires_db
def test_the_experts_own_questions_win_and_a_failure_is_not_retried_each_visit(live_db, client, chats_on, model):
    expert_id = _seed(live_db)
    model.reply["value"] = RuntimeError("provider down")
    body = client.get(f"/api/public/experts/{expert_id}").json()
    assert body["starter_questions"] == [] and body["ask_me"] is None
    client.get(f"/api/public/experts/{expert_id}")
    assert len(model.calls) == 1
    live_db.sql("""UPDATE experts SET profile = profile || '{"ask_me": "about pilots",
                   "starter_questions": ["Is my pilot priced right?"]}'::jsonb""")
    body = client.get(f"/api/public/experts/{expert_id}").json()
    assert body["starter_questions"] == ["Is my pilot priced right?"] and body["ask_me"] == "about pilots"


def test_the_models_reply_is_cleaned():
    questions, ask = starters.clean({"questions": ["  Is our  data ready?", "is our data ready?", "Short",
                                                   "How should we hire our first ML engineer", "x" * 200],
                                     "ask_me": "Ask me Which AI projects are worth funding?"})
    assert questions == ["Is our data ready?", "How should we hire our first ML engineer?"]
    assert ask == "which AI projects are worth funding"
