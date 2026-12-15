"""Google and Swiggy consent flows (wi_web_service/auth/oauth.py,
auth/swiggy_oauth.py and their routes in main.py) against a disposable
Postgres: building the consent URL (local, no network), then the callback's
token exchange (faked - Google and Swiggy are never called) and the real
User / GoogleConnection / SwiggyConnection upserts it does."""
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import (
    GoogleConnection,
    GoogleConnectionStatus,
    SwiggyConnection,
    SwiggyConnectionStatus,
    User,
)
from wi_common.security.whatsapp_signing import mint_token
from wi_common.swiggy.oauth import SwiggyTokens
from wi_common.tests.test_web_live_db import client, live_db, requires_db, run, sign_in  # noqa: F401 - fixtures
from wi_web_service import main
from wi_web_service.auth import oauth, swiggy_oauth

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
def test_connecting_a_second_google_account_keeps_the_accounts_own_email(live_db, google_says):  # noqa: F811
    """The account's email is how Google sign-in finds it: a connector never replaces it."""
    asha = live_db.user(phone_number="+918000000001", email="asha.own@example.com")
    run(oauth.complete_connection("c", "https://app.test/cb", ["gmail"], None, asha.id))
    assert live_db.get(User, asha.id).email == "asha.own@example.com"
    (stored,) = _connections(live_db, asha.id)
    assert stored.google_email == "asha@example.com"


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
def test_the_disclosure_page_and_the_redirect_to_google(client, live_db):  # noqa: F811
    asha = live_db.user(phone_number="+918000000001")
    sign_in(client, asha.id)

    assert client.get("/connect/google").status_code == 200
    response = client.get("/api/connectors/google/connect", params={"sources": "gmail"}, follow_redirects=False)

    assert response.status_code == 307 and response.headers["location"].startswith("https://accounts.google.com/")
    assert response.cookies[main.SOURCES_COOKIE] == "gmail"
    assert response.cookies[main.ONBOARDING_USER_ID_COOKIE] == str(asha.id)   # always this session's user


@requires_db
def test_an_unknown_source_on_the_connect_route_is_a_400(client, live_db):  # noqa: F811
    sign_in(client, live_db.user(phone_number="+918000000001").id)
    response = client.get("/api/connectors/google/connect", params={"sources": "gmail,drive"}, follow_redirects=False)
    assert response.status_code == 400 and "Unknown source" in response.json()["detail"]


@requires_db
def test_a_full_google_round_trip_lands_on_the_workspace(client, live_db, google_says, monkeypatch):  # noqa: F811
    watch, notify = AsyncMock(), AsyncMock()
    monkeypatch.setattr(main, "register_gmail_watch", watch)
    monkeypatch.setattr(main, "notify_google_connected", notify)
    asha = live_db.user(phone_number="+918000000001")
    sign_in(client, asha.id)
    consent = client.get("/api/connectors/google/connect", follow_redirects=False)
    state = parse_qs(urlparse(consent.headers["location"]).query)["state"][0]

    response = client.get("/auth/callback", params={"code": "c", "state": state}, follow_redirects=False)

    assert response.status_code == 303 and response.headers["location"] == "/workspace"
    assert len(_connections(live_db, asha.id)) == 1
    watch.assert_awaited_once_with(str(asha.id))
    notify.assert_awaited_once_with(str(asha.id))


# --- Swiggy -----------------------------------------------------------------------------

@pytest.fixture
def swiggy_on(monkeypatch):
    monkeypatch.setattr(get_data_access_settings().feature_flags, "swiggy_connectors_enabled", True)


def test_swiggy_is_off_unless_enabled():
    with pytest.raises(ValueError, match="not available yet"):
        swiggy_oauth.build_authorization_url("https://app.test/swiggy/cb", "s")


def test_the_swiggy_consent_url_carries_state_and_a_pkce_challenge(swiggy_on):
    url, verifier = swiggy_oauth.build_authorization_url("https://app.test/swiggy/cb", "the-state")
    query = parse_qs(urlparse(url).query)
    assert query["state"] == ["the-state"] and query["code_challenge_method"] == ["S256"]
    assert verifier not in url
    assert swiggy_oauth.generate_state() != swiggy_oauth.generate_state()


@pytest.fixture
def swiggy_says(monkeypatch):
    tokens = SwiggyTokens(access_token="access-1", refresh_token="refresh-1",
                          expires_at=datetime.now(UTC) + timedelta(hours=1), scope="order cart search")
    exchange = AsyncMock(return_value=tokens)
    monkeypatch.setattr(swiggy_oauth.oauth_manager, "exchange_code_for_tokens", exchange)
    return exchange


@requires_db
def test_connecting_swiggy_twice_keeps_one_encrypted_connection(live_db, swiggy_says):  # noqa: F811
    asha = live_db.user(phone_number="+918000000001")
    first = run(swiggy_oauth.complete_connection("c1", "https://app.test/cb", "v", asha.id))
    live_db.sql("UPDATE swiggy_connections SET status = 'REAUTH_REQUIRED'")
    second = run(swiggy_oauth.complete_connection("c2", "https://app.test/cb", "v", asha.id))

    assert second.id == first.id
    (stored,) = live_db.scalars(select(SwiggyConnection))
    assert stored.status == SwiggyConnectionStatus.ACTIVE and stored.granted_scopes == ["cart", "order", "search"]
    assert swiggy_oauth.encryption.decrypt(stored.encrypted_access_token) == {"access_token": "access-1"}
    assert "refresh-1" not in stored.encrypted_refresh_token


@requires_db
def test_a_swiggy_round_trip_from_a_whatsapp_link(client, live_db, swiggy_on, swiggy_says):  # noqa: F811
    asha = live_db.user(phone_number="+918000000001")
    start = client.post("/connect/swiggy", data={"token": mint_token("connect_swiggy", asha.id)}, follow_redirects=False)
    assert start.status_code == 303
    assert start.cookies[main.SWIGGY_USER_ID_COOKIE] == str(asha.id)
    state = start.cookies[main.SWIGGY_STATE_COOKIE]

    done = client.get("/auth/swiggy/callback", params={"code": "c", "state": state}, follow_redirects=False)

    assert done.status_code == 303 and done.headers["location"] == "/workspace"   # the link signed them in
    assert swiggy_says.await_args.args[0] == "c"
    assert [c.user_id for c in live_db.scalars(select(SwiggyConnection))] == [asha.id]


@requires_db
def test_connecting_swiggy_from_the_workspace(client, live_db, swiggy_on):  # noqa: F811
    asha = live_db.user(phone_number="+918000000001")
    response = sign_in(client, asha.id).get("/api/connectors/swiggy/connect", follow_redirects=False)
    assert response.status_code == 307 and response.cookies[main.SWIGGY_USER_ID_COOKIE] == str(asha.id)


@requires_db
def test_swiggy_disabled_is_a_400(client, live_db):  # noqa: F811
    sign_in(client, live_db.user(phone_number="+918000000001").id)
    response = client.get("/api/connectors/swiggy/connect", follow_redirects=False)
    assert response.status_code == 400 and "not available" in response.json()["detail"]


@pytest.mark.parametrize("params", [{"error": "access_denied"}, {"state": "s"}], ids=["swiggy-error", "no-code"])
def test_the_swiggy_callback_refuses_errors_and_missing_codes(client, params):  # noqa: F811
    assert client.get("/auth/swiggy/callback", params=params, follow_redirects=False).status_code == 400


def test_a_swiggy_refusal_during_the_exchange_is_a_400_and_signed_out_lands_on_login(client, monkeypatch):  # noqa: F811
    for name, value in {main.SWIGGY_STATE_COOKIE: "s", main.SWIGGY_PKCE_VERIFIER_COOKIE: "v",
                        main.SWIGGY_USER_ID_COOKIE: str(uuid.uuid4())}.items():
        client.cookies.set(name, value)
    monkeypatch.setattr(main.swiggy_oauth, "complete_connection", AsyncMock(side_effect=ValueError("bad code")))
    response = client.get("/auth/swiggy/callback", params={"code": "c", "state": "s"}, follow_redirects=False)
    assert response.status_code == 400 and "bad code" in response.text

    monkeypatch.setattr(main.swiggy_oauth, "complete_connection", AsyncMock())
    monkeypatch.setattr(main, "get_signed_in_user_or_none", AsyncMock(return_value=None))
    response = client.get("/auth/swiggy/callback", params={"code": "c", "state": "s"}, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/login"


def test_an_expired_swiggy_link_is_refused(client):  # noqa: F811
    assert client.post("/connect/swiggy", data={"token": "not-a-token"}, follow_redirects=False).status_code == 400
