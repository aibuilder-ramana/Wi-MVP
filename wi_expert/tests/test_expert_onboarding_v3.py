"""The expert sign-up from the "Wi Expert Onboarding" canvas (onboarding v3,
owner 2026-12-16), in the backend: after Google made the expert, the steps
come in order - name and city, a CV or not, the links (searched by
wi-super-root, then kept or edited), at least one expertise, the terms - and
finishing keeps only the expertise the expert picked. No about-you and no
prices. The browser side is wi_web_service/user_front app/expert.
"""
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from wi_common.db.models import Expert, ExpertExpertise, ExpertSource, TaxonomyDomain, TaxonomyExpertise
from wi_expert.config import get_settings
from wi_expert.expert_onboarding import rules, v3
from wi_expert.tests.support import client, live_db, requires_db, sign_in  # noqa: F401 - fixtures

V = rules.CURRENT_CONSENTS["IN"]["terms"]
P = rules.CURRENT_CONSENTS["IN"]["privacy_notice"]
FOUND = [{"url": "https://www.linkedin.com/in/priya-sharma", "label": "LinkedIn", "title": "Priya Sharma - Vet"},
         {"url": "https://medium.com/@priya", "label": "Medium", "title": "Notes on puppies"}]
ENRICHED = {"summary": "Priya is an experienced veterinarian.", "headline": "Veterinarian", "location": "Pune",
            "experience": ["Veterinarian, Pet Clinic, 2018-present"], "education": ["BVSc"],
            "skills": ["Small-animal care"], "certifications": [], "public_profiles": []}


@pytest.fixture
def on(monkeypatch):
    app = get_settings().app
    monkeypatch.setattr(app, "expert_onboarding_enabled", True)
    monkeypatch.setattr(app, "expert_onboarding_v2_enabled", True)
    monkeypatch.setattr(app, "expert_onboarding_v3_enabled", True)
    searched: list[tuple[str, str, str]] = []

    async def search(name, city, country, user_id):
        searched.append((name, city, country))
        return FOUND

    async def enrich(payload):
        return ENRICHED

    async def linkedin(*args):
        return {}

    monkeypatch.setattr(v3, "_search", search)
    monkeypatch.setattr(v3, "_enrich", enrich)
    monkeypatch.setattr(v3, "_linkedin_snapshot", linkedin)
    return searched


def _signed(live_db, client):  # noqa: F811
    """An expert as Google just made it (signin.py, v3: no consents yet)."""
    user = live_db.user()
    expert = live_db.add(Expert(user_id=user.id, market="IN", lifecycle="onboarding",
                                first_name="Priya", last_name="Sharma", email="priya@example.com"))
    return expert, sign_in(client, user.id)


def test_the_profile_text_is_the_cv_and_the_kept_links():
    text = v3.profile_text("CV: 12 years as a vet", {"city": "Pune", "links": FOUND})
    assert "CV: 12 years as a vet" in text and "LinkedIn: Priya Sharma - Vet" in text and "City: Pune" in text
    assert v3.profile_text(None, {"links": FOUND}).startswith("Public profiles the expert confirmed")
    assert v3.profile_text(None, None) == ""


@requires_db
def test_the_steps_come_in_the_canvas_order(live_db, client, on, monkeypatch):  # noqa: F811
    # Owner, 2026-12-18: name and city, CV, LinkedIn (guessed, then confirmed), websites,
    # then ONE search (the enrichment) - no second link search - review, links, expertise, terms.
    guessed: list[dict] = []

    async def guess(payload):
        guessed.append(payload)
        return [{"url": "https://www.linkedin.com/in/priya-sharma", "name": "Priya Sharma",
                 "headline": "Veterinarian", "source": "search", "match": "strong"}]

    monkeypatch.setattr(v3, "_guess", guess)
    expert, signed = _signed(live_db, client)
    body = signed.get("/api/me/expert").json()
    assert body["next_action"] == "confirm_identity" and body["features"]["onboarding_v3"] is True

    body = signed.put("/api/me/expert/identity", json={"first_name": "Priya", "last_name": "S", "city": "Pune"}).json()
    assert body["next_action"] == "add_cv" and body["identity"]["last_name"] == "S"

    body = signed.post("/api/me/expert/cv/skip").json()
    assert body["next_action"] == "linkedin" and body["onboarding"]["cv_skipped"] is True

    body = signed.post("/api/me/expert/linkedin/guess").json()
    assert guessed[0]["name"] == "Priya S" and guessed[0]["city"] == "Pune" and guessed[0]["resume_text"] == ""
    assert body["onboarding"]["linkedin_candidates"][0]["match"] == "strong" and body["next_action"] == "linkedin"

    body = signed.put("/api/me/expert/linkedin", json={"has_linkedin": True, "source": "picked",
                                                       "linkedin_url": "https://www.linkedin.com/in/priya-sharma"}).json()
    assert body["next_action"] == "add_websites" and body["onboarding"]["linkedin_source"] == "picked"

    body = signed.put("/api/me/expert/websites", json={"links": [{"url": "https://priya.vet", "label": "Website"}]}).json()
    assert body["next_action"] == "enrich_about_you" and body["onboarding"]["websites"][0]["url"] == "https://priya.vet"

    body = signed.post("/api/me/expert/about-you/enrich").json()
    assert body["next_action"] == "review_about_you" and body["about_you"]["details"]["headline"] == "Veterinarian"
    # The links screen shows what the one search found, the expert's own site first; no second search.
    assert body["onboarding"]["links_found"][0]["url"] == "https://priya.vet" and on == []

    body = signed.put("/api/me/expert/about-you/enriched", json={**ENRICHED, "summary": "Edited and approved."}).json()
    assert body["next_action"] == "review_links" and body["about_you"]["answer"] == "Edited and approved."

    kept = [FOUND[0], {"url": "https://priya.vet", "label": "Website", "title": ""}]
    body = signed.put("/api/me/expert/links", json={"links": kept}).json()
    assert body["next_action"] == "choose_expertise" and [x["url"] for x in body["onboarding"]["links"]] == \
        ["https://www.linkedin.com/in/priya-sharma", "https://priya.vet"]

    # Back and Continue without changing anything (owner, 2026-12-18): they carry on where they were.
    assert signed.put("/api/me/expert/websites", json={"links": [{"url": "https://priya.vet", "label": "Website"}]}
                      ).json()["next_action"] == "choose_expertise"
    assert signed.put("/api/me/expert/linkedin", json={"has_linkedin": True, "source": "picked",
                      "linkedin_url": "https://www.linkedin.com/in/priya-sharma"}).json()["next_action"] == "choose_expertise"

    live_db.add(TaxonomyDomain(id="pet_care", name="Pet care"),
                TaxonomyExpertise(id="veterinarian", domain_id="pet_care", name="Veterinarian", describe="A vet."),
                TaxonomyExpertise(id="groomer", domain_id="pet_care", name="Groomer", describe="A groomer."))
    live_db.add(ExpertExpertise(expert_id=expert.id, expertise_id="veterinarian", title="Vet", status="proposed"),
                ExpertExpertise(expert_id=expert.id, expertise_id="groomer", title="Groomer", status="proposed"))
    assert signed.get("/api/me/expert").json()["next_action"] == "choose_expertise"   # proposed is not chosen
    body = signed.patch("/api/me/expert/expertises/veterinarian", json={"status": "confirmed"}).json()
    assert body["next_action"] == "accept_terms"

    signed.post("/api/me/expert/consents", json={"kind": "terms", "version": V})
    body = signed.post("/api/me/expert/consents", json={"kind": "privacy_notice", "version": P}).json()
    assert body["next_action"] == "complete"

    body = signed.post("/api/me/expert/complete").json()
    assert body["lifecycle"] == "silver" and body["next_action"] == "none"
    assert body["public_slug"] == "priya-s"     # bare handle for /@priya-s
    statuses = {row.expertise_id: row.status for row in live_db.scalars(select(ExpertExpertise))}
    assert statuses == {"veterinarian": "confirmed", "groomer": "not_me"}    # only what they picked
    # Default prices until the expert sets their own (owner, 2026-12-19): India in rupees.
    prices = {(o["duration_minutes"], o["price_minor"], o["currency"]) for o in body["offerings"]}
    assert prices == {(30, 425_000, "INR"), (60, 850_000, "INR")}
    # Default hours too (owner, 2026-12-20): Monday to Friday, 9-17 in their own zone.
    from wi_common.db.models import ExpertAvailability
    hours = live_db.get(ExpertAvailability, expert.id)
    assert hours.windows == [[[540, 1020]]] * 5 + [[], []] and hours.weekdays == 0b0011111
    assert hours.min_notice_minutes == 120 and hours.horizon_days == 14 and not hours.paused
    assert hours.timezone == "Asia/Kolkata"                                   # an Indian expert, no zone of their own


@requires_db
def test_a_cv_counts_without_skipping_and_finishing_early_is_refused(live_db, client, on):  # noqa: F811
    expert, signed = _signed(live_db, client)
    signed.put("/api/me/expert/identity", json={"first_name": "Priya", "city": "Pune"})
    live_db.add(ExpertSource(expert_id=expert.id, kind="resume", file_name="cv.pdf", text="CV",
                             extracted_at=datetime.now(UTC)))
    assert signed.get("/api/me/expert").json()["next_action"] == "linkedin"      # a CV counts as the CV step
    signed.put("/api/me/expert/linkedin", json={"has_linkedin": False})
    signed.put("/api/me/expert/websites", json={"links": []})
    signed.post("/api/me/expert/about-you/enrich")
    signed.put("/api/me/expert/about-you/enriched", json=ENRICHED)
    assert signed.get("/api/me/expert").json()["next_action"] == "review_links"
    refused = signed.post("/api/me/expert/complete")
    assert refused.status_code == 422 and refused.json()["detail"]["missing"] == ["review_links"]


@requires_db
def test_a_failed_search_finds_nothing_and_links_can_be_empty(live_db, client, on, monkeypatch):  # noqa: F811
    async def down(*args):
        raise v3.httpx.ConnectError("down")

    monkeypatch.setattr(v3, "_enrich", down)
    _, signed = _signed(live_db, client)
    signed.put("/api/me/expert/identity", json={"first_name": "Priya", "city": "Pune"})
    signed.post("/api/me/expert/cv/skip")
    signed.put("/api/me/expert/linkedin", json={"has_linkedin": False})
    signed.put("/api/me/expert/websites", json={"links": []})
    body = signed.post("/api/me/expert/about-you/enrich").json()           # the one search fails: nothing found
    assert body["onboarding"]["links_found"] == [] and body["next_action"] == "review_about_you"
    signed.put("/api/me/expert/about-you/enriched", json=ENRICHED)
    body = signed.put("/api/me/expert/links", json={"links": []}).json()
    assert body["next_action"] == "choose_expertise"                    # "carry on without"


@requires_db
def test_a_link_must_be_a_web_address(live_db, client, on):  # noqa: F811
    _, signed = _signed(live_db, client)
    for bad in ("not a link", "ftp://x.test/a", "javascript:alert(1)"):
        assert signed.put("/api/me/expert/links", json={"links": [{"url": bad}]}).status_code == 422


@requires_db
def test_with_v3_off_its_routes_are_absent(live_db, client, monkeypatch):  # noqa: F811
    app = get_settings().app
    monkeypatch.setattr(app, "expert_onboarding_enabled", True)
    monkeypatch.setattr(app, "expert_onboarding_v2_enabled", True)
    monkeypatch.setattr(app, "expert_onboarding_v3_enabled", False)
    _, signed = _signed(live_db, client)
    assert signed.put("/api/me/expert/identity", json={"first_name": "P", "city": "Pune"}).status_code == 404
    assert signed.get("/api/me/expert").json()["onboarding"] is None


@requires_db
def test_google_makes_the_v3_expert_without_terms(live_db, client, on):  # noqa: F811
    from wi_common.db.models import ExpertConsent, GoogleConnection

    user = live_db.user()
    connection = live_db.add(GoogleConnection(user_id=user.id, google_email="priya@example.com", google_subject_id="g-1",
                                              encrypted_refresh_token="x", granted_scopes=[]))
    response = client.post("/internal/experts/signin", json={
        "user_id": str(user.id), "google_connection_id": str(connection.id), "tz": "Asia/Kolkata",
        "first_name": "Priya", "last_name": "Sharma", "email": "priya@example.com",
        "avatar_url": None, "google_sub": "g-1"})
    assert response.status_code == 200 and response.json()["next_action"] == "confirm_identity"
    assert live_db.scalars(select(ExpertConsent)) == []
    assert uuid.UUID(response.json()["id"])


@requires_db
def test_a_wi_user_becoming_an_expert_starts_with_the_city_wi_knows(live_db, client, on):  # noqa: F811
    # Owner, 2026-12-17: the sign-up picks up what the account already has.
    from wi_common.db.models import GoogleConnection

    user = live_db.user(location_area="Indiranagar", location_city="Bengaluru")
    connection = live_db.add(GoogleConnection(user_id=user.id, google_email="priya@example.com", google_subject_id="g-2",
                                              encrypted_refresh_token="x", granted_scopes=[]))
    response = client.post("/internal/experts/signin", json={
        "user_id": str(user.id), "google_connection_id": str(connection.id), "tz": "Asia/Kolkata",
        "first_name": "Priya", "last_name": "Sharma", "email": "priya@example.com",
        "avatar_url": None, "google_sub": "g-2"})
    assert response.status_code == 200
    # Only the city: never the area.
    assert response.json()["onboarding"]["city"] == "Bengaluru"
    assert "Indiranagar" not in response.text



@requires_db
def test_a_guess_that_finds_nothing_or_fails_still_lets_them_paste_or_skip(live_db, client, on, monkeypatch):  # noqa: F811
    import httpx

    async def down(payload):
        raise httpx.ConnectError("no super-root")

    monkeypatch.setattr(v3, "_guess", down)
    _, signed = _signed(live_db, client)
    signed.put("/api/me/expert/identity", json={"first_name": "Priya", "city": "Pune"})
    signed.post("/api/me/expert/cv/skip")
    body = signed.post("/api/me/expert/linkedin/guess").json()
    assert body["onboarding"]["linkedin_guessed"] is True and body["onboarding"]["linkedin_candidates"] == []
    body = signed.put("/api/me/expert/linkedin", json={"has_linkedin": False}).json()
    assert body["next_action"] == "add_websites"


@requires_db
def test_going_back_and_changing_an_answer_runs_the_one_search_again(live_db, client, on, monkeypatch):  # noqa: F811
    # Owner, 2026-12-18: Back on every step; what the search found must follow a changed answer.
    async def guess(payload):
        return []

    monkeypatch.setattr(v3, "_guess", guess)
    _, signed = _signed(live_db, client)
    signed.put("/api/me/expert/identity", json={"first_name": "Priya", "last_name": "S", "city": "Pune"})
    signed.post("/api/me/expert/cv/skip")
    signed.put("/api/me/expert/linkedin", json={"has_linkedin": False, "source": "pasted", "linkedin_url": ""})
    signed.put("/api/me/expert/websites", json={"links": []})
    signed.post("/api/me/expert/about-you/enrich")
    signed.put("/api/me/expert/about-you/enriched", json=ENRICHED)
    assert signed.get("/api/me/expert").json()["next_action"] == "review_links"

    body = signed.put("/api/me/expert/websites", json={"links": [{"url": "https://priya.vet", "label": "Website"}]}).json()
    assert body["next_action"] == "enrich_about_you" and body["onboarding"]["about_you_reviewed"] is False
    signed.post("/api/me/expert/about-you/enrich")
    body = signed.put("/api/me/expert/linkedin", json={"has_linkedin": True, "source": "pasted",
                                                       "linkedin_url": "https://www.linkedin.com/in/priya-sharma"}).json()
    assert body["next_action"] == "enrich_about_you"


@requires_db
def test_a_signed_up_expert_edits_about_you_from_edit_profile(live_db, client, on):  # noqa: F811
    # Owner, 2026-12-18: Edit profile has the search's fields; an expert who signed up before
    # the search existed can still save them. In the sign-up it still waits for the search.
    expert, signed = _signed(live_db, client)
    assert signed.put("/api/me/expert/about-you/enriched", json=ENRICHED).status_code == 409
    live_db.sql("UPDATE experts SET lifecycle = 'silver' WHERE id = :id", id=expert.id)
    body = signed.put("/api/me/expert/about-you/enriched", json={**ENRICHED, "skills": ["Surgery"]}).json()
    assert body["about_you"]["details"]["skills"] == ["Surgery"]
