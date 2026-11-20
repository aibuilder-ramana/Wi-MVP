"""wi_web_service sign-in end to end through the real FastAPI app: OTP send and
verify (including rate limits and expired codes), sessions (forged, expired,
deleted user, logout) and the Google / Swiggy OAuth callbacks (state checks).

The database, WhatsApp and Google are faked; the session, OTP and rate-limit
code is the real thing.
"""
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import jwt
import pytest
from fastapi.testclient import TestClient

from wi_common.security.whatsapp_signing import mint_token
from wi_meta import Sent
from wi_web_service import main
from wi_web_service.auth import invites, otp, rate_limit, session
from wi_web_service.config import get_settings

PHONE = "+918000000001"
USER_ID = uuid.uuid4()


# --- fakes ------------------------------------------------------------------------

class _Result:
    def __init__(self, user):
        self._user = user

    def scalar_one_or_none(self):
        return self._user


class _Session:
    def __init__(self, users):
        self._users = users

    async def execute(self, _statement):
        # The session lookups only ever select one User by id.
        return _Result(next(iter(self._users.values()), None))

    async def get(self, _model, user_id):
        return self._users.get(user_id)

    async def flush(self):
        pass


@pytest.fixture
def users(monkeypatch):
    """The 'database': {user_id: user}. Starts with one existing user."""
    table = {USER_ID: SimpleNamespace(id=USER_ID, name="Asha", phone_number=PHONE, sessions_revoked_at=None)}

    @asynccontextmanager
    async def fake_session():
        yield _Session(table)

    monkeypatch.setattr(main.db_manager, "session", fake_session)
    monkeypatch.setattr(session.db_manager, "session", fake_session)
    return table


@pytest.fixture(autouse=True)
def session_key(monkeypatch):
    # A full-length HS256 key (PyJWT warns below 32 bytes; the dev placeholder is shorter).
    monkeypatch.setattr(get_settings().session, "secret_key", "test-session-key-" + "x" * 32)


@pytest.fixture(autouse=True)
def fresh_limits():
    rate_limit._counters.clear()
    yield
    rate_limit._counters.clear()


@pytest.fixture
def client():
    # https so the Secure session cookie is sent back; no lifespan (no DB check).
    return TestClient(main.app, base_url="https://testserver")


def _cookie_for(user_id, *, secret=None, expires_in=timedelta(days=1)):
    now = datetime.now(UTC)
    return jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": now + expires_in},
        secret or get_settings().session.secret_key, algorithm=session.JWT_ALGORITHM,
    )


def _current_code(phone=PHONE, steps_ago=0):
    return otp._compute_code(phone, otp._time_step() - steps_ago)


# --- OTP: request -----------------------------------------------------------------

@pytest.fixture
def whatsapp(monkeypatch):
    sent = []

    def send(to, template, lang, code):
        sent.append((to, code))
        return Sent(wamid="wamid.test")

    monkeypatch.setattr(otp._whatsapp_client, "send_otp_template", send)
    return sent


def test_requesting_a_code_sends_it_over_whatsapp(client, users, monkeypatch, whatsapp):
    monkeypatch.setattr(main, "find_user_by_phone", AsyncMock(return_value=users[USER_ID]))
    response = client.post("/auth/otp/request", json={"phone_number": PHONE})

    assert response.status_code == 200 and response.json() == {"status": "sent"}
    assert whatsapp == [(PHONE.lstrip("+"), _current_code())]
    assert "code" not in response.text  # the code is never handed back


def test_an_invalid_phone_number_is_a_400(client, users, monkeypatch, whatsapp):
    response = client.post("/auth/otp/request", json={"phone_number": "not a phone"})
    assert response.status_code == 400
    assert whatsapp == []


def test_a_new_number_is_refused_when_signups_are_closed(client, users, monkeypatch, whatsapp):
    monkeypatch.setattr(main, "find_user_by_phone", AsyncMock(return_value=None))
    monkeypatch.setattr(invites, "resolve_inviter", AsyncMock(side_effect=invites.SignupNotAllowed("Wi is full")))

    response = client.post("/auth/otp/request", json={"phone_number": PHONE})

    assert response.status_code == 403 and "full" in response.json()["detail"]
    assert whatsapp == []  # refused before spending a real send


def test_the_sixth_code_in_an_hour_is_refused(client, users, monkeypatch, whatsapp):
    monkeypatch.setattr(main, "find_user_by_phone", AsyncMock(return_value=users[USER_ID]))
    statuses = [client.post("/auth/otp/request", json={"phone_number": PHONE}).status_code for _ in range(6)]

    assert statuses == [200] * otp.MAX_SENDS_PER_HOUR + [429]
    assert len(whatsapp) == otp.MAX_SENDS_PER_HOUR


def test_a_failed_whatsapp_send_is_reported_not_hidden(client, users, monkeypatch):
    monkeypatch.setattr(main, "find_user_by_phone", AsyncMock(return_value=users[USER_ID]))
    monkeypatch.setattr(otp._whatsapp_client, "send_otp_template", lambda *a: "failed")

    assert client.post("/auth/otp/request", json={"phone_number": PHONE}).status_code == 502


def test_the_per_ip_limit_covers_every_public_auth_route(client, users, monkeypatch):
    monkeypatch.setattr(main, "PUBLIC_REQUESTS_PER_MINUTE", 3)
    statuses = [client.post("/auth/logout").status_code for _ in range(4)]
    assert statuses == [200, 200, 200, 429]


# --- OTP: verify ------------------------------------------------------------------

@pytest.fixture
def existing_user(monkeypatch, users):
    monkeypatch.setattr(main, "find_user_by_phone", AsyncMock(return_value=users[USER_ID]))
    monkeypatch.setattr(main, "find_or_create_user_by_phone", AsyncMock(return_value=users[USER_ID]))
    return users[USER_ID]


def test_the_right_code_signs_in_with_a_safe_session_cookie(client, existing_user):
    response = client.post("/auth/otp/verify", json={"phone_number": PHONE, "code": _current_code()})

    assert response.status_code == 200 and response.json() == {"status": "signed_in", "name": "Asha"}
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{session.SESSION_COOKIE}=")
    assert "HttpOnly" in cookie and "Secure" in cookie and "SameSite=lax" in cookie
    token = response.cookies[session.SESSION_COOKIE]
    claims = jwt.decode(token, get_settings().session.secret_key, algorithms=[session.JWT_ALGORITHM])
    assert claims["sub"] == str(USER_ID)


def test_the_previous_window_is_still_accepted(client, existing_user):
    response = client.post("/auth/otp/verify", json={"phone_number": PHONE, "code": _current_code(steps_ago=1)})
    assert response.status_code == 200


@pytest.mark.parametrize("code", ["000000", "", "12345", "1234567"])
def test_a_wrong_code_is_refused_without_a_cookie(client, existing_user, code):
    if code == _current_code():
        pytest.skip("collided with the real code")
    response = client.post("/auth/otp/verify", json={"phone_number": PHONE, "code": code})
    assert response.status_code == 401
    assert session.SESSION_COOKIE not in response.cookies


def test_an_expired_code_is_refused(client, existing_user):
    old = _current_code(steps_ago=otp.WINDOW_LEEWAY + 1)
    if old == _current_code() or old == _current_code(steps_ago=1):
        pytest.skip("collided with a live code")
    assert client.post("/auth/otp/verify", json={"phone_number": PHONE, "code": old}).status_code == 401


def test_a_code_for_another_number_is_refused(client, existing_user):
    other = _current_code(phone="+918000000002")
    if other == _current_code():
        pytest.skip("collided")
    assert client.post("/auth/otp/verify", json={"phone_number": PHONE, "code": other}).status_code == 401


def test_too_many_attempts_is_a_429_not_a_crash(client, existing_user):
    statuses = [
        client.post("/auth/otp/verify", json={"phone_number": PHONE, "code": "000000"}).status_code
        for _ in range(otp.MAX_VERIFY_ATTEMPTS_PER_HOUR + 1)
    ]
    assert statuses[-1] == 429
    # ...and even the right code is refused until the window passes.
    assert client.post("/auth/otp/verify", json={"phone_number": PHONE, "code": _current_code()}).status_code == 429


def test_a_new_number_cannot_sign_up_when_signups_are_closed(client, users, monkeypatch):
    monkeypatch.setattr(main, "find_user_by_phone", AsyncMock(return_value=None))
    monkeypatch.setattr(invites, "resolve_inviter", AsyncMock(side_effect=invites.SignupNotAllowed("invite needed")))
    create = AsyncMock()
    monkeypatch.setattr(main, "find_or_create_user_by_phone", create)

    response = client.post("/auth/otp/verify", json={"phone_number": PHONE, "code": _current_code()})

    assert response.status_code == 403
    create.assert_not_awaited()


# --- sessions -----------------------------------------------------------------------

def test_a_valid_session_reaches_signed_in_pages(client, users):
    client.cookies.set(session.SESSION_COOKIE, _cookie_for(USER_ID))
    response = client.get("/login", follow_redirects=False)
    assert response.status_code == 307 and response.headers["location"] == "/workspace"


@pytest.mark.parametrize("token", [
    "not-a-jwt",
    pytest.param("forged", id="signed-with-another-secret"),
    pytest.param("expired", id="expired"),
])
def test_a_bad_session_is_treated_as_signed_out(client, users, token):
    if token == "forged":
        token = _cookie_for(USER_ID, secret="someone-elses-secret-" + "y" * 32)
    elif token == "expired":
        token = _cookie_for(USER_ID, expires_in=timedelta(seconds=-1))
    client.cookies.set(session.SESSION_COOKIE, token)

    assert client.get("/settings", follow_redirects=False).headers["location"] == "/login"
    assert client.get("/api/me").status_code == 401


def test_a_session_for_a_deleted_user_is_signed_out(client, users):
    users.clear()
    client.cookies.set(session.SESSION_COOKIE, _cookie_for(USER_ID))
    assert client.get("/settings", follow_redirects=False).headers["location"] == "/login"
    assert client.get("/api/me").status_code == 401


def test_logout_clears_the_session_cookie(client):
    response = client.post("/auth/logout")
    assert response.status_code == 200
    assert f'{session.SESSION_COOKIE}=""' in response.headers["set-cookie"] and "Max-Age=0" in response.headers["set-cookie"]


# --- Google OAuth -------------------------------------------------------------------

@pytest.fixture
def google(monkeypatch):
    fake = SimpleNamespace(
        complete=AsyncMock(return_value=(SimpleNamespace(user_id=USER_ID), True)),
        watch=AsyncMock(), notify=AsyncMock(),
    )
    monkeypatch.setattr(main.oauth, "complete_connection", fake.complete)
    monkeypatch.setattr(main, "register_gmail_watch", fake.watch)
    monkeypatch.setattr(main, "notify_google_connected", fake.notify)
    monkeypatch.setattr(main, "get_signed_in_user_or_none", AsyncMock(return_value=None))
    return fake


@pytest.mark.parametrize(("params", "cookies"), [
    ({"error": "access_denied"}, {}),
    ({"state": "s"}, {main.STATE_COOKIE: "s"}),                       # no code
    ({"code": "c"}, {main.STATE_COOKIE: "s"}),                        # no state
    ({"code": "c", "state": "s"}, {}),                                # no state cookie
    ({"code": "c", "state": "attacker"}, {main.STATE_COOKIE: "s"}),   # state mismatch (CSRF)
], ids=["google-error", "no-code", "no-state", "no-state-cookie", "state-mismatch"])
def test_the_google_callback_refuses_anything_but_our_own_round_trip(client, google, params, cookies):
    for name, value in cookies.items():
        client.cookies.set(name, value)
    response = client.get("/auth/callback", params=params, follow_redirects=False)

    assert response.status_code == 400
    google.complete.assert_not_awaited()


def test_a_good_google_callback_connects_and_starts_gmail(client, google):
    onboarding = uuid.uuid4()
    for name, value in {main.STATE_COOKIE: "s", main.SOURCES_COOKIE: "gmail,calendar",
                        main.PKCE_VERIFIER_COOKIE: "v", main.ONBOARDING_USER_ID_COOKIE: str(onboarding)}.items():
        client.cookies.set(name, value)

    response = client.get("/auth/callback", params={"code": "c", "state": "s"}, follow_redirects=False)

    assert response.status_code == 303 and response.headers["location"] == "/login"
    code, _redirect, sources, verifier, user = google.complete.await_args.args
    assert (code, sources, verifier, user) == ("c", ["gmail", "calendar"], "v", onboarding)
    google.notify.assert_awaited_once_with(str(USER_ID))
    google.watch.assert_awaited_once_with(str(USER_ID))


def test_a_calendar_only_connect_does_not_start_gmail(client, google):
    client.cookies.set(main.STATE_COOKIE, "s")
    client.cookies.set(main.SOURCES_COOKIE, "calendar")
    client.get("/auth/callback", params={"code": "c", "state": "s"}, follow_redirects=False)

    google.notify.assert_awaited_once()
    google.watch.assert_not_awaited()


def test_a_google_refusal_during_the_exchange_is_a_400(client, google):
    google.complete.side_effect = ValueError("Missing required scopes")
    client.cookies.set(main.STATE_COOKIE, "s")
    response = client.get("/auth/callback", params={"code": "c", "state": "s"}, follow_redirects=False)

    assert response.status_code == 400 and "Missing required scopes" in response.text
    google.watch.assert_not_awaited()


# --- WhatsApp connect links ----------------------------------------------------------

def test_an_expired_or_forged_connect_link_is_refused(client):
    response = client.get(f"/connect/whatsapp/{USER_ID}.1.forged", follow_redirects=False)
    assert response.status_code == 400
    assert session.SESSION_COOKIE not in response.cookies


def test_a_valid_connect_link_signs_in_and_goes_to_google(client, monkeypatch):
    monkeypatch.setattr(main.oauth, "build_authorization_url", lambda sources, redirect, state: (f"https://accounts.google.test/?state={state}", "verifier"))
    response = client.get(f"/connect/whatsapp/{mint_token('connect', USER_ID)}", follow_redirects=False)

    assert response.status_code == 307 and response.headers["location"].startswith("https://accounts.google.test/")
    state = response.headers["location"].split("state=")[1]
    assert response.cookies[main.STATE_COOKIE] == state
    assert response.cookies[main.ONBOARDING_USER_ID_COOKIE] == str(USER_ID)
    claims = jwt.decode(response.cookies[session.SESSION_COOKIE], get_settings().session.secret_key, algorithms=[session.JWT_ALGORITHM])
    assert claims["sub"] == str(USER_ID)


def test_a_google_link_token_cannot_be_used_for_swiggy(client):
    response = client.get(f"/connect/swiggy/{mint_token('connect', USER_ID)}", follow_redirects=False)
    assert response.status_code == 400


# --- Swiggy OAuth -------------------------------------------------------------------

@pytest.mark.parametrize("cookies", [
    {},
    {main.SWIGGY_STATE_COOKIE: "other"},
    {main.SWIGGY_STATE_COOKIE: "s"},                                    # no verifier / user
], ids=["no-state-cookie", "state-mismatch", "no-verifier"])
def test_the_swiggy_callback_refuses_anything_but_our_own_round_trip(client, monkeypatch, cookies):
    complete = AsyncMock()
    monkeypatch.setattr(main.swiggy_oauth, "complete_connection", complete)
    for name, value in cookies.items():
        client.cookies.set(name, value)

    response = client.get("/auth/swiggy/callback", params={"code": "c", "state": "s"}, follow_redirects=False)

    assert response.status_code == 400
    complete.assert_not_awaited()
