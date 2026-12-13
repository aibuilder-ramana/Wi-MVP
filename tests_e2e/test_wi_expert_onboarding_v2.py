"""The expert onboarding v2 chain, end to end (D42/V05): Google sign-in in
wi-web-service (mock mode) → the real wi-expert app behind the gate → the short
flow → finished as verified, bookable and offerable → signing in again.

A real Postgres; wi-web-service and wi-expert both run in-process (the gate
calls wi-expert over an ASGI transport, so the service token, the user header
and the route table are the real ones). Faked at the outside edges only: Google
(mock sign-in), the LinkedIn connector and the model."""
import httpx
import pytest
from sqlalchemy import select

from wi_common.config import get_settings as common_settings
from wi_common.db.models import (
    Expert,
    ExpertConsent,
    ExpertExpertise,
    GoogleConnection,
    TaxonomyDomain,
    TaxonomyExpertise,
    User,
)
from wi_common.tests.test_web_live_db import client, live_db, requires_db  # noqa: F401 - fixtures
from wi_expert import main as expert_main
from wi_expert.config import get_settings as expert_settings
from wi_expert.expert_onboarding import ai, rules
from wi_expert.expert_onboarding import router as onboarding_router
from wi_web_service.auth import session
from wi_web_service.config import get_settings as web_settings
from wi_web_service.expert_gate import use_client

TOKEN = "expert-e2e-token"  # noqa: S105 - a test value
CALENDAR = "https://www.googleapis.com/auth/calendar.events"
TERMS = rules.CURRENT_CONSENTS["IN"]["terms"]
PROFILE = {
    "headline": "Small-animal vet for dogs and cats",
    "about": "Asha has cared for dogs and cats in Pune for 12 years, from puppies to senior pets.",
    "city": "Pune", "years_experience": 12,
    "expertise": ["dog and cat health", "pet nutrition"], "extras": ["trekking"],
}


class Found:
    """What the LinkedIn connector returns for a profile that exists."""
    found = True
    linkedin_url = "https://www.linkedin.com/in/asha-mock"
    source = "e2e"
    raw_snippet = "snippet"

    def model_dump(self, include=None):  # noqa: ARG002 - same signature as the real model
        return {"name": "Asha Mock", "headline": "Vet", "location": "Pune", "work_experience": [],
                "education": [], "skills": ["dogs"], "summary": "I treat dogs and cats."}


@pytest.fixture
def stack(monkeypatch, live_db):  # noqa: F811
    monkeypatch.setattr(common_settings().security, "internal_service_token", TOKEN)
    web, expert = web_settings().app, expert_settings().app
    for app in (web, expert):
        monkeypatch.setattr(app, "expert_onboarding_v2_enabled", True)
    monkeypatch.setattr(expert, "expert_onboarding_enabled", True)
    monkeypatch.setattr(web, "expert_signin_mode", "mock")
    monkeypatch.setattr(web, "expert_signin_redirect_uri", "https://testserver/auth/expert-google/signin-callback")
    transport = httpx.ASGITransport(app=expert_main.app)
    previous = use_client(httpx.AsyncClient(transport=transport, base_url="http://wi-expert"))

    calls: list[str] = []

    async def lookup(url, *, user_id):  # noqa: ARG001
        calls.append(url)
        return Found()

    async def ideas(user_id, first_name, text):  # noqa: ARG001
        return ["Which animals do you see most?"]

    async def profile(user_id, market, name, text, answer, main=None):  # noqa: PLR0913, ARG001
        calls.append(f"profile:{market}:{answer}:{main}")
        return dict(PROFILE)

    async def expertises(user_id, known, domains, profile_):  # noqa: ARG001
        return [{"expertise": "veterinarian", "new_domain": "", "new_expertise": "", "title": "Vet",
                 "covers": ["dog and cat health"]},
                {"expertise": "", "new_domain": "pet_care", "new_expertise": "Pet nutrition", "title": "Nutrition",
                 "covers": ["pet nutrition"]}]

    monkeypatch.setattr(onboarding_router, "lookup_linkedin_profile", lookup)
    monkeypatch.setattr(ai, "ideas", ideas)
    monkeypatch.setattr(ai, "profile", profile)
    monkeypatch.setattr(ai, "expertises", expertises)
    live_db.add(
        TaxonomyDomain(id="pet_care", name="Pet care"),
        TaxonomyExpertise(id="veterinarian", domain_id="pet_care", name="Veterinarian", describe="A vet."),
    )
    yield calls
    use_client(previous)


def _sign_in(client, *, tz="Asia/Kolkata"):  # noqa: F811
    start = client.get("/auth/expert-google",
                       params={"tz": tz, "terms": TERMS, "mock_email": "asha@example.com"}, follow_redirects=False)
    assert start.status_code == 307
    done = client.get(start.headers["location"], follow_redirects=False)
    assert done.status_code == 303 and done.headers["location"] == "/experts/onboarding"
    return done


@requires_db
def test_the_v2_chain_from_google_to_the_expert_area(live_db, client, stack):  # noqa: F811, PLR0915 - one chain
    config = client.get("/auth/expert-google/config").json()
    assert config == {"onboarding_v2": True, "signin_available": True}

    # 1. Google (mock): a user without a phone, a Calendar connection, an expert in the timezone's market.
    _sign_in(client)
    assert client.cookies.get(session.SESSION_COOKIE)
    [user] = live_db.scalars(select(User))
    assert user.phone_number is None
    [connection] = live_db.scalars(select(GoogleConnection))
    assert CALENDAR in connection.granted_scopes
    [expert_row] = live_db.scalars(select(Expert))
    assert (expert_row.market, expert_row.lifecycle) == ("IN", "onboarding")
    assert {c.kind for c in live_db.scalars(select(ExpertConsent))} == {"terms", "privacy_notice"}

    me = client.get("/api/me/expert").json()
    assert me["next_action"] == "add_source" and me["features"]["onboarding_v2"] is True
    assert len(me["linkedin_guesses"]) == 3 and me["linkedin_guesses"][0].endswith("/asha-mock")

    # 2. LinkedIn: one of the guesses.
    me = client.put("/api/me/expert/source", json={"kind": "linkedin", "linkedin_url": me["linkedin_guesses"][0]}).json()
    assert me["next_action"] == "about_you"

    # 3. About you with the main expertise in the answer: the headline comes from it.
    assert client.post("/api/me/expert/ai/ideas").status_code == 200
    me = client.put("/api/me/expert/about-you",
                    json={"answer": "Veterinary medicine for dogs.", "input_mode": "text"}).json()
    assert me["next_action"] == "review_profile"

    # 4. Profile and expertises: nothing about credentials or verification.
    me = client.post("/api/me/expert/ai/profile").json()
    assert me["profile"]["headline"] == PROFILE["headline"] and me["next_action"] == "set_offerings"
    me = client.post("/api/me/expert/ai/expertises").json()
    assert {e["status"] for e in me["expertises"]} == {"proposed"}

    # 5. Consultations in rupees (the market came from the timezone).
    offering = {"duration_minutes": 30, "price_minor": rules.suggested_price_minor(30, "INR"), "currency": "INR"}
    me = client.patch("/api/me/expert", json={"offerings": [offering]}).json()
    assert me["next_action"] == "complete" and me["offerings"][0]["currency"] == "INR"

    # 6. Finish: verified, bookable, every proposed expertise confirmed and offerable.
    me = client.post("/api/me/expert/complete").json()
    assert (me["lifecycle"], me["bookable"], me["next_action"]) == ("silver", True, "none")
    assert all(e["status"] == "confirmed" and e["credential"] == "not_required" for e in me["expertises"])
    assert live_db.get(Expert, expert_row.id).lifecycle == "silver"
    assert all(e.status == "confirmed" for e in live_db.scalars(select(ExpertExpertise)))

    # 7. Signing out and in with Google again: same user, connection and expert; straight to done.
    client.cookies.delete(session.SESSION_COOKIE)
    assert client.get("/api/me/expert").status_code == 401
    _sign_in(client)
    assert len(live_db.scalars(select(User))) == 1
    assert len(live_db.scalars(select(GoogleConnection))) == 1
    assert len(live_db.scalars(select(Expert))) == 1
    again = client.get("/api/me/expert").json()
    assert (again["lifecycle"], again["next_action"]) == ("silver", "none")


@requires_db
def test_the_market_follows_the_timezone_and_skipping_about_you_asks_for_the_expertise(live_db, client, stack):  # noqa: F811
    _sign_in(client, tz="America/New_York")
    [expert_row] = live_db.scalars(select(Expert))
    assert expert_row.market == "US"
    me = client.get("/api/me/expert").json()
    client.put("/api/me/expert/source", json={"kind": "linkedin", "linkedin_url": me["linkedin_guesses"][0]})
    me = client.put("/api/me/expert/about-you", json={"answer": "", "skipped": True}).json()
    assert me["next_action"] == "main_expertise"
    me = client.put("/api/me/expert/main-expertise", json={"items": ["Veterinary medicine"]}).json()
    assert me["next_action"] == "review_profile"
    client.post("/api/me/expert/ai/profile")
    assert any(call.startswith("profile:US:") and "Veterinary medicine" in call for call in stack)
