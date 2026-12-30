"""POST /internal/experts/signin (D42/V01): the expert side of the Google
sign-in, against a disposable Postgres. The caller is wi-web-service with the
service token; the browser round trip is wi_common/tests/test_expert_signin.py.
"""
import uuid

import pytest
from sqlalchemy import select

from wi_common.db.models import Expert, ExpertConsent, GoogleConnection, GoogleConnectionStatus
from wi_expert.config import get_settings
from wi_expert.expert_onboarding import rules
from wi_expert.tests.support import client, live_db, requires_db, sign_in  # noqa: F401 - fixtures

V = rules.CURRENT_CONSENTS["IN"]["terms"]


@pytest.fixture
def v2(monkeypatch):
    app = get_settings().app
    monkeypatch.setattr(app, "expert_onboarding_enabled", True)
    monkeypatch.setattr(app, "expert_onboarding_v2_enabled", True)
    return app


def _user(live_db, **fields):  # noqa: F811
    return live_db.user(**fields)


def _connection(live_db, user, *, subject="google-sub-1"):  # noqa: F811
    return live_db.add(GoogleConnection(
        user_id=user.id, google_subject_id=subject, google_email="asha@example.com",
        encrypted_refresh_token="stored", status=GoogleConnectionStatus.ACTIVE,
    ))


def _body(user, connection, **overrides) -> dict:
    body = {
        "user_id": str(user.id), "google_connection_id": str(connection.id), "tz": "Asia/Kolkata",
        "terms_version": V, "first_name": "Asha", "last_name": "Rao", "email": "asha@example.com",
        "avatar_url": "https://img.test/a.png", "google_sub": "google-sub-1",
    }
    body.update(overrides)
    return body


# --- the market -------------------------------------------------------------------

@pytest.mark.parametrize("tz,market", [
    ("Asia/Kolkata", "IN"), ("Asia/Calcutta", "IN"),
    ("America/New_York", "US"), ("Europe/Madrid", "US"), (None, "US"), ("garbage", "US"),
])
def test_the_market_comes_from_the_browser_time_zone(tz, market):
    assert rules.market_of_timezone(tz) == market


# --- the route --------------------------------------------------------------------

@requires_db
def test_signin_creates_the_expert_with_the_market_and_consents(live_db, client, v2):  # noqa: F811
    user = _user(live_db)
    connection = _connection(live_db, user)
    response = client.post("/internal/experts/signin", json=_body(user, connection))
    assert response.status_code == 200
    out = response.json()
    assert out["market"] == "IN" and out["lifecycle"] == "onboarding"
    assert out["identity"] == {
        "first_name": "Asha", "last_name": "Rao", "email": "asha@example.com",
        "avatar_url": "https://img.test/a.png",
    }
    expert = live_db.get(Expert, uuid.UUID(out["id"]))
    assert (expert.google_sub, expert.calendar_google_connection_id) == ("google-sub-1", connection.id)
    consents = live_db.scalars(select(ExpertConsent).where(ExpertConsent.expert_id == expert.id))
    assert {(c.kind, c.version, c.market) for c in consents} == {
        ("terms", V, "IN"), ("privacy_notice", rules.CURRENT_CONSENTS["IN"]["privacy_notice"], "IN"),
    }


@requires_db
def test_a_time_zone_outside_india_opens_the_us_market(live_db, client, v2):  # noqa: F811
    user = _user(live_db)
    connection = _connection(live_db, user)
    out = client.post("/internal/experts/signin", json=_body(user, connection, tz="Europe/Madrid")).json()
    assert out["market"] == "US"


@requires_db
def test_an_existing_expert_only_gets_the_calendar_connection_updated(live_db, client, v2):  # noqa: F811
    user = _user(live_db)
    old_connection = _connection(live_db, user, subject="google-sub-1")
    live_db.sql("UPDATE google_connections SET status = 'DISCONNECTED', encrypted_refresh_token = '' WHERE id = :id",
                id=old_connection.id)
    new_connection = _connection(live_db, user, subject="google-sub-2")
    expert = live_db.add(Expert(user_id=user.id, market="US", lifecycle="silver",
                                first_name="Old", email="old@example.com", calendar_google_connection_id=old_connection.id))
    response = client.post("/internal/experts/signin", json=_body(
        user, new_connection, tz="Asia/Kolkata", first_name="New", google_sub="google-sub-2",
    ))
    assert response.status_code == 200
    changed = live_db.get(Expert, expert.id)
    assert changed.calendar_google_connection_id == new_connection.id
    assert (changed.market, changed.first_name, changed.email) == ("US", "Old", "old@example.com")
    assert live_db.scalars(select(ExpertConsent).where(ExpertConsent.expert_id == expert.id)) == []
    assert len(live_db.scalars(select(GoogleConnection))) == 2


@requires_db
def test_a_stale_terms_version_is_a_409_and_creates_nothing(live_db, client, v2):  # noqa: F811
    user = _user(live_db)
    connection = _connection(live_db, user)
    response = client.post("/internal/experts/signin", json=_body(user, connection, terms_version="2020-01-01"))
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "terms_changed"
    assert live_db.scalars(select(Expert)) == []


@requires_db
def test_a_connection_of_another_user_is_refused(live_db, client, v2):  # noqa: F811
    user, other = _user(live_db), _user(live_db)
    connection = _connection(live_db, other)
    response = client.post("/internal/experts/signin", json=_body(user, connection))
    assert response.status_code == 422
    assert live_db.scalars(select(Expert)) == []


@requires_db
def test_with_v2_off_the_route_is_404(live_db, client, v2):  # noqa: F811
    user = _user(live_db)
    connection = _connection(live_db, user)
    v2.expert_onboarding_v2_enabled = False
    assert client.post("/internal/experts/signin", json=_body(user, connection)).status_code == 404


@requires_db
def test_with_v2_on_the_phone_creation_route_is_404(live_db, client, v2):  # noqa: F811
    user = _user(live_db, phone_number="+919800000001")
    signed = sign_in(client, user.id)
    response = signed.post("/api/me/expert", json={"consents": [
        {"kind": "terms", "version": V}, {"kind": "privacy_notice", "version": V},
    ]})
    assert response.status_code == 404
    assert live_db.scalars(select(Expert)) == []
