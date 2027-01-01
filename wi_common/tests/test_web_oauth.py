"""The Google consent flow (wi_web_service/auth/oauth.py and its routes in
main.py) against a disposable Postgres: building the consent URL (local, no
network), then the callback's token exchange (faked - Google is never
called) and the real User / GoogleConnection upserts it does."""
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import (
    GoogleConnection,
    GoogleConnectionStatus,
    User,
)
from wi_common.tests.test_web_live_db import client, live_db, requires_db, run, sign_in  # noqa: F401 - fixtures
from wi_common.tests.web_routes import patch_routes
from wi_web_service.auth import oauth
from wi_web_service.connectors import google_routes

GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


# --- building the Google consent URL --------------------------------------------------

def test_the_consent_url_asks_only_for_what_was_requested():
    url, verifier = oauth.build_authorization_url(["gmail"], "https://app.test/auth/callback", "the-state")
    query = parse_qs(urlparse(url).query)

    assert urlparse(url).netloc == "accounts.google.com"
    assert query["state"] == ["the-state"] and query["redirect_uri"] == ["https://app.test/auth/callback"]
    assert query["access_type"] == ["offline"] and query["code_challenge_method"] == ["S256"]
    scopes = query["scope"][0].split()
    assert GMAIL_SCOPE in scopes and not any("calendar" in s for s in scopes)
    assert verifier and verifier not in url   # only the challenge travels


def test_an_unknown_source_is_refused():
    with pytest.raises(ValueError, match="Unknown source"):
        oauth.build_authorization_url(["gmail", "contacts"], "https://app.test/cb", "s")


def test_connecting_google_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(get_data_access_settings().feature_flags, "google_connectors_enabled", False)
    with pytest.raises(ValueError, match="temporarily disabled"):
        oauth.build_authorization_url(["gmail"], "https://app.test/cb", "s")


def test_states_are_unguessable():
    assert len({oauth.generate_state() for _ in range(50)}) == 50


# --- the Google callback's database work ----------------------------------------------

@pytest.fixture
def google_says(monkeypatch):
    """Fakes Google's token exchange; returns a mutable profile."""
    profile = SimpleNamespace(email="Asha@Example.com", email_verified=True, name="Asha R",
                              picture="https://img.test/a.png", subject_id="google-sub-1")
    exchange = AsyncMock(side_effect=lambda *a: {
        "profile": profile, "refresh_token": "refresh-1", "scopes": [GMAIL_SCOPE, GMAIL_SCOPE, "openid"],
    })
    monkeypatch.setattr(oauth.oauth_manager, "exchange_code_for_tokens", exchange)
    return SimpleNamespace(profile=profile, exchange=exchange)


def _connections(live_db, user_id):  # noqa: F811
    return live_db.scalars(select(GoogleConnection).where(GoogleConnection.user_id == user_id))


@requires_db
def test_google_attaches_to_the_onboarding_user(live_db, google_says):  # noqa: F811
    asha = live_db.user(phone_number="+918000000001")

    connection, is_new = run(oauth.complete_connection("code", "https://app.test/cb", ["gmail"], "verifier", asha.id))

    assert is_new is True and connection.user_id == asha.id
    _code, _redirect, scopes, verifier = google_says.exchange.await_args.args
    assert GMAIL_SCOPE in scopes and verifier == "verifier"
    user = live_db.get(User, asha.id)
    assert (user.email, user.name, user.avatar_url) == ("Asha@Example.com", "Asha R", "https://img.test/a.png")
    (stored,) = _connections(live_db, asha.id)
    assert stored.google_email == "asha@example.com"   # one canonical form for Pub/Sub lookups
    assert stored.status == GoogleConnectionStatus.ACTIVE and stored.google_subject_id == "google-sub-1"
    assert "refresh-1" not in stored.encrypted_refresh_token
    assert oauth.encryption.decrypt(stored.encrypted_refresh_token) == {"refresh_token": "refresh-1"}


@requires_db
def test_reconnecting_updates_the_same_connection_and_replaces_the_scopes(live_db, google_says):  # noqa: F811
    asha = live_db.user(phone_number="+918000000001")
    first, _ = run(oauth.complete_connection("c1", "https://app.test/cb", ["gmail"], None, asha.id))
    live_db.sql("UPDATE google_connections SET granted_scopes = ARRAY['gmail.metadata'], status = 'DISCONNECTED'")
    google_says.profile.picture = None
    google_says.profile.name = None

    second, is_new = run(oauth.complete_connection("c2", "https://app.test/cb", ["gmail"], None, asha.id))

    assert is_new is False and second.id == first.id
    (stored,) = _connections(live_db, asha.id)
    assert stored.granted_scopes == sorted({GMAIL_SCOPE, "openid"}) and stored.status == GoogleConnectionStatus.ACTIVE
    user = live_db.get(User, asha.id)
    assert user.name == "Asha" and user.avatar_url == "https://img.test/a.png"   # name from the email, picture kept


@requires_db
def test_a_real_connection_retires_a_demo_one(live_db, google_says):  # noqa: F811
    asha = live_db.user(phone_number="+918000000001")
    demo = live_db.add(GoogleConnection(user_id=asha.id, google_subject_id="demo", google_email="demo@example.com",
                                        encrypted_refresh_token="x", is_demo=True))

    run(oauth.complete_connection("c", "https://app.test/cb", ["gmail"], None, asha.id))

    stored = live_db.get(GoogleConnection, demo.id)
    assert stored.status == GoogleConnectionStatus.DISCONNECTED and stored.disconnected_at is not None


@requires_db
def test_without_an_onboarding_user_google_matches_by_email(live_db, google_says):  # noqa: F811
    existing = live_db.user(email="Asha@Example.com", name="Old name")
    connection, _ = run(oauth.complete_connection("c", "https://app.test/cb", ["gmail"]))
    assert connection.user_id == existing.id
    assert live_db.get(User, existing.id).name == "Asha R"


@requires_db
def test_a_vanished_onboarding_user_falls_back_to_a_new_account(live_db, google_says):  # noqa: F811
    connection, is_new = run(oauth.complete_connection("c", "https://app.test/cb", ["gmail"], None, uuid.uuid4()))

    assert is_new is True
    user = live_db.get(User, connection.user_id)
    assert user.email == "Asha@Example.com" and user.invite_code


@requires_db
def test_an_unverified_google_email_is_refused_and_nothing_is_stored(live_db, google_says):  # noqa: F811
    asha = live_db.user(phone_number="+918000000001")
    google_says.profile.email_verified = False

    with pytest.raises(ValueError, match="not verified"):
        run(oauth.complete_connection("c", "https://app.test/cb", ["gmail"], None, asha.id))
    assert _connections(live_db, asha.id) == []
    assert live_db.get(User, asha.id).email is None


# --- the Google routes ----------------------------------------------------------------

@requires_db
@pytest.mark.parametrize("path", ["/connect/google", "/api/connectors/google/connect"])
def test_review_precedes_google_and_only_requests_selected_apps(client, live_db, path):  # noqa: F811
    asha = live_db.user(phone_number="+918000000001")
    sign_in(client, asha.id)

    page = client.get(path, params={"sources": "gmail"}, follow_redirects=False)
    assert page.status_code == 200 and 'data-google-review="user"' in page.text
    assert google_routes.STATE_COOKIE not in page.cookies
    assert google_routes.PKCE_VERIFIER_COOKIE not in page.cookies
    response = client.get("/connect/google/start", params={"sources": "gmail"}, follow_redirects=False)
    scopes = parse_qs(urlparse(response.headers["location"]).query)["scope"][0].split()
    assert GMAIL_SCOPE in scopes and not any("calendar" in scope for scope in scopes)

    assert response.status_code == 307 and response.headers["location"].startswith("https://accounts.google.com/")
    assert response.cookies[google_routes.SOURCES_COOKIE] == "gmail"
    assert response.cookies[google_routes.ONBOARDING_USER_ID_COOKIE] == str(asha.id)   # always this session's user


@requires_db
def test_an_unknown_source_on_the_connect_route_is_a_400(client, live_db):  # noqa: F811
    sign_in(client, live_db.user(phone_number="+918000000001").id)
    response = client.get("/api/connectors/google/connect", params={"sources": "gmail,drive"}, follow_redirects=False)
    assert response.status_code == 400 and "Unknown source" in response.json()["detail"]


@requires_db
def test_a_full_google_round_trip_lands_on_the_workspace(client, live_db, google_says, monkeypatch):  # noqa: F811
    watch, notify = AsyncMock(), AsyncMock()
    patch_routes(monkeypatch, "register_gmail_watch", watch)
    patch_routes(monkeypatch, "notify_google_connected", notify)
    asha = live_db.user(phone_number="+918000000001")
    sign_in(client, asha.id)
    consent = client.get("/connect/google/start?sources=gmail,calendar", follow_redirects=False)
    state = parse_qs(urlparse(consent.headers["location"]).query)["state"][0]

    response = client.get("/auth/callback", params={"code": "c", "state": state}, follow_redirects=False)

    assert response.status_code == 303 and response.headers["location"] == "/workspace"
    assert len(_connections(live_db, asha.id)) == 1
    watch.assert_awaited_once_with(str(asha.id))
    notify.assert_awaited_once_with(str(asha.id))




@requires_db
def test_missing_refresh_token_does_not_replace_working_grant(live_db, google_says, monkeypatch):  # noqa: F811
    user = live_db.user(phone_number="+918000000001")
    first, _ = run(oauth.complete_connection("a", "https://app.test/cb", ["gmail"], None, user.id))
    exchange = oauth.oauth_manager.exchange_code_for_tokens

    async def incomplete(*args):
        data = await exchange(*args)
        return {**data, "refresh_token": None}

    monkeypatch.setattr(oauth.oauth_manager, "exchange_code_for_tokens", incomplete)
    with pytest.raises(ValueError, match="reconnect"):
        run(oauth.complete_connection("b", "https://app.test/cb", ["gmail"], None, user.id))
    assert live_db.get(GoogleConnection, first.id).encrypted_refresh_token == first.encrypted_refresh_token


@pytest.mark.parametrize("status", ["ACTIVE", "REAUTH_REQUIRED", "ERROR"])
@requires_db
def test_different_account_cannot_replace_identity(live_db, google_says, status):  # noqa: F811
    from wi_common.google.connections import DifferentGoogleAccount

    user = live_db.user(phone_number="+918000000001")
    first, _ = run(oauth.complete_connection("a", "https://app.test/cb", ["gmail"], None, user.id))
    live_db.sql("UPDATE google_connections SET status = :status", status=status)
    google_says.profile.subject_id = "other"
    google_says.profile.email = "other@example.test"
    with pytest.raises(DifferentGoogleAccount):
        run(oauth.complete_connection("b", "https://app.test/cb", ["gmail"], None, user.id))
    assert live_db.get(User, user.id).email.lower() == first.google_email
    assert len(_connections(live_db, user.id)) == 1
    live_db.sql("UPDATE google_connections SET status = 'DISCONNECTED'")
    second, _ = run(oauth.complete_connection("c", "https://app.test/cb", ["gmail"], None, user.id))
    assert second.id != first.id and second.google_subject_id == "other"


@requires_db
def test_simultaneous_first_callbacks_allow_only_one_subject(live_db, google_says, monkeypatch):  # noqa: F811
    import asyncio
    from copy import copy

    from wi_common.google.connections import DifferentGoogleAccount

    user = live_db.user(phone_number="+918000000001")

    async def exchange(code, *args):
        profile = copy(google_says.profile)
        profile.subject_id = code
        return {"profile": profile, "refresh_token": "refresh", "scopes": [GMAIL_SCOPE]}

    monkeypatch.setattr(oauth.oauth_manager, "exchange_code_for_tokens", exchange)

    async def attempt():
        return await asyncio.gather(*(
            oauth.complete_connection(code, "https://app.test/cb", ["gmail"], None, user.id) for code in ["a", "b"]
        ), return_exceptions=True)

    outcomes = run(attempt())
    assert sum(isinstance(r, DifferentGoogleAccount) for r in outcomes) == 1
    assert len(_connections(live_db, user.id)) == 1


@requires_db
def test_booking_review_is_a_real_page_before_the_expert_front_catch_all(client, live_db):  # noqa: F811
    sign_in(client, live_db.user(phone_number="+918000000001").id)
    page = client.get("/experts/calendar/google/connect", follow_redirects=False)
    assert page.status_code == 200 and 'data-google-review="booking"' in page.text
    assert not page.cookies and page.headers["cache-control"] == "no-store"
    assert "/static/google-connect/dialog.js" in page.text
    assert client.get("/static/google-connect/dialog.js").status_code == 200
    assert client.get("/static/google-connect/dialog.css").status_code == 200


@requires_db
@pytest.mark.parametrize("sources", ["", "calendar,calendar", "gmail,drive"])
def test_google_start_rejects_bad_choices_before_setting_cookies(client, live_db, sources):  # noqa: F811
    sign_in(client, live_db.user(phone_number="+918000000001").id)
    response = client.get("/connect/google/start", params={"sources": sources}, follow_redirects=False)
    assert response.status_code == 400 and not response.cookies
