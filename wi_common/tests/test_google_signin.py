"""Continue with Google - the website's only sign-in (wi_web_service/auth/google_signin.py),
against a disposable Postgres in mock mode: a new Google identity gets a new
account, a known one lands in its own account (by its connected Google
account first, then by email), and the flow only finishes in the browser
that started it, once."""
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select

from wi_common.db.models import GoogleConnection, User
from wi_common.tests.test_web_live_db import client, live_db, requires_db  # noqa: F401 - fixtures
from wi_web_service.auth import google_signin, session
from wi_web_service.config import get_settings


@pytest.fixture
def mock_mode(monkeypatch):
    app = get_settings().app
    monkeypatch.setattr(app, "google_signin_mode", "mock")
    monkeypatch.setattr(app, "env", "development")
    return app


def _start(client, email):  # noqa: F811
    response = client.get("/auth/google", params={"mock_email": email}, follow_redirects=False)
    assert response.status_code == 307 and response.headers["location"].startswith("/auth/google/callback?")
    return response.headers["location"]


def _sign_in(client, email):  # noqa: F811
    return client.get(_start(client, email), follow_redirects=False)


def _error(response):
    assert response.status_code == 303
    location = urlsplit(response.headers["location"])
    assert location.path == "/login"
    return parse_qs(location.query)["error"][0]


def test_mock_is_off_in_production(monkeypatch):
    app = get_settings().app
    monkeypatch.setattr(app, "google_signin_mode", "mock")
    monkeypatch.setattr(app, "env", "production")
    assert app.google_signin() == "off"


@requires_db
def test_off_by_default(live_db, client):  # noqa: F811
    assert client.get("/auth/google", follow_redirects=False).status_code == 503


@requires_db
def test_a_new_google_identity_gets_a_new_account_and_is_signed_in(live_db, client, mock_mode):  # noqa: F811
    response = _sign_in(client, "Asha@Example.com")
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert session.SESSION_COOKIE in response.headers["set-cookie"]
    [user] = live_db.scalars(select(User))
    assert user.email == "asha@example.com" and user.phone_number is None and user.last_login_at is not None


@requires_db
def test_the_same_google_account_comes_back_to_the_same_account(live_db, client, mock_mode):  # noqa: F811
    _sign_in(client, "asha@example.com")
    client.cookies.clear()
    assert _sign_in(client, "asha@example.com").headers["location"] == "/"
    assert len(live_db.scalars(select(User))) == 1


@requires_db
def test_a_whatsapp_user_with_that_google_account_connected_lands_in_their_account(live_db, client, mock_mode):  # noqa: F811
    user = live_db.user(phone_number="+919822061234")
    live_db.add(GoogleConnection(user_id=user.id, google_subject_id="mock-ravi@work.com", google_email="ravi@work.com",
                                 encrypted_refresh_token="x"))
    response = _sign_in(client, "ravi@work.com")
    assert response.headers["location"] == "/"
    assert [u.id for u in live_db.scalars(select(User))] == [user.id]


@requires_db
def test_an_account_with_that_email_is_found_too(live_db, client, mock_mode):  # noqa: F811
    user = live_db.user(phone_number="+919822061235", email="priya@example.com")
    _sign_in(client, "PRIYA@example.com")
    assert [u.id for u in live_db.scalars(select(User))] == [user.id]


@requires_db
def test_the_callback_only_works_in_the_browser_that_started_it(live_db, client, mock_mode):  # noqa: F811
    url = _start(client, "asha@example.com")
    client.cookies.clear()                                   # another browser: no flow cookie
    assert _error(client.get(url, follow_redirects=False)) == "failed"
    assert live_db.scalars(select(User)) == []


@requires_db
def test_a_sign_in_link_works_once(live_db, client, mock_mode):  # noqa: F811
    url = _start(client, "asha@example.com")
    flow = client.cookies.get(google_signin.FLOW_COOKIE)
    assert client.get(url, follow_redirects=False).headers["location"] == "/"
    client.cookies.set(google_signin.FLOW_COOKIE, flow)
    assert _error(client.get(url, follow_redirects=False)) == "failed"


@requires_db
def test_a_full_wi_says_so_and_creates_nothing(live_db, client, mock_mode, monkeypatch):  # noqa: F811
    monkeypatch.setattr(mock_mode, "max_users", 0)
    assert _error(_sign_in(client, "asha@example.com")) == "full"
    assert live_db.scalars(select(User)) == []


@requires_db
def test_google_saying_no_goes_back_to_sign_in(live_db, client, mock_mode):  # noqa: F811
    url = _start(client, "asha@example.com")
    assert _error(client.get(url + "&error=access_denied", follow_redirects=False)) == "failed"


@requires_db
def test_sign_in_can_share_connect_googles_callback_address(live_db, client, mock_mode, monkeypatch):  # noqa: F811
    # Only Connect Google's /auth/callback is registered in the Google client: sign-in comes back there too.
    monkeypatch.setattr(mock_mode, "google_signin_redirect_uri", "https://beta.getwi.app/auth/callback")
    start = client.get("/auth/google", params={"mock_email": "shared@example.com"}, follow_redirects=False)
    location = start.headers["location"]
    assert location.startswith("/auth/callback?")
    response = client.get(location, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/"
    assert client.get("/api/chat/me").json()["kind"] == "member"


def test_only_sign_ins_signed_state_is_taken_for_a_sign_in():
    assert not google_signin.is_signin_state(None)
    assert not google_signin.is_signin_state("random-connect-google-state")
    assert google_signin.is_signin_state(google_signin._issue_state("n", None))
