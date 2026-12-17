"""/api/me/expert (wi_expert/expert_onboarding/): the real app against a
disposable Postgres (fixtures in test_web_live_db). Covers the flag, the
market from the phone, consents, the server-owned state (next_action,
bookable), PATCH semantics, prices and deleting the expert side.
"""
import json
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from wi_common.config import get_settings as get_data_access_settings
from wi_common.security.gate import EXPERT_SUMMARY_PATH
from wi_expert.config import get_settings
from wi_expert.expert_onboarding import rules
from wi_expert.tests.support import client, live_db, requires_db, sign_in  # noqa: F401 - fixtures

V = "2026-12-01"
START = {"consents": [{"kind": "terms", "version": V}, {"kind": "privacy_notice", "version": V}]}
PROFILE = {
    "headline": "Small-animal vet for dogs and cats",
    "about": "12 years in small-animal practice: behaviour changes, diet by breed, vaccines.",
    "city": "Pune",
    "years_experience": 12,
    "expertise": ["Dog and cat health", "Pet nutrition"],
    "extras": ["Senior pets"],
}


@pytest.fixture
def enabled(monkeypatch):
    app = get_settings().app
    monkeypatch.setattr(app, "expert_onboarding_enabled", True)
    monkeypatch.setattr(app, "expert_markets", "IN,US")
    return app


# ---------------------------------------------------------------- pure rules

@pytest.mark.parametrize("phone,market", [
    ("+919822061234", "IN"),
    ("+14155550123", "US"),
    ("+17875550123", "US"),     # Puerto Rico is US
    ("+14165550123", None),     # Toronto: +1 but Canada
    ("+18765550123", None),     # Jamaica
    ("+447700900123", None),    # UK: not a v1 market
    ("+9198220612", None),      # too short for an Indian mobile
    (None, None),
])
def test_the_market_comes_from_the_login_phone(phone, market):
    assert rules.market_of_phone(phone) == market


def test_suggested_prices_follow_the_fixed_curve():
    inr = [rules.suggested_price_minor(m, "INR") // 100 for m in rules.SUGGESTED_DURATIONS]
    usd = [rules.suggested_price_minor(m, "USD") // 100 for m in rules.SUGGESTED_DURATIONS]
    assert inr == [700, 1200, 1600, 2000]
    assert usd == [45, 70, 95, 120]


@pytest.mark.parametrize("price,currency,ok", [
    (120_000, "INR", True), (4_000, "INR", False), (120_010, "INR", False),
    (7_000, "USD", True), (300_000, "USD", False),
])
def test_price_limits_and_steps(price, currency, ok):
    assert (rules.price_error(price, currency) is None) is ok


# ---------------------------------------------------------------- the API

@requires_db
def test_everything_is_a_404_while_the_flag_is_off(live_db, client):
    user = live_db.user(phone_number="+919822061234")
    signed = sign_in(client, user.id)
    assert signed.get("/api/me/expert").status_code == 404
    assert signed.post("/api/me/expert", json=START).status_code == 404
    # The web's GET /api/me asks for its "expert" here: none while the flag is off.
    summary = signed.get(EXPERT_SUMMARY_PATH)
    assert summary.status_code == 200 and summary.json() is None


@requires_db
def test_signed_out_is_refused(live_db, client, enabled):
    assert client.get("/api/me/expert").status_code == 401


@requires_db
def test_creating_an_expert_takes_the_market_and_records_consents(live_db, client, enabled):
    user = live_db.user(phone_number="+919822061234")
    signed = sign_in(client, user.id)
    assert signed.get("/api/me/expert").json()["detail"]["code"] == "no_expert"

    response = signed.post("/api/me/expert", json=START)
    assert response.status_code == 201
    body = response.json()
    assert body["market"] == "IN" and body["lifecycle"] == "onboarding"
    assert body["next_action"] == "connect_google" and body["bookable"] is False
    assert {c["kind"] for c in body["consents"]} == {"terms", "privacy_notice"}
    assert body["pricing"]["currency"] == "INR" and body["pricing"]["hourly_minor"] == 200_000

    assert signed.post("/api/me/expert", json=START).json()["detail"]["code"] == "expert_exists"
    # The summary the web's GET /api/me carries (wi_web_service/experts/gate/summary.py).
    assert signed.get(EXPERT_SUMMARY_PATH).json() == {
        "id": body["id"], "lifecycle": "onboarding", "bookable": False, "next_action": "connect_google"}


@requires_db
def test_the_summary_for_the_web_needs_the_token_and_a_user(live_db, client, enabled):
    user = live_db.user(phone_number="+919822061234")
    assert client.get(EXPERT_SUMMARY_PATH).status_code == 401                  # token, no user
    assert sign_in(client, user.id).get(EXPERT_SUMMARY_PATH).json() is None    # no expert yet
    client.headers.pop("X-Service-Token")
    assert client.get(EXPERT_SUMMARY_PATH).status_code == 401                  # user, no token


@requires_db
@pytest.mark.parametrize("phone,markets", [
    ("+14165550123", "IN,US"),   # Canada
    ("+14155550123", "IN"),      # US, but only India is open
])
def test_a_closed_market_is_refused(live_db, client, enabled, monkeypatch, phone, markets):
    monkeypatch.setattr(enabled, "expert_markets", markets)
    user = live_db.user(phone_number=phone)
    response = sign_in(client, user.id).post("/api/me/expert", json=START)
    assert response.status_code == 422 and response.json()["detail"]["code"] == "market_not_open"


@requires_db
@pytest.mark.parametrize("consents", [
    [{"kind": "terms", "version": V}],                                                # privacy notice missing
    [{"kind": "terms", "version": V}, {"kind": "privacy_notice", "version": "old"}],  # not the current text
])
def test_starting_needs_the_current_terms_and_privacy_notice(live_db, client, enabled, consents):
    user = live_db.user(phone_number="+919822061234")
    response = sign_in(client, user.id).post("/api/me/expert", json={"consents": consents})
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "consent_required"
    assert response.json()["detail"]["current_version"] == V


@requires_db
def test_unknown_fields_are_refused(live_db, client, enabled):
    user = live_db.user(phone_number="+919822061234")
    signed = sign_in(client, user.id)
    signed.post("/api/me/expert", json=START)
    assert signed.patch("/api/me/expert", json={"lifecycle": "gold"}).status_code == 422


def _onboarded(live_db, client, *, lifecycle="onboarding", phone="+919822061234"):
    """An expert with Google identity, a source, an answer and a profile."""
    from wi_common.db.models import Expert, ExpertSource

    user = live_db.user(phone_number=phone)
    signed = sign_in(client, user.id)
    expert_id = signed.post("/api/me/expert", json=START).json()["id"]
    now = datetime.now(UTC)
    live_db.sql(
        "UPDATE experts SET first_name='Rohan', last_name='Desai', email='rohan@example.com', lifecycle=:l, "
        "about_you=CAST(:a AS jsonb), profile=CAST(:p AS jsonb), profile_generated_at=now() WHERE id=:id",
        l=lifecycle, id=expert_id,
        a='{"ideas": [], "answer": "I treat dogs and cats.", "input_mode": "text", "skipped": false}',
        p=json.dumps(PROFILE),
    )
    live_db.add(ExpertSource(expert_id=expert_id, kind="linkedin", linkedin_url="https://www.linkedin.com/in/x",
                             text="Dr. Rohan Desai", extracted_at=now))
    assert live_db.get(Expert, uuid.UUID(expert_id)) is not None
    return signed, expert_id


@requires_db
def test_next_action_follows_the_onboarding(live_db, client, enabled):
    signed, _ = _onboarded(live_db, client)
    body = signed.get("/api/me/expert").json()
    assert body["next_action"] == "set_offerings"
    assert body["source"]["text_chars"] == len("Dr. Rohan Desai") and "text" not in body["source"]

    offering = {"duration_minutes": 30, "price_minor": 120_000, "currency": "INR"}
    body = signed.patch("/api/me/expert", json={"offerings": [offering]}).json()
    assert body["next_action"] == "complete"
    assert [(o["duration_minutes"], o["price_minor"]) for o in body["offerings"]] == [(30, 120_000)]


@requires_db
def test_the_expert_out_carries_the_front_features(live_db, client, enabled, monkeypatch):
    signed, _ = _onboarded(live_db, client)
    assert signed.get("/api/me/expert").json()["features"] == {
        "onboarding_v2": False,     # EXPERT_ONBOARDING_V2_ENABLED is off by default
        "onboarding_v3": False,     # EXPERT_ONBOARDING_V3_ENABLED too
        "twin_training": False,
        "calendar": False,
        "sources": False,
        "google_calendar": False,   # EXPERT_GOOGLE_CALENDAR_ENABLED is off by default
    }
    monkeypatch.setattr(enabled, "expert_onboarding_v2_enabled", True)
    monkeypatch.setattr(enabled, "expert_twin_training_enabled", True)
    monkeypatch.setattr(enabled, "expert_calendar_enabled", True)
    monkeypatch.setattr(enabled, "expert_twin_sources_enabled", True)
    monkeypatch.setattr(enabled, "expert_google_calendar_enabled", True)
    assert signed.get("/api/me/expert").json()["features"] == {
        "onboarding_v2": True,
        "onboarding_v3": False,     # v3 has its own switch
        "twin_training": True,
        "calendar": True,
        "sources": True,
        "google_calendar": True,
    }
    # It also needs the Google connectors (on by default).
    monkeypatch.setattr(get_data_access_settings().feature_flags, "google_connectors_enabled", False)
    assert signed.get("/api/me/expert").json()["features"]["google_calendar"] is False


@requires_db
def test_a_silver_expert_with_a_profile_and_an_offering_is_bookable(live_db, client, enabled):
    signed, _ = _onboarded(live_db, client, lifecycle="silver")
    signed.patch("/api/me/expert", json={"offerings": [{"duration_minutes": 30, "price_minor": 120_000,
                                                        "currency": "INR"}]})
    body = signed.get("/api/me/expert").json()
    assert body["bookable"] is True and body["next_action"] == "add_payout"


@requires_db
@pytest.mark.parametrize("offerings,reason", [
    ([{"duration_minutes": 30, "price_minor": 7_000, "currency": "USD"}], "currency must be INR"),
    ([{"duration_minutes": 30, "price_minor": 120_010, "currency": "INR"}], "multiple"),
    ([{"duration_minutes": 30, "price_minor": 120_000, "currency": "INR"},
      {"duration_minutes": 30, "price_minor": 150_000, "currency": "INR"}], "one offering per duration"),
])
def test_bad_offerings_are_refused(live_db, client, enabled, offerings, reason):
    signed, _ = _onboarded(live_db, client)
    response = signed.patch("/api/me/expert", json={"offerings": offerings})
    assert response.status_code == 422 and reason in response.json()["detail"]["reason"]


@requires_db
def test_once_registered_the_last_offering_cant_be_removed(live_db, client, enabled):
    signed, _ = _onboarded(live_db, client, lifecycle="registered")
    response = signed.patch("/api/me/expert", json={"offerings": []})
    assert response.status_code == 422


@requires_db
def test_editing_the_profile_keeps_the_rest_and_stamps_the_edit(live_db, client, enabled):
    signed, _ = _onboarded(live_db, client)
    body = signed.patch("/api/me/expert", json={"profile": {"city": "Mumbai"}}).json()
    assert body["profile"]["city"] == "Mumbai" and body["profile"]["headline"] == PROFILE["headline"]
    assert body["profile"]["edited_at"] is not None
    assert signed.patch("/api/me/expert", json={"profile": {"headline": None}}).status_code == 422


@requires_db
def test_the_profile_cant_be_edited_before_it_exists(live_db, client, enabled):
    user = live_db.user(phone_number="+919822061234")
    signed = sign_in(client, user.id)
    signed.post("/api/me/expert", json=START)
    response = signed.patch("/api/me/expert", json={"profile": {"city": "Pune"}})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "wrong_lifecycle"


@requires_db
def test_the_name_locks_once_verified(live_db, client, enabled):
    signed, expert_id = _onboarded(live_db, client)
    assert signed.patch("/api/me/expert", json={"identity": {"first_name": "Ro"}}).json()["identity"]["first_name"] == "Ro"
    live_db.sql("UPDATE experts SET verified_name='Rohan Desai' WHERE id=:id", id=expert_id)
    response = signed.patch("/api/me/expert", json={"identity": {"first_name": "Someone"}})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "name_locked"


@requires_db
def test_consents_are_accepted_and_revoked_as_new_records(live_db, client, enabled):
    signed, _ = _onboarded(live_db, client)
    body = signed.post("/api/me/expert/consents", json={"kind": "voice", "version": V}).json()
    assert [c["kind"] for c in body["consents"] if c["revoked_at"] is None].count("voice") == 1
    body = signed.post("/api/me/expert/consents", json={"kind": "voice", "revoke": True}).json()
    voice = [c for c in body["consents"] if c["kind"] == "voice"]
    assert len(voice) == 1 and voice[0]["revoked_at"] is not None
    # The terms can't be withdrawn on their own: that's leaving Wi Experts.
    assert signed.post("/api/me/expert/consents", json={"kind": "terms", "revoke": True}).status_code == 422


@requires_db
def test_expertises_show_the_credential_status_for_the_market(live_db, client, enabled):
    from wi_common.db.models import ExpertExpertise, TaxonomyDomain, TaxonomyExpertise

    signed, expert_id = _onboarded(live_db, client)
    live_db.add(TaxonomyDomain(id="pet_care", name="Pet care"), TaxonomyDomain(id="health", name="Health", status="new"))
    live_db.add(
        TaxonomyExpertise(id="veterinarian", domain_id="pet_care", name="Veterinarian",
                          credential_rules={"IN": {"registers": ["State Veterinary Council"], "number_label": "Registration number",
                                                  "what": "Your registration, looked up in the register."}}),
        TaxonomyExpertise(id="dog_walker", domain_id="pet_care", name="Dog walker"),
        TaxonomyExpertise(id="pediatrician", domain_id="health", name="Pediatrician", status="new"),
    )
    live_db.add(
        ExpertExpertise(expert_id=expert_id, expertise_id="veterinarian", title="Small-animal vet", rank=1),
        ExpertExpertise(expert_id=expert_id, expertise_id="dog_walker", title="Dog walker", rank=2),
        ExpertExpertise(expert_id=expert_id, expertise_id="pediatrician", title="Pediatrician", rank=3),
    )
    found = {e["expertise"]: e["credential"] for e in signed.get("/api/me/expert").json()["expertises"]}
    assert found == {"veterinarian": "missing", "dog_walker": "not_required", "pediatrician": "unclassified"}


@requires_db
def test_deleting_the_expert_side_keeps_the_account(live_db, client, enabled):
    from wi_common.db.models import Expert, ExpertSource, User

    signed, _ = _onboarded(live_db, client)
    assert signed.delete("/api/me/expert").status_code == 204
    assert live_db.scalars(select(Expert)) == []
    assert live_db.scalars(select(ExpertSource)) == []
    assert len(live_db.scalars(select(User))) == 1
