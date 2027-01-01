"""The expert's Google sign-in (wi_web_service/experts/signin.py, D42/V01)
against a disposable Postgres. Google and wi-expert are faked: what is tested
is the state, the user and connection rows, the notice on each failure and the
session being issued only after wi-expert accepted the sign-in."""
import json
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from wi_common.config import get_settings as common_settings
from wi_common.db.models import GoogleConnection, GoogleConnectionStatus, User
from wi_common.tests.test_web_live_db import client, live_db, requires_db  # noqa: F401 - fixtures
from wi_web_service import main
from wi_web_service.auth import session
from wi_web_service.config import AppConfig, get_settings
from wi_web_service.experts.gate import use_client

TOKEN = "expert-signin-test-token"  # noqa: S105 - a test value
V = "2026-12-01"
CALENDAR = "https://www.googleapis.com/auth/calendar.events"
GMAIL = "https://www.googleapis.com/auth/gmail.readonly"


class FakeExpert:
    """wi-expert as the callback sees it: records the body, answers `status`."""

    def __init__(self) -> None:
        self.status = 200
        self.calls: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        return httpx.Response(self.status, json={"ok": self.status == 200})


@pytest.fixture
def expert(monkeypatch):
    fake = FakeExpert()
    connection = httpx.AsyncClient(transport=httpx.MockTransport(fake), base_url="http://wi-expert")
    previous = use_client(connection)
    monkeypatch.setattr(common_settings().security, "internal_service_token", TOKEN)
    yield fake
    use_client(previous)


@pytest.fixture
def v2(monkeypatch):
    app = get_settings().app
    monkeypatch.setattr(app, "expert_onboarding_v2_enabled", True)
    monkeypatch.setattr(app, "expert_signin_mode", "mock")
    monkeypatch.setattr(app, "expert_signin_redirect_uri",
                        "https://testserver/auth/expert-google/signin-callback")
    return app


def _flow(client, *, tz="Asia/Kolkata", terms=V, mock_email="asha@example.com"):
    params = {"tz": tz, "terms": terms, "sources": "calendar"}
    if mock_email is not None:
        params["mock_email"] = mock_email
    start = client.get("/auth/expert-google", params=params, follow_redirects=False)
    assert start.status_code == 307
    return client.get(start.headers["location"], follow_redirects=False)


def _user(live_db, **fields):  # noqa: F811
    return live_db.user(**fields)


def _connection(live_db, user, *, subject, scopes=None):  # noqa: F811
    return live_db.add(GoogleConnection(
        user_id=user.id, google_subject_id=subject, google_email="asha@example.com",
        encrypted_refresh_token="stored", granted_scopes=scopes or [],
        status=GoogleConnectionStatus.ACTIVE,
    ))


def _signin_body(fake: FakeExpert) -> dict:
    return json.loads(fake.calls[-1].content)


# --- the flag and the public config -------------------------------------------------

def test_the_flag_is_off_by_default_and_read_from_its_variable(monkeypatch):
    monkeypatch.delenv("EXPERT_ONBOARDING_V2_ENABLED", raising=False)
    assert AppConfig(_env_file=None).expert_onboarding_v2_enabled is False
    monkeypatch.setenv("EXPERT_ONBOARDING_V2_ENABLED", "true")
    assert AppConfig(_env_file=None).expert_onboarding_v2_enabled is True


def test_the_public_config_is_public_and_never_cached(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_onboarding_v2_enabled", True)
    monkeypatch.setattr(get_settings().app, "expert_signin_mode", "off")
    client_ = TestClient(main.app)
    response = client_.get("/auth/expert-google/config")
    assert response.status_code == 200
    assert response.json() == {"onboarding_v2": True, "signin_available": False, "onboarding_v3": False}
    assert response.headers["cache-control"] == "no-store"


def test_the_public_config_says_when_sign_up_is_in_the_user_app(monkeypatch):
    # v3 (owner, 2026-12-17): the expert app sends signed-out people to /expert.
    app = get_settings().app
    monkeypatch.setattr(app, "expert_onboarding_v2_enabled", True)
    monkeypatch.setattr(app, "expert_onboarding_v3_enabled", True)
    assert TestClient(main.app).get("/auth/expert-google/config").json()["onboarding_v3"] is True
    monkeypatch.setattr(app, "expert_onboarding_v2_enabled", False)       # v3 needs v2
    assert TestClient(main.app).get("/auth/expert-google/config").json()["onboarding_v3"] is False


def test_the_public_config_follows_the_resolved_mode(monkeypatch):
    app = get_settings().app
    client_ = TestClient(main.app)
    monkeypatch.setattr(app, "expert_onboarding_v2_enabled", True)
    monkeypatch.setattr(app, "expert_signin_mode", "mock")
    assert client_.get("/auth/expert-google/config").json()["signin_available"] is True

    monkeypatch.setattr(app, "env", "production")            # mock is refused there
    assert client_.get("/auth/expert-google/config").json()["signin_available"] is False

    monkeypatch.setattr(app, "env", "development")
    monkeypatch.setattr(app, "expert_signin_mode", "live")
    monkeypatch.setattr(common_settings().google, "client_id", "")
    assert client_.get("/auth/expert-google/config").json()["signin_available"] is False
    monkeypatch.setattr(common_settings().google, "client_id", "test-client")
    assert client_.get("/auth/expert-google/config").json()["signin_available"] is True


# --- the flow -------------------------------------------------------------------------

@requires_db
def test_mock_signin_creates_the_user_without_phone_and_the_calendar_connection(live_db, client, v2, expert):  # noqa: F811
    response = _flow(client)
    assert response.status_code == 303 and response.headers["location"] == "/experts/onboarding"
    assert client.cookies.get(session.SESSION_COOKIE)

    user = live_db.scalars(select(User).where(User.email == "asha@example.com"))[0]
    assert user.phone_number is None
    connection = live_db.scalars(select(GoogleConnection).where(GoogleConnection.user_id == user.id))[0]
    assert connection.status == GoogleConnectionStatus.ACTIVE
    assert CALENDAR in connection.granted_scopes

    body = _signin_body(expert)
    assert body["user_id"] == str(user.id) and body["google_connection_id"] == str(connection.id)
    assert (body["tz"], body["terms_version"]) == ("Asia/Kolkata", V)
    assert body["email"] == "asha@example.com" and body["google_sub"] == "mock-asha@example.com"
    assert (body["first_name"], body["last_name"]) == ("Asha", "Mock")


@requires_db
def test_signing_in_again_does_not_duplicate_anything(live_db, client, v2, expert):  # noqa: F811
    _flow(client)
    _flow(client)
    assert len(live_db.scalars(select(User))) == 1
    assert len(live_db.scalars(select(GoogleConnection))) == 1
    assert len(expert.calls) == 2


@requires_db
def test_an_email_in_another_case_does_not_create_a_second_user(live_db, client, v2, expert):  # noqa: F811
    existing = _user(live_db, email="Asha@Example.com")
    _flow(client, mock_email="asha@example.com")
    assert [u.id for u in live_db.scalars(select(User))] == [existing.id]
    assert _signin_body(expert)["user_id"] == str(existing.id)


@requires_db
def test_a_user_with_gmail_connected_keeps_its_scopes(live_db, client, v2, expert):  # noqa: F811
    user = _user(live_db, email="asha@example.com")
    _connection(live_db, user, subject="mock-asha@example.com", scopes=[GMAIL])
    _flow(client)
    connection = live_db.scalars(select(GoogleConnection).where(GoogleConnection.user_id == user.id))[0]
    assert set(connection.granted_scopes) >= {GMAIL, CALENDAR}


@requires_db
def test_a_stale_terms_version_goes_back_to_start_with_the_notice(live_db, client, v2, expert):  # noqa: F811
    expert.status = 409
    response = _flow(client, terms="2020-01-01")
    assert response.headers["location"].startswith("/experts/onboarding/start?google=terms")
    assert not client.cookies.get(session.SESSION_COOKIE)


def test_a_bad_or_reused_state_never_signs_in(client, live_db, v2, expert):  # noqa: F811
    assert client.get("/auth/expert-google/signin-callback", params={"state": "bad", "code": "code"},
                      follow_redirects=False).headers["location"].startswith("/experts/onboarding/start?google=failed")
    first = _flow(client)
    assert first.headers["location"] == "/experts/onboarding"
    client.cookies.delete(session.SESSION_COOKIE)
    start = client.get("/auth/expert-google", params={"tz": "Asia/Kolkata", "terms": V, "sources": "calendar", "mock_email": "a@b.co"},
                       follow_redirects=False)
    location = start.headers["location"]
    assert client.get(location, follow_redirects=False).status_code == 303
    client.cookies.delete(session.SESSION_COOKIE)
    replay = client.get(location, follow_redirects=False)
    assert replay.headers["location"].startswith("/experts/onboarding/start?google=failed")
    assert not client.cookies.get(session.SESSION_COOKIE)


def test_the_expert_server_being_down_never_issues_a_session(client, live_db, v2, expert):  # noqa: F811
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    connection = httpx.AsyncClient(transport=httpx.MockTransport(down), base_url="http://wi-expert")
    previous = use_client(connection)
    try:
        response = _flow(client)
    finally:
        use_client(previous)
    assert response.headers["location"].startswith("/experts/onboarding/start?google=failed")
    assert not client.cookies.get(session.SESSION_COOKIE)


def test_with_the_flag_off_the_routes_do_not_exist(client, monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_onboarding_v2_enabled", False)
    assert client.get("/auth/expert-google", params={"terms": V}).status_code == 404
    assert client.get("/auth/expert-google/signin-callback").status_code == 404


def test_the_resolved_mode_off_answers_503(client, v2, monkeypatch):
    monkeypatch.setattr(v2, "expert_signin_mode", "off")
    assert client.get("/auth/expert-google", params={"terms": V}).status_code == 503


def test_mock_in_production_is_refused(client, v2, expert, monkeypatch):  # noqa: F811
    monkeypatch.setattr(v2, "env", "production")
    assert client.get("/auth/expert-google", params={"terms": V}).status_code == 503


def test_live_asks_for_identity_and_calendar_events_only(client, v2, monkeypatch):
    monkeypatch.setattr(v2, "expert_signin_mode", "live")
    monkeypatch.setattr(common_settings().google, "client_id", "test-client")
    response = client.get("/auth/expert-google", params={"tz": "Asia/Kolkata", "terms": V, "sources": "calendar"},
                          follow_redirects=False)
    assert response.status_code == 307
    url = response.headers["location"]
    assert urlparse(url).netloc == "accounts.google.com"
    query = parse_qs(urlparse(url).query)
    scopes = query["scope"][0].split()
    assert CALENDAR in scopes
    assert "https://www.googleapis.com/auth/calendar" not in scopes
    assert query["access_type"] == ["offline"] and "state" in query


# --- v3: the sign-up canvas (owner, 2026-12-16/17) -----------------------------------

@pytest.fixture
def v3(v2):
    v2.expert_onboarding_v3_enabled = True
    yield v2
    v2.expert_onboarding_v3_enabled = False


@requires_db
def test_v3_google_attaches_to_the_signed_in_account_and_returns_to_the_sign_up(live_db, client, v3, expert):  # noqa: F811
    from wi_common.tests.test_web_live_db import sign_in

    asha = _user(live_db, phone_number="+918000000051")
    signed = sign_in(client, asha.id)
    start = signed.get("/auth/expert-google", params={"tz": "Asia/Kolkata", "sources": "gmail,calendar", "mock_email": "asha@example.com"},
                       follow_redirects=False)
    back = signed.get(start.headers["location"], follow_redirects=False)
    assert back.status_code == 303 and back.headers["location"] == "/expert?google=ok"
    [connection] = live_db.scalars(select(GoogleConnection))
    assert connection.user_id == asha.id and GMAIL in connection.granted_scopes and CALENDAR in connection.granted_scopes
    body = _signin_body(expert)
    assert body["user_id"] == str(asha.id) and body["terms_version"] is None
    assert len(live_db.scalars(select(User))) == 1                     # no second account by email


@requires_db
def test_full_expert_consent_replaces_old_permissions(live_db):  # noqa: F811
    from types import SimpleNamespace

    from wi_common.tests.test_web_live_db import run
    from wi_web_service.experts.signin import _store_user

    user = _user(live_db, phone_number="+918000000052")
    old = _connection(live_db, user, subject="g-asha", scopes=[GMAIL, CALENDAR])
    profile = SimpleNamespace(email=old.google_email, subject_id=old.google_subject_id, name="Asha", picture=None)
    run(_store_user(profile, "new", [CALENDAR], str(user.id)))
    assert live_db.get(GoogleConnection, old.id).granted_scopes == [CALENDAR]


@requires_db
def test_v3_without_a_session_goes_back_to_the_sign_up(client, live_db, v3, expert):  # noqa: F811
    start = client.get("/auth/expert-google", params={"tz": "Asia/Kolkata"}, follow_redirects=False)
    assert start.status_code == 303 and start.headers["location"] == "/expert"
    assert expert.calls == []


@requires_db
def test_v3_a_google_already_connected_as_a_user_makes_the_expert_without_a_second_consent(live_db, client, v3, expert):  # noqa: F811
    """Owner, 2026-12-17: one Google account serves both sides."""
    from wi_common.tests.test_web_live_db import sign_in

    asha = _user(live_db, phone_number="+918000000052", name="Asha Rao")
    connection = _connection(live_db, asha, subject="g-asha", scopes=[GMAIL, CALENDAR])
    signed = sign_in(client, asha.id)
    assert signed.get("/auth/expert-google/connected").json() == {"connected": True, "email": "asha@example.com",
                                                                   "ready": True}
    assert signed.post("/auth/expert-google/use-connected", json={"tz": "Asia/Kolkata"}).json() == {"status": "ok"}
    body = _signin_body(expert)
    assert body["google_connection_id"] == str(connection.id) and body["first_name"] == "Asha"
    assert body["last_name"] == "Rao" and body["google_sub"] == "g-asha" and body["terms_version"] is None


@requires_db
def test_v3_a_connected_google_without_calendar_must_add_it_first(live_db, client, v3, expert):  # noqa: F811
    from wi_common.tests.test_web_live_db import sign_in

    asha = _user(live_db, phone_number="+918000000053")
    _connection(live_db, asha, subject="g-asha-2", scopes=[GMAIL])
    signed = sign_in(client, asha.id)
    assert signed.get("/auth/expert-google/connected").json()["ready"] is False
    assert signed.post("/auth/expert-google/use-connected", json={}).status_code == 409
    assert expert.calls == []


@requires_db
def test_expert_cannot_replace_existing_identity(live_db, client, v3, expert):  # noqa: F811
    from wi_common.tests.test_web_live_db import sign_in

    user = _user(live_db, phone_number="+918000000054", name="Asha")
    connection = _connection(live_db, user, subject="original", scopes=[GMAIL])
    signed = sign_in(client, user.id)
    start = signed.get("/auth/expert-google", params={"sources": "gmail,calendar", "mock_email": "other@example.com"}, follow_redirects=False)
    back = signed.get(start.headers["location"], follow_redirects=False)
    assert back.headers["location"] == "/expert?google=account"
    assert [c.id for c in live_db.scalars(select(GoogleConnection))] == [connection.id]
    assert live_db.get(User, user.id).name == "Asha"
    assert not expert.calls


def test_v2_review_only_offers_calendar(client, v2):  # noqa: F811
    page = client.get("/auth/expert-google", params={"terms": V})
    assert page.status_code == 200 and 'data-google-review="calendar"' in page.text
    assert not page.cookies
    assert client.get("/auth/expert-google", params={"terms": V, "sources": "gmail,calendar"}).status_code == 400


@requires_db
@pytest.mark.parametrize("prior_gmail", [False, True])
def test_calendar_only_signup_respects_the_choice_and_keeps_existing_gmail(
    live_db, client, v3, expert, prior_gmail,  # noqa: F811
):
    from wi_common.tests.test_web_live_db import sign_in

    user = _user(live_db, phone_number="+918000000055")
    if prior_gmail:
        _connection(live_db, user, subject="mock-asha@example.com", scopes=[GMAIL])
    signed = sign_in(client, user.id)
    page = signed.get("/auth/expert-google", params={"tz": "Asia/Kolkata"})
    assert 'data-google-review="expert"' in page.text and not page.cookies
    assert signed.get("/auth/expert-google?sources=gmail").status_code == 400
    start = signed.get("/auth/expert-google", params={
        "sources": "calendar", "tz": "Asia/Kolkata", "mock_email": "asha@example.com",
    }, follow_redirects=False)
    # Only the signed state determines permissions, never callback parameters.
    back = signed.get(start.headers["location"] + "&sources=gmail,calendar", follow_redirects=False)
    assert back.headers["location"] == "/expert?google=ok"
    [connection] = live_db.scalars(select(GoogleConnection))
    assert CALENDAR in connection.granted_scopes
    assert (GMAIL in connection.granted_scopes) == prior_gmail
    assert _signin_body(expert)["tz"] == "Asia/Kolkata"


@requires_db
def test_expert_declining_calendar_can_retry_without_replacing_grant(
    live_db, client, v3, expert, monkeypatch,  # noqa: F811
):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from wi_common.tests.test_web_live_db import sign_in
    from wi_web_service.experts.signin import oauth_manager

    user = _user(live_db, phone_number="+918000000056")
    existing = _connection(live_db, user, subject="original", scopes=[GMAIL])
    signed = sign_in(client, user.id)
    monkeypatch.setattr(v3, "expert_signin_mode", "live")
    monkeypatch.setattr(common_settings().google, "client_id", "test-client")
    exchange = AsyncMock(return_value={
        "profile": SimpleNamespace(email="asha@example.com", email_verified=True, subject_id="original"),
        "refresh_token": "replacement", "scopes": [GMAIL],
    })
    monkeypatch.setattr(oauth_manager, "exchange_code_for_tokens", exchange)
    start = signed.get("/auth/expert-google?sources=calendar", follow_redirects=False)
    query = parse_qs(urlparse(start.headers["location"]).query)
    assert CALENDAR in query["scope"][0] and "gmail" not in query["scope"][0]
    back = signed.get("/auth/expert-google/signin-callback", params={"state": query["state"][0], "code": "c"},
                      follow_redirects=False)
    assert back.headers["location"] == "/expert?google=permission"
    assert not expert.calls
    assert exchange.await_args.args[2] == [CALENDAR]
    assert live_db.get(GoogleConnection, existing.id).encrypted_refresh_token == "stored"
