"""The expert's public page (wi_expert/expert_chats/public_profile.py): open to
anyone with the link, only for a finished, unblocked expert, and only the
public profile, the expert's own links and a few open times."""
import uuid

import pytest

from wi_expert.config import get_settings
from wi_expert.tests.support import client, live_db, requires_db  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_chats_open import _seed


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
def test_a_linkedin_link_shows_only_once_verified(live_db, client, chats_on):  # noqa: F811
    # Owner, 2026-12-18: anyone could paste someone else's LinkedIn; it stays off the public page until verified.
    expert_id = _seed(live_db)
    links = ('[{"url": "https://www.linkedin.com/in/someone", "label": "LinkedIn", "title": "x"},'
             ' {"url": "https://example.com/me", "label": "Website", "title": "Site"}]')
    live_db.sql("UPDATE experts SET onboarding = jsonb_build_object('links', CAST(:links AS jsonb))", links=links)
    urls = [x["url"] for x in client.get(f"/api/public/experts/{expert_id}").json()["links"]]
    assert urls == ["https://example.com/me"]
    live_db.sql("UPDATE experts SET onboarding = onboarding || jsonb_build_object('linkedin_verified', true)")
    urls = [x["url"] for x in client.get(f"/api/public/experts/{expert_id}").json()["links"]]
    assert urls == ["https://www.linkedin.com/in/someone", "https://example.com/me"]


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
