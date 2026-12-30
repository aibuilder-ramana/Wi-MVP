"""Finishing the onboarding and getting verified (expert_onboarding/verify.py)
and our team's review (expert_onboarding/internal.py), against a disposable
Postgres: complete, the mock real-person check, credentials with an optional
certificate, the review queue and the taxonomy review (decision log D14,
D15).
"""
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from wi_common.config import get_settings as common_settings
from wi_expert.expert_onboarding import verification
from wi_expert.tests.support import client, live_db, requires_db, sign_in  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_onboarding_api import START, V, _onboarded, enabled  # noqa: F401 - fixture

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.7\n" + b"x" * 64
OFFERING = {"duration_minutes": 30, "price_minor": 120_000, "currency": "INR"}
VET_IN = {"registers": ["State Veterinary Council"], "number_label": "Registration number",
          "what": "Your registration, looked up in the council's register."}
TOKEN = "test-service-token"  # noqa: S105 - a fake token for the test settings


@pytest.fixture
def mock_identity(enabled, monkeypatch):
    monkeypatch.setattr(enabled, "expert_identity_mode", "mock")
    return enabled


@pytest.fixture
def staff(monkeypatch):
    monkeypatch.setattr(common_settings().security, "internal_service_token", TOKEN)
    return {"X-Service-Token": TOKEN}


def _registered(live_db, client, **kwargs):
    signed, expert_id = _onboarded(live_db, client, **kwargs)
    signed.patch("/api/me/expert", json={"offerings": [OFFERING]})
    assert signed.post("/api/me/expert/complete").json()["lifecycle"] == "registered"
    return signed, expert_id


def _check(signed, name="id.jpg", document="aadhaar", data=JPEG):
    return signed.post("/api/me/expert/identity-check", data={"document": document},
                       files={"file": (name, data, "image/jpeg")})


def _with_vet(live_db, expert_id, *, rules=None, status="confirmed", file_accepted=False):
    from wi_common.db.models import ExpertExpertise, TaxonomyDomain, TaxonomyExpertise

    rule = {**VET_IN, "file_accepted": file_accepted}
    live_db.add(TaxonomyDomain(id="pet_care", name="Pet care"))
    live_db.add(TaxonomyExpertise(id="veterinarian", domain_id="pet_care", name="Veterinarian",
                                  credential_rules=rules if rules is not None else {"IN": rule}))
    live_db.add(ExpertExpertise(expert_id=expert_id, expertise_id="veterinarian", title="Small-animal vet",
                                status=status, rank=1))


def _vet(body):
    return next(e for e in body["expertises"] if e["expertise"] == "veterinarian")


# ---------------------------------------------------------------- pure rules

@pytest.mark.parametrize("name,failure", [
    ("aadhaar.jpg", None), ("fail.jpg", "other"), ("unreadable.png", "unreadable"),
    ("fake-id.jpg", "not_genuine"), ("name-mismatch.jpg", "name_mismatch"), ("expired.jpg", "expired"),
])
def test_the_mock_check_reads_the_outcome_from_the_file_name(name, failure):
    assert verification.mock_identity_result(name) == failure


def test_file_types_come_from_the_bytes():
    heic = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 16
    assert verification.image_type(JPEG) == "image/jpeg" and verification.image_type(heic) == "image/heic"
    assert verification.image_type(PDF) is None
    assert verification.certificate_type(PDF) == "application/pdf"
    assert verification.certificate_type(heic) is None


def test_the_mock_is_never_on_in_production(enabled, monkeypatch):
    monkeypatch.setattr(enabled, "expert_identity_mode", "mock")
    assert enabled.expert_identity_mock()
    monkeypatch.setattr(enabled, "env", "production")
    assert not enabled.expert_identity_mock()


# ---------------------------------------------------------------- complete

@requires_db
def test_complete_says_what_is_missing_then_registers(live_db, client, enabled):
    user = live_db.user(phone_number="+919822061234")
    signed = sign_in(client, user.id)
    signed.post("/api/me/expert", json=START)
    response = signed.post("/api/me/expert/complete")
    assert response.status_code == 422
    assert response.json()["detail"] == {"code": "incomplete",
                                         "missing": ["identity", "source", "profile", "offerings"]}

    signed, _ = _onboarded(live_db, client, phone="+919822061235")
    assert signed.post("/api/me/expert/complete").json()["detail"]["missing"] == ["offerings"]
    signed.patch("/api/me/expert", json={"offerings": [OFFERING]})
    body = signed.post("/api/me/expert/complete").json()
    assert body["lifecycle"] == "registered" and body["registered_at"] is not None
    assert body["next_action"] == "verify_identity" and body["bookable"] is False
    again = signed.post("/api/me/expert/complete").json()   # idempotent
    assert again["lifecycle"] == "registered" and again["registered_at"] == body["registered_at"]


# ---------------------------------------------------------------- identity check

@requires_db
def test_the_identity_check_is_unavailable_until_a_method_is_chosen(live_db, client, enabled):
    signed, _ = _registered(live_db, client)
    signed.post("/api/me/expert/consents", json={"kind": "id_check", "version": V})
    response = _check(signed)
    assert response.status_code == 503 and response.json()["detail"]["code"] == "identity_check_unavailable"


@requires_db
def test_the_identity_check_needs_registration_consent_and_a_document_of_the_market(live_db, client, mock_identity):
    signed, _ = _onboarded(live_db, client)
    assert _check(signed).json()["detail"]["code"] == "wrong_lifecycle"

    signed, _ = _registered(live_db, client, phone="+919822061235")
    assert _check(signed).json()["detail"]["code"] == "consent_required"
    signed.post("/api/me/expert/consents", json={"kind": "id_check", "version": V})
    response = _check(signed, document="state_id")    # a US document from an Indian expert
    assert response.status_code == 422 and "aadhaar" in response.json()["detail"]["accepted"]
    response = _check(signed, data=PDF)
    assert response.status_code == 415


@requires_db
def test_a_passed_check_makes_the_expert_bookable_and_locks_the_name(live_db, client, mock_identity):
    from wi_common.db.models import ExpertIdentityCheck

    signed, _ = _registered(live_db, client)
    signed.post("/api/me/expert/consents", json={"kind": "id_check", "version": V})
    body = _check(signed).json()
    assert body["lifecycle"] == "silver" and body["bookable"] is True and body["silver_at"] is not None
    assert body["identity_check"]["status"] == "verified" and body["identity_check"]["document"] == "aadhaar"
    assert body["next_action"] == "add_payout"
    check = live_db.scalars(select(ExpertIdentityCheck))[0]
    assert check.method == "mock" and check.matched_name == "Rohan Desai"
    assert signed.patch("/api/me/expert", json={"identity": {"first_name": "X"}}).json()["detail"]["code"] == "name_locked"
    assert _check(signed).json()["detail"]["code"] == "already_verified"


@requires_db
def test_failed_checks_use_up_the_attempts(live_db, client, mock_identity):
    signed, _ = _registered(live_db, client)
    signed.post("/api/me/expert/consents", json={"kind": "id_check", "version": V})
    body = _check(signed, name="name-mismatch.jpg").json()
    assert body["lifecycle"] == "registered" and body["identity_check"]["failure"] == "name_mismatch"
    assert body["identity_check"]["attempts_left"] == 2
    _check(signed, name="fail.jpg")
    _check(signed, name="fail.jpg")
    response = _check(signed)
    assert response.status_code == 429 and response.json()["detail"]["code"] == "too_many_attempts"


# ---------------------------------------------------------------- credentials

@requires_db
def test_a_credential_needs_a_confirmed_expertise_with_a_rule(live_db, client, enabled):
    from wi_common.db.models import ExpertExpertise, TaxonomyDomain, TaxonomyExpertise

    signed, expert_id = _onboarded(live_db, client)
    _with_vet(live_db, expert_id, status="proposed")
    live_db.add(TaxonomyDomain(id="health", name="Health", status="new"))
    live_db.add(TaxonomyExpertise(id="pediatrician", domain_id="health", name="Pediatrician", status="new"))
    live_db.add(ExpertExpertise(expert_id=expert_id, expertise_id="pediatrician", title="Pediatrician",
                                status="confirmed", rank=2))
    credential = {"register_name": "Maharashtra Veterinary Council", "registration_number": "MVC-1234"}

    url = "/api/me/expert/expertises/{}/credential"
    assert signed.put(url.format("veterinarian"), json=credential).json()["detail"]["code"] == "expertise_not_confirmed"
    response = signed.put(url.format("pediatrician"), json=credential)
    assert response.status_code == 409 and response.json()["detail"]["credential"] == "unclassified"
    assert signed.put(url.format("nope"), json=credential).status_code == 404


@requires_db
def test_our_team_checks_a_credential_by_hand(live_db, client, enabled, staff):
    from wi_common.db.models import ExpertCredential

    signed, expert_id = _onboarded(live_db, client)
    _with_vet(live_db, expert_id)
    url = "/api/me/expert/expertises/veterinarian/credential"
    assert _vet(signed.get("/api/me/expert").json())["credential_rule"]["registers"] == ["State Veterinary Council"]

    signed.put(url, json={"register_name": "State Veterinary Council", "registration_number": "MVC-12"})
    body = signed.put(url, json={"register_name": "State Veterinary Council", "registration_number": "MVC-1234"}).json()
    vet = _vet(body)
    assert vet["credential"] == "pending" and vet["submitted"]["registration_number"] == "MVC-1234"
    assert len(live_db.scalars(select(ExpertCredential))) == 1      # pending: corrected in place
    # This register is looked up online: no certificate file.
    response = signed.post(url + "/file", files={"file": ("c.pdf", PDF, "application/pdf")})
    assert response.json()["detail"]["code"] == "file_not_needed"

    queue = client.get("/internal/experts/credentials/pending", headers=staff).json()
    assert [(q["expertise"], q["registration_number"], q["expert_name"]) for q in queue] == [
        ("veterinarian", "MVC-1234", "Rohan Desai")]

    result = f"/internal/experts/{expert_id}/expertises/veterinarian/credential"
    assert client.post(result, headers=staff, json={"result": "rejected", "checked_by": "Martin"}).status_code == 422
    client.post(result, headers=staff, json={"result": "rejected", "checked_by": "Martin",
                                             "note": "That number belongs to someone else."})
    vet = _vet(signed.get("/api/me/expert").json())
    assert vet["credential"] == "rejected" and vet["credential_note"] == "That number belongs to someone else."

    signed.put(url, json={"register_name": "State Veterinary Council", "registration_number": "MVC-5678"})
    body = client.post(result, headers=staff, json={
        "result": "verified", "checked_by": "Martin", "checked_register_url": "https://example.org/register"}).json()
    assert _vet(body)["credential"] == "verified"
    rows = live_db.scalars(select(ExpertCredential).order_by(ExpertCredential.created_at))
    assert [r.status for r in rows] == ["rejected", "verified"]                 # the audit trail stays
    assert rows[1].checked_by == "Martin" and rows[1].recheck_at > datetime.now(UTC)
    assert client.get("/internal/experts/credentials/pending", headers=staff).json() == []
    assert signed.put(url, json={"register_name": "x" * 3, "registration_number": "1"}).json()["detail"]["code"] \
        == "already_verified"
    assert client.post(result, headers=staff, json={"result": "verified", "checked_by": "M"}).status_code == 422


@requires_db
def test_a_certificate_is_kept_only_until_the_check(live_db, client, enabled, staff):
    from wi_common.db.models import ExpertCredentialFile

    signed, expert_id = _onboarded(live_db, client)
    _with_vet(live_db, expert_id, file_accepted=True)
    url = "/api/me/expert/expertises/veterinarian/credential"
    assert signed.post(url + "/file", files={"file": ("c.pdf", PDF, "application/pdf")}).json()["detail"]["code"] \
        == "no_pending_credential"
    signed.put(url, json={"register_name": "State Veterinary Council", "registration_number": "MVC-1234"})
    assert signed.post(url + "/file", files={"file": ("c.txt", b"hello", "text/plain")}).status_code == 415
    signed.post(url + "/file", files={"file": ("c.png", PNG, "image/png")})
    body = signed.post(url + "/file", files={"file": ("c.pdf", PDF, "application/pdf")}).json()
    assert _vet(body)["submitted"]["has_file"] is True

    download = client.get(f"/internal/experts/{expert_id}/expertises/veterinarian/credential/file", headers=staff)
    assert download.content == PDF and download.headers["content-type"] == "application/pdf"
    assert download.headers["cache-control"] == "no-store"

    client.post(f"/internal/experts/{expert_id}/expertises/veterinarian/credential", headers=staff,
                json={"result": "verified", "checked_by": "Martin"})
    assert live_db.scalars(select(ExpertCredentialFile)) == []


@requires_db
def test_internal_routes_need_the_service_token(live_db, client, enabled, staff):
    client.headers.pop("X-Service-Token")      # the client sends it by default, as the gate does
    assert client.get("/internal/taxonomy").status_code == 401
    assert client.get("/internal/taxonomy", headers={"X-Service-Token": "wrong"}).status_code == 401
    assert client.get("/internal/taxonomy", headers=staff).status_code == 200


# ---------------------------------------------------------------- taxonomy review

@requires_db
def test_reviewing_a_new_expertise_sets_its_credential_for_everyone(live_db, client, enabled, staff):
    from wi_common.db.models import ExpertExpertise, TaxonomyDomain, TaxonomyExpertise

    signed, expert_id = _onboarded(live_db, client)
    live_db.add(TaxonomyDomain(id="health", name="Health", status="new"))
    live_db.add(TaxonomyExpertise(id="pediatrician", domain_id="health", name="Pediatrician", status="new"))
    live_db.add(ExpertExpertise(expert_id=expert_id, expertise_id="pediatrician", title="Pediatrician",
                                status="confirmed", rank=1))

    def credential():
        return signed.get("/api/me/expert").json()["expertises"][0]["credential"]

    listed = client.get("/internal/taxonomy", headers=staff).json()
    assert listed[0]["id"] == "pediatrician" and listed[0]["experts"] == 1
    assert credential() == "unclassified"

    rule = {"registers": ["State Medical Council", "NMC Indian Medical Register"], "number_label": "Registration number",
            "what": "Your medical registration, and your specialty (degree and who awarded it).", "file_accepted": True}
    body = client.put("/internal/taxonomy/expertises/pediatrician", headers=staff,
                      json={"status": "known", "credential_rules": {"IN": rule}}).json()
    assert body["status"] == "known" and body["credential_rules"]["IN"]["file_accepted"] is True
    assert live_db.get(TaxonomyDomain, "health").status == "known"
    assert credential() == "missing"

    client.put("/internal/taxonomy/expertises/pediatrician", headers=staff, json={"credential_rules": None})
    assert credential() == "not_required"
    response = client.put("/internal/taxonomy/expertises/pediatrician", headers=staff, json={"domain": "nope"})
    assert response.status_code == 404


@requires_db
def test_merging_a_new_slug_moves_its_experts(live_db, client, enabled, staff):
    from wi_common.db.models import ExpertExpertise, TaxonomyDomain, TaxonomyExpertise

    _, expert_id = _onboarded(live_db, client)
    _, other_id = _onboarded(live_db, client, phone="+919822061235")   # same client: checked in the DB below
    live_db.add(TaxonomyDomain(id="education", name="Education"))
    live_db.add(TaxonomyExpertise(id="maths_tutor", domain_id="education", name="Maths tutor"),
                TaxonomyExpertise(id="math_tutor", domain_id="education", name="Math tutor", status="new"))
    live_db.add(ExpertExpertise(expert_id=expert_id, expertise_id="maths_tutor", title="Tutor", rank=1),
                ExpertExpertise(expert_id=expert_id, expertise_id="math_tutor", title="Tutor", rank=2),
                ExpertExpertise(expert_id=other_id, expertise_id="math_tutor", title="Tutor", rank=1))

    url = "/internal/taxonomy/expertises/{}/merge"
    assert client.post(url.format("maths_tutor"), headers=staff, json={"into": "math_tutor"}).status_code == 409
    body = client.post(url.format("math_tutor"), headers=staff, json={"into": "maths_tutor"}).json()
    assert body["id"] == "maths_tutor" and body["experts"] == 2
    assert live_db.get(TaxonomyExpertise, "math_tutor").merged_into_id == "maths_tutor"
    rows = live_db.scalars(select(ExpertExpertise))
    assert sorted((str(r.expert_id), r.expertise_id) for r in rows) == sorted(
        [(expert_id, "maths_tutor"), (other_id, "maths_tutor")])
    assert client.put("/internal/taxonomy/expertises/math_tutor", headers=staff,
                      json={"status": "known"}).json()["detail"]["code"] == "merged"


@requires_db
def test_finishing_onboarding_writes_the_starter_questions_once(live_db, client, enabled, starter_model, match_model):
    # Owner, 2026-12-19: written once when the expert finishes onboarding, never on a page view.
    starter_model.reply = (["Which AI projects should we fund first?"], "which AI projects are worth funding")
    signed, expert_id = _registered(live_db, client)
    assert len(starter_model.calls) == 1
    profile = live_db.sql("SELECT profile FROM experts WHERE id = :id", id=expert_id).scalar_one()
    assert profile["card_ai"]["questions"] == ["Which AI projects should we fund first?"]
    signed.post("/api/me/expert/complete")   # already finished: nothing written again
    assert len(starter_model.calls) == 1
    assert match_model.calls                  # the match document follows the starter questions (plan 2.2)


# --- The page's photo (owner, 2026-12-19) ------------------------------------

WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 64


@requires_db
def test_an_uploaded_photo_replaces_the_old_one_and_shows_on_the_public_page(live_db, client, enabled, starter_model,
                                                                             monkeypatch):
    from wi_expert.config import get_settings
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", True)
    signed, expert_id = _registered(live_db, client)
    body = signed.post("/api/me/expert/photo", files={"file": ("me.jpg", JPEG, "image/jpeg")}).json()
    first = body["identity"]["avatar_url"]
    assert first.startswith(f"/api/public/experts/{expert_id}/photo?v=")
    shown = client.get(f"/api/public/experts/{expert_id}/photo")
    assert shown.status_code == 200 and shown.content == JPEG and shown.headers["content-type"] == "image/jpeg"
    assert "immutable" in shown.headers["cache-control"]

    signed.post("/api/me/expert/photo", files={"file": ("me.webp", WEBP, "image/webp")})
    shown = client.get(f"/api/public/experts/{expert_id}/photo")
    assert shown.content == WEBP and shown.headers["content-type"] == "image/webp"
    assert client.get(f"/api/public/experts/{expert_id}").json()["profile"]["avatar"]["url"].startswith(
        f"/api/public/experts/{expert_id}/photo?v=")


@requires_db
def test_a_photo_that_is_not_an_image_or_too_big_is_refused(live_db, client, enabled, starter_model, monkeypatch):
    from wi_expert.config import get_settings
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", True)
    signed, expert_id = _registered(live_db, client)
    # A picture with no Google account connected on the profile is never shown: initials.
    live_db.sql("UPDATE experts SET avatar_url = 'https://lh3.googleusercontent.com/a/x', google_sub = NULL "
                "WHERE id = :id", id=expert_id)
    avatar = client.get(f"/api/public/experts/{expert_id}").json()["profile"]["avatar"]
    assert avatar["url"] is None and avatar["initials"]
    # Connected (owner, 2026-12-31): the Google account's picture shows.
    live_db.sql("UPDATE experts SET google_sub = 'g-photo' WHERE id = :id", id=expert_id)
    assert client.get(f"/api/public/experts/{expert_id}").json()["profile"]["avatar"]["url"] == \
        "https://lh3.googleusercontent.com/a/x"
    assert signed.post("/api/me/expert/photo", files={"file": ("x.pdf", b"%PDF-1.7" + b"x" * 64)}).status_code == 415
    big = JPEG + b"\x00" * (5 * 1024 * 1024)
    assert signed.post("/api/me/expert/photo", files={"file": ("big.jpg", big)}).status_code == 413
    assert client.get(f"/api/public/experts/{expert_id}/photo").status_code == 404


@requires_db
def test_finishing_keeps_prices_the_expert_set(live_db, client, enabled, starter_model):
    signed, expert_id = _registered(live_db, client)
    rows = live_db.sql("SELECT duration_minutes, price_minor FROM expert_offerings WHERE expert_id = :id",
                       id=expert_id).all()
    assert [(r.duration_minutes, r.price_minor) for r in rows] == [(OFFERING["duration_minutes"], OFFERING["price_minor"])]



def test_default_hours_use_the_experts_own_zone_else_their_markets():
    from wi_expert.expert_calendar import default_hours

    assert default_hours.zone_for("Europe/London", "IN") == "Europe/London"
    assert default_hours.zone_for(None, "IN") == "Asia/Kolkata"
    assert default_hours.zone_for("Not/AZone", "US") == "America/New_York"
    assert default_hours.zone_for(None, None) == "UTC"


def test_an_empty_expert_model_stops_the_service_outside_development(monkeypatch):
    # Owner, 2026-12-20: two matches silently fell back to gpt-4o at ~70x the cost.
    import pytest

    from wi_expert.config import AppConfig, Settings, SigningConfig

    def settings() -> Settings:   # the sections are built at import: build them again with this env
        return Settings(app=AppConfig(), signing=SigningConfig())

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("EXPERT_SIGNING_KEY", "a-real-secret-for-this-test-only-0123456789")
    monkeypatch.setenv("EXPERT_LLM_MODEL", "  ")
    with pytest.raises(RuntimeError, match="EXPERT_LLM_MODEL"):
        settings()
    monkeypatch.setenv("EXPERT_LLM_MODEL", "gpt-6-luna")
    assert settings().app.expert_llm_model == "gpt-6-luna"
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("EXPERT_LLM_MODEL", "")
    assert settings().app.expert_llm_model == ""                       # local runs may leave it empty
