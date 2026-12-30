"""Google for the expert's identity (expert_onboarding/google.py), against a
disposable Postgres: the modes (off / mock / live, with Google faked at the
edge), the single-use state bound to the session, the locked name and one
Google account per expert.
"""
from urllib.parse import parse_qs, urlsplit

import pytest

from wi_common.config import get_settings as common_settings
from wi_common.google import GoogleProfile
from wi_common.google import connections as oauth
from wi_expert.expert_onboarding import google
from wi_expert.tests.support import client, live_db, requires_db, sign_in  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_onboarding_api import START, enabled  # noqa: F401 - fixture

CONNECT = "/api/me/expert/google/connect"


@pytest.fixture
def mock_google(enabled, monkeypatch):
    monkeypatch.setattr(enabled, "expert_google_mode", "mock")
    monkeypatch.setattr(enabled, "expert_onboarding_return_url", "https://experts.example/onboarding?step=google")
    return enabled


def _expert(live_db, client, phone="+919822061234"):
    user = live_db.user(phone_number=phone)
    signed = sign_in(client, user.id)
    expert_id = signed.post("/api/me/expert", json=START).json()["id"]
    return signed, user, expert_id


def _result(response):
    assert response.status_code == 303
    location = urlsplit(response.headers["location"])
    assert location.netloc == "experts.example" and location.path == "/onboarding"
    query = parse_qs(location.query)
    assert query["step"] == ["google"]
    return query["google"][0]


def _callback_url(signed, **params):
    response = signed.get(CONNECT, params=params, follow_redirects=False)
    assert response.status_code == 307
    return response.headers["location"]


@pytest.mark.parametrize("profile,names", [
    (GoogleProfile(subject_id="1", email="a@x.org", email_verified=True, given_name="Asha", family_name="Rao"),
     ("Asha", "Rao")),
    (GoogleProfile(subject_id="1", email="a@x.org", email_verified=True, name="Priya"), ("Priya", None)),
    (GoogleProfile(subject_id="1", email="a@x.org", email_verified=True, name="Rohan Kumar Desai"),
     ("Rohan", "Kumar Desai")),
])
def test_names_come_from_google(profile, names):
    assert google._names(profile) == names


def test_mock_is_off_in_production(enabled, monkeypatch):
    monkeypatch.setattr(enabled, "expert_google_mode", "mock")
    assert enabled.expert_google() == "mock"
    monkeypatch.setattr(enabled, "env", "production")
    assert enabled.expert_google() == "off"


@requires_db
def test_off_by_default(live_db, client, enabled):
    signed, _, _ = _expert(live_db, client)
    response = signed.get(CONNECT, follow_redirects=False)
    assert response.status_code == 503 and response.json()["detail"]["code"] == "google_unavailable"


@requires_db
def test_mock_connects_a_fixed_identity_once(live_db, client, mock_google):
    signed, _, _ = _expert(live_db, client)
    url = _callback_url(signed, mock_first_name="Rohan", mock_last_name="Desai", mock_email="rohan@example.com")
    assert url.startswith("/auth/expert-google/callback?")
    assert _result(signed.get(url, follow_redirects=False)) == "connected"
    body = signed.get("/api/me/expert").json()
    assert body["identity"] == {"first_name": "Rohan", "last_name": "Desai", "email": "rohan@example.com",
                                "avatar_url": None}
    assert body["next_action"] == "add_source"
    assert _result(signed.get(url, follow_redirects=False)) == "failed"     # the state is single-use


@requires_db
def test_the_state_belongs_to_one_session(live_db, client, mock_google):
    signed, _, _ = _expert(live_db, client)
    url = _callback_url(signed)
    _expert(live_db, client, phone="+919822061235")      # same client, now signed in as someone else
    assert _result(client.get(url, follow_redirects=False)) == "failed"
    tampered = url.replace("state=", "state=x")
    assert _result(client.get(tampered, follow_redirects=False)) == "failed"
    assert _result(client.get("/auth/expert-google/callback?error=access_denied", follow_redirects=False)) == "failed"


@requires_db
def test_a_verified_name_stays_and_a_google_account_is_one_expert(live_db, client, mock_google):
    signed, user, expert_id = _expert(live_db, client)
    live_db.sql("UPDATE experts SET first_name='Rohan', verified_name='Rohan Desai' WHERE id=:id", id=expert_id)
    signed.get(_callback_url(signed, mock_first_name="Someone", mock_email="new@example.com"), follow_redirects=False)
    identity = signed.get("/api/me/expert").json()["identity"]
    assert identity["first_name"] == "Rohan" and identity["email"] == "new@example.com"

    other, _, _ = _expert(live_db, client, phone="+919822061235")
    live_db.sql("UPDATE experts SET google_sub=:sub WHERE id=:id", sub=f"mock-{other_user(live_db)}", id=expert_id)
    assert _result(other.get(_callback_url(other), follow_redirects=False)) == "taken"


def other_user(live_db):
    from sqlalchemy import select

    from wi_common.db.models import User
    return next(u.id for u in live_db.scalars(select(User)) if u.phone_number == "+919822061235")


@requires_db
def test_live_goes_to_google_with_identity_scopes_only(live_db, client, enabled, monkeypatch):
    monkeypatch.setattr(enabled, "expert_google_mode", "live")
    monkeypatch.setattr(enabled, "expert_onboarding_return_url", "https://experts.example/onboarding?step=google")
    signed, _, _ = _expert(live_db, client)
    assert signed.get(CONNECT, follow_redirects=False).status_code == 503        # no Google client configured

    monkeypatch.setattr(common_settings().google, "client_id", "test-client.apps.googleusercontent.com")
    response = signed.get(CONNECT, follow_redirects=False)
    assert response.status_code == 307
    query = parse_qs(urlsplit(response.headers["location"]).query)
    assert query["scope"][0].split() == list(oauth.oauth_manager.IDENTITY_SCOPES)
    assert query["prompt"] == ["select_account"] and query["access_type"] == ["online"]
    assert "code_challenge" in query
    callback = f"/auth/expert-google/callback?state={query['state'][0]}&code=from-google"

    seen = {}

    def exchange(code, redirect_uri, verifier):
        seen.update(code=code, verifier=verifier)
        return GoogleProfile(subject_id="g-123", email="priya@example.com", email_verified=True, name="Priya",
                             picture="https://lh3.googleusercontent.com/a/x")

    monkeypatch.setattr(oauth.oauth_manager, "exchange_identity_code", exchange)
    assert _result(signed.get(callback, follow_redirects=False)) == "connected"
    assert seen["code"] == "from-google" and seen["verifier"]                 # PKCE verifier from the cookie
    identity = signed.get("/api/me/expert").json()["identity"]
    assert identity == {"first_name": "Priya", "last_name": None, "email": "priya@example.com",
                        "avatar_url": "https://lh3.googleusercontent.com/a/x"}


@requires_db
def test_live_refuses_an_unverified_email(live_db, client, enabled, monkeypatch):
    monkeypatch.setattr(enabled, "expert_google_mode", "live")
    monkeypatch.setattr(enabled, "expert_onboarding_return_url", "https://experts.example/onboarding?step=google")
    monkeypatch.setattr(common_settings().google, "client_id", "test-client.apps.googleusercontent.com")
    monkeypatch.setattr(oauth.oauth_manager, "exchange_identity_code", lambda *a: GoogleProfile(
        subject_id="g-1", email="x@example.com", email_verified=False, name="X"))
    signed, _, _ = _expert(live_db, client)
    state = parse_qs(urlsplit(signed.get(CONNECT, follow_redirects=False).headers["location"]).query)["state"][0]
    response = signed.get(f"/auth/expert-google/callback?state={state}&code=c", follow_redirects=False)
    assert _result(response) == "failed"
    assert signed.get("/api/me/expert").json()["identity"] is None


@requires_db
def test_connecting_google_keeps_a_photo_the_expert_uploaded(live_db, client, enabled, monkeypatch):
    monkeypatch.setattr(enabled, "expert_google_mode", "live")
    monkeypatch.setattr(enabled, "expert_onboarding_return_url", "https://experts.example/onboarding?step=google")
    monkeypatch.setattr(common_settings().google, "client_id", "test-client.apps.googleusercontent.com")
    monkeypatch.setattr(oauth.oauth_manager, "exchange_identity_code", lambda *a: GoogleProfile(
        subject_id="g-9", email="asha@example.com", email_verified=True, name="Asha",
        picture="https://lh3.googleusercontent.com/a/y"))
    signed, _, expert_id = _expert(live_db, client)
    uploaded = f"/api/public/experts/{expert_id}/photo?v=1"
    live_db.sql("UPDATE experts SET avatar_url = :u WHERE id = :id", u=uploaded, id=expert_id)
    state = parse_qs(urlsplit(signed.get(CONNECT, follow_redirects=False).headers["location"]).query)["state"][0]
    assert _result(signed.get(f"/auth/expert-google/callback?state={state}&code=c", follow_redirects=False)) == "connected"
    assert signed.get("/api/me/expert").json()["identity"]["avatar_url"] == uploaded
