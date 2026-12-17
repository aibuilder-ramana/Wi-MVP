"""The short v2 onboarding in the backend (D42/V02): the guessed LinkedIn
URLs, next_action's v2 branch, the main expertise, the headline input, and
finishing as verified + bookable + offerable for every confirmed expertise.
The browser side is V03; here the expert rows are created directly."""
import asyncio
import json
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from wi_common.db.models import (
    Expert,
    ExpertConsent,
    ExpertExpertise,
    ExpertOffering,
    ExpertSource,
    TaxonomyDomain,
    TaxonomyExpertise,
)
from wi_common.db.session import db_manager
from wi_expert.config import get_settings
from wi_expert.expert_onboarding import router as onboarding_router
from wi_expert.expert_onboarding import rules, state
from wi_expert.expert_onboarding.router import _inputs_hash
from wi_expert.tests.support import client, live_db, requires_db, sign_in  # noqa: F401 - fixtures

V = rules.CURRENT_CONSENTS["IN"]["terms"]
P = rules.CURRENT_CONSENTS["IN"]["privacy_notice"]
PROFILE = {
    "headline": "Small-animal vet for dogs and cats",
    "about": "Rohan has cared for dogs and cats in Pune for 12 years, from puppies to senior pets.",
    "city": "Pune", "years_experience": 12,
    "expertise": ["dog and cat health", "pet nutrition"], "extras": ["trekking"],
}
GUESSES = [
    "https://www.linkedin.com/in/rohan-desai",
    "https://www.linkedin.com/in/rohandesai",
    "https://www.linkedin.com/in/desai-rohan",
]


@pytest.fixture
def v2(monkeypatch):
    app = get_settings().app
    monkeypatch.setattr(app, "expert_onboarding_enabled", True)
    monkeypatch.setattr(app, "expert_onboarding_v2_enabled", True)
    return app


def _expert(live_db, *, lifecycle="onboarding", with_source=False):  # noqa: F811
    user = live_db.user()
    expert = live_db.add(Expert(user_id=user.id, market="IN", lifecycle=lifecycle,
                                first_name="Rohan", last_name="Desai", email="rohan@example.com"))
    if with_source:
        live_db.add(ExpertSource(expert_id=expert.id, kind="linkedin",
                                 linkedin_url="https://www.linkedin.com/in/rohan-desai",
                                 text="Dr. Rohan Desai - Small-animal vet", extracted_at=datetime.now(UTC)))
    return expert


def _complete_inputs(live_db, expert, *, confirmed=None, rejected=None):  # noqa: F811
    now = datetime.now(UTC)
    live_db.add(
        ExpertConsent(expert_id=expert.id, kind="terms", market="IN", version=V, accepted_at=now),
        ExpertConsent(expert_id=expert.id, kind="privacy_notice", market="IN", version=P, accepted_at=now),
        ExpertOffering(expert_id=expert.id, duration_minutes=30, price_minor=120_000, currency="INR"),
    )
    live_db.sql("UPDATE experts SET profile = CAST(:p AS jsonb), about_you = CAST(:a AS jsonb) WHERE id = :id",
                p=json.dumps(PROFILE), a='{"answer": "I treat dogs and cats.", "skipped": false, "ideas": []}',
                id=expert.id)


# --- pure rules -----------------------------------------------------------------------

@pytest.mark.parametrize("first,last,expected", [
    ("Eric", "Schmidt", ["https://www.linkedin.com/in/eric-schmidt",
                         "https://www.linkedin.com/in/ericschmidt",
                         "https://www.linkedin.com/in/schmidt-eric"]),
    ("Eric Alvin", "Schmidt", ["https://www.linkedin.com/in/eric-alvin-schmidt",
                               "https://www.linkedin.com/in/eric-schmidt",
                               "https://www.linkedin.com/in/ericschmidt"]),
    ("José", "Núñez", ["https://www.linkedin.com/in/jose-nunez",
                       "https://www.linkedin.com/in/josenunez",
                       "https://www.linkedin.com/in/nunez-jose"]),
    ("José", "O'Connor", ["https://www.linkedin.com/in/jose-oconnor",
                          "https://www.linkedin.com/in/joseoconnor",
                          "https://www.linkedin.com/in/oconnor-jose"]),
    ("Jean-Luc", "Picard", ["https://www.linkedin.com/in/jeanluc-picard",
                            "https://www.linkedin.com/in/jeanlucpicard",
                            "https://www.linkedin.com/in/picard-jeanluc"]),
    ("Cher", None, ["https://www.linkedin.com/in/cher"]),
    (None, None, []),
    ("", "", []),
])
def test_linkedin_guesses(first, last, expected):
    assert rules.linkedin_guesses(first, last) == expected


def test_linkedin_guesses_are_unique_and_at_most_three():
    guesses = rules.linkedin_guesses("John", "John")
    assert guesses == ["https://www.linkedin.com/in/john-john", "https://www.linkedin.com/in/johnjohn"]
    assert len(rules.linkedin_guesses("Ana Maria", "de la Cruz")) == 3


def test_main_expertise_changes_the_profile_inputs_hash():
    same = {"answer": "", "skipped": True, "main_expertise": ["vet"]}
    other = {"answer": "", "skipped": True, "main_expertise": ["coach"]}
    assert _inputs_hash("text", same) != _inputs_hash("text", other)
    assert _inputs_hash("text", same) == _inputs_hash("text", same)


# --- next_action --------------------------------------------------------------------

@requires_db
def test_the_v2_flow_starts_with_the_guessed_linkedin_urls(live_db, client, v2):  # noqa: F811
    expert = _expert(live_db)
    signed = sign_in(client, live_db.get(Expert, expert.id).user_id)
    body = signed.get("/api/me/expert").json()
    assert body["next_action"] == "add_source"
    assert body["linkedin_guesses"] == GUESSES
    assert body["identity"]["first_name"] == "Rohan"


@requires_db
def test_linkedin_guesses_only_while_add_source(live_db, client, v2):  # noqa: F811
    expert = _expert(live_db, with_source=True)
    signed = sign_in(client, live_db.get(Expert, expert.id).user_id)
    body = signed.get("/api/me/expert").json()
    assert body["next_action"] == "main_expertise"
    assert body["linkedin_guesses"] == []


@requires_db
def test_after_the_source_v2_asks_for_the_main_expertise_not_about_you(live_db, client, v2):  # noqa: F811
    expert = _expert(live_db, with_source=True)
    signed = sign_in(client, live_db.get(Expert, expert.id).user_id)
    body = signed.put("/api/me/expert/main-expertise", json={"items": ["Veterinary medicine"]}).json()
    assert body["about_you"]["skipped"] is True and body["about_you"]["answer"] == ""
    assert body["about_you"]["main_expertise"] == ["Veterinary medicine"]
    assert body["next_action"] == "review_profile"


@requires_db
def test_skipping_about_you_asks_for_the_main_expertise(live_db, client, v2):  # noqa: F811
    expert = _expert(live_db, with_source=True)
    signed = sign_in(client, live_db.get(Expert, expert.id).user_id)
    body = signed.put("/api/me/expert/about-you", json={"answer": "", "skipped": True}).json()
    assert body["next_action"] == "main_expertise"
    body = signed.put("/api/me/expert/main-expertise", json={"items": ["Veterinary medicine"]}).json()
    assert body["about_you"]["main_expertise"] == ["Veterinary medicine"]
    assert body["next_action"] == "review_profile"


@requires_db
def test_answering_about_you_skips_the_main_expertise_step(live_db, client, v2):  # noqa: F811
    expert = _expert(live_db, with_source=True)
    signed = sign_in(client, live_db.get(Expert, expert.id).user_id)
    body = signed.put("/api/me/expert/about-you", json={"answer": "I treat dogs and cats."}).json()
    assert body["next_action"] == "review_profile"


@requires_db
def test_old_lifecycles_are_done_under_v2(live_db, client, v2):  # noqa: F811
    expert = _expert(live_db, lifecycle="silver")
    signed = sign_in(client, live_db.get(Expert, expert.id).user_id)
    assert signed.get("/api/me/expert").json()["next_action"] == "none"


# --- the main expertise -------------------------------------------------------------

@requires_db
def test_main_expertise_is_validated_saved_and_preserved(live_db, client, v2):  # noqa: F811
    expert = _expert(live_db, with_source=True)
    signed = sign_in(client, live_db.get(Expert, expert.id).user_id)
    for items in ([], [""], ["vet", "VET"], ["x" * 61], ["one", "two", "three", "four", "five", "six"]):
        assert signed.put("/api/me/expert/main-expertise", json={"items": items}).status_code == 422
    assert signed.put("/api/me/expert/main-expertise",
                      json={"items": ["Veterinary medicine", "Pet nutrition"]}).status_code == 200
    signed.put("/api/me/expert/about-you", json={"answer": "", "skipped": True})
    body = signed.put("/api/me/expert/about-you",
                      json={"answer": "Mostly senior dogs now.", "input_mode": "text"}).json()
    assert body["about_you"]["main_expertise"] == ["Veterinary medicine", "Pet nutrition"]


@requires_db
def test_a_new_source_drops_the_main_expertise(live_db, client, v2):  # noqa: F811
    expert = _expert(live_db, with_source=True)
    signed = sign_in(client, live_db.get(Expert, expert.id).user_id)
    signed.put("/api/me/expert/main-expertise", json={"items": ["Veterinary medicine"]})

    async def change_source():
        async with db_manager.session() as session:
            row = await session.get(Expert, expert.id)
            assert row is not None
            await onboarding_router._set_source(session, row, kind="resume", file_name="cv.pdf", text="new text")

    asyncio.run(change_source())
    row = live_db.get(Expert, expert.id)
    assert row.about_you is None


@requires_db
def test_with_v2_off_the_main_expertise_route_and_guesses_are_absent(live_db, client, monkeypatch):  # noqa: F811
    app = get_settings().app
    monkeypatch.setattr(app, "expert_onboarding_enabled", True)
    monkeypatch.setattr(app, "expert_onboarding_v2_enabled", False)
    expert = _expert(live_db)
    signed = sign_in(client, live_db.get(Expert, expert.id).user_id)
    assert signed.put("/api/me/expert/main-expertise", json={"items": ["vet"]}).status_code == 404
    body = signed.get("/api/me/expert").json()
    assert body["next_action"] == "add_source" and body["linkedin_guesses"] == []


# --- finishing ----------------------------------------------------------------------

@requires_db
def test_completing_v2_verifies_and_confirms_every_proposed_expertise(live_db, client, v2):  # noqa: F811
    live_db.add(
        TaxonomyDomain(id="pet_care", name="Pet care"),
        TaxonomyExpertise(id="veterinarian", domain_id="pet_care", name="Veterinarian", describe="A vet."),
        TaxonomyExpertise(id="groomer", domain_id="pet_care", name="Groomer", describe="A groomer."),
        TaxonomyExpertise(id="unreviewed", domain_id="pet_care", name="New one", describe="New.", status="new"),
        TaxonomyExpertise(id="rejected_one", domain_id="pet_care", name="Not me", describe="No."),
    )
    expert = _expert(live_db, with_source=True)
    live_db.add(
        ExpertExpertise(expert_id=expert.id, expertise_id="veterinarian", title="Vet", status="proposed"),
        ExpertExpertise(expert_id=expert.id, expertise_id="groomer", title="Groomer", status="proposed"),
        ExpertExpertise(expert_id=expert.id, expertise_id="unreviewed", title="New", status="proposed"),
        ExpertExpertise(expert_id=expert.id, expertise_id="rejected_one", title="No", status="not_me"),
    )
    _complete_inputs(live_db, expert)
    signed = sign_in(client, live_db.get(Expert, expert.id).user_id)
    body = signed.post("/api/me/expert/complete").json()
    assert (body["lifecycle"], body["bookable"], body["next_action"]) == ("silver", True, "none")
    assert body["registered_at"] and body["silver_at"]
    assert {e["expertise"]: e["status"] for e in body["expertises"]} == {
        "veterinarian": "confirmed", "groomer": "confirmed", "unreviewed": "confirmed",
        "rejected_one": "not_me",
    }
    assert all(e["credential"] == "not_required" for e in body["expertises"])


@requires_db
def test_offerable_for_every_confirmed_expertise_in_v2(live_db, client, v2):  # noqa: F811
    live_db.add(
        TaxonomyDomain(id="pet_care", name="Pet care"),
        TaxonomyExpertise(id="veterinarian", domain_id="pet_care", name="Veterinarian", describe="A vet."),
        TaxonomyExpertise(id="unreviewed", domain_id="pet_care", name="New one", describe="New.", status="new"),
    )
    expert = _expert(live_db)
    live_db.add(
        ExpertExpertise(expert_id=expert.id, expertise_id="veterinarian", title="Vet", status="confirmed"),
        ExpertExpertise(expert_id=expert.id, expertise_id="unreviewed", title="New", status="confirmed"),
    )
    _complete_inputs(live_db, expert)

    async def check():
        async with db_manager.session() as session:
            bundle = await state.load(session, await session.get(Expert, expert.id))
            return state.offerable(bundle, "veterinarian"), state.offerable(bundle, "unreviewed")

    assert asyncio.run(check()) == (True, True)


@requires_db
def test_completing_v2_lists_what_is_missing(live_db, client, v2):  # noqa: F811
    expert = _expert(live_db)
    signed = sign_in(client, live_db.get(Expert, expert.id).user_id)
    response = signed.post("/api/me/expert/complete")
    assert response.status_code == 422
    assert response.json()["detail"]["missing"] == [
        "terms", "privacy_notice", "source", "about_you", "profile", "offerings",
    ]
