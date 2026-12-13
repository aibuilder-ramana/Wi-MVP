"""The primary Google account (wi_common/google/accounts.py, users.google_sub)
and the Google accounts list on Connectors (wi_web_service/api/google_accounts.py),
against a disposable Postgres. Google is faked.

- The first Google account a WhatsApp user connects becomes primary; a second
  one is only connected (Gmail/Calendar), the email stays the primary's.
- A Google account that is another Wi account's primary is never claimed, and
  an email another account has is never taken.
- Sign-in finds the account by its primary Google account first.
- Connectors lists every Google account, primary first; one can be made
  primary (not another account's); disconnecting one keeps the rest and the sign-in.
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from wi_common.db.models import GoogleConnection, GoogleConnectionStatus, User
from wi_common.tests.test_web_live_db import client, live_db, requires_db, run, sign_in  # noqa: F401 - fixtures
from wi_web_service.api import google_accounts
from wi_web_service.auth import oauth
from wi_web_service.config import get_settings

GMAIL = "https://www.googleapis.com/auth/gmail.readonly"
CALENDAR = "https://www.googleapis.com/auth/calendar.events"


@pytest.fixture
def google(monkeypatch):
    """complete_connection with a faked Google: set .profile before each connect."""
    state = SimpleNamespace(profile=None)

    def exchange(*args):
        return {"profile": state.profile, "refresh_token": "refresh", "scopes": [GMAIL, CALENDAR]}

    monkeypatch.setattr(oauth.oauth_manager, "exchange_code_for_tokens", AsyncMock(side_effect=exchange))

    def connect(user_id, sub, email):
        state.profile = SimpleNamespace(email=email, email_verified=True, name=None, picture=None, subject_id=sub)
        return run(oauth.complete_connection("code", "https://app.test/cb", ["gmail", "calendar"], None, user_id))
    return connect


@pytest.fixture
def no_revoke(monkeypatch):
    async def ended(connection_id, user_id):
        return None
    monkeypatch.setattr(google_accounts, "end_google_connection", ended)


@requires_db
def test_the_first_google_account_connected_is_primary_and_a_second_is_not(live_db, google):  # noqa: F811
    asha = live_db.user(phone_number="+918000000021", name="Asha")
    google(asha.id, "sub-personal", "asha@gmail.com")
    google(asha.id, "sub-work", "asha@work.com")
    user = live_db.get(User, asha.id)
    assert (user.google_sub, user.email) == ("sub-personal", "asha@gmail.com")
    assert len(live_db.scalars(select(GoogleConnection).where(GoogleConnection.user_id == asha.id))) == 2


@requires_db
def test_another_accounts_primary_google_or_email_is_never_taken(live_db, google):  # noqa: F811
    live_db.user(email="asha@gmail.com", google_sub="sub-personal")           # signed up on the website
    whatsapp = live_db.user(phone_number="+918000000022")
    google(whatsapp.id, "sub-personal", "asha@gmail.com")                     # same Google, connected on WhatsApp
    user = live_db.get(User, whatsapp.id)
    assert user.google_sub is None and user.email is None                     # only connected for Gmail/Calendar


@requires_db
def test_sign_in_finds_the_account_by_its_primary_google_account(live_db, client, monkeypatch):  # noqa: F811
    app = get_settings().app
    monkeypatch.setattr(app, "google_signin_mode", "mock")
    monkeypatch.setattr(app, "env", "development")
    asha = live_db.user(email="old@example.com", google_sub=None, phone_number="+918000000023")
    other = live_db.user(email="new@example.com")
    live_db.sql("UPDATE users SET google_sub = 'mock-sub' WHERE id = :id", id=asha.id)
    from wi_web_service.auth import google_signin

    monkeypatch.setattr(google_signin, "_profile", AsyncMock(return_value=SimpleNamespace(
        subject_id="mock-sub", email="new@example.com", email_verified=True, name="Asha", picture=None)))
    start = client.get("/auth/google", params={"mock_email": "new@example.com"}, follow_redirects=False)
    response = client.get(start.headers["location"], follow_redirects=False)
    assert response.headers["location"] == "/"
    assert client.get("/api/chat/me").json()["has_whatsapp"] is True            # Asha's account, not `other`'s
    assert live_db.get(User, other.id).google_sub is None


@requires_db
def test_connectors_lists_the_accounts_and_switches_the_primary(live_db, client, google, no_revoke):  # noqa: F811
    asha = live_db.user(phone_number="+918000000024", name="Asha")
    google(asha.id, "sub-personal", "asha@gmail.com")
    google(asha.id, "sub-work", "asha@work.com")
    member = sign_in(client, asha.id)

    accounts = member.get("/api/google-accounts").json()["accounts"]
    assert [(a["email"], a["primary"], a["status"], a["access"]) for a in accounts] == [
        ("asha@gmail.com", True, "connected", ["Gmail", "Calendar"]),
        ("asha@work.com", False, "connected", ["Gmail", "Calendar"]),
    ]
    work = accounts[1]["id"]
    switched = member.post(f"/api/google-accounts/{work}/primary").json()["accounts"]
    assert switched[0]["email"] == "asha@work.com" and switched[0]["primary"]
    assert live_db.get(User, asha.id).google_sub == "sub-work"

    left = member.post(f"/api/google-accounts/{switched[1]['id']}/disconnect").json()["accounts"]
    assert [a["email"] for a in left] == ["asha@work.com"]
    assert live_db.get(User, asha.id).google_sub == "sub-work"


@requires_db
def test_a_google_account_that_is_someone_elses_primary_cant_be_made_primary(live_db, client, google):  # noqa: F811
    live_db.user(email="shared@gmail.com", google_sub="sub-shared")
    asha = live_db.user(phone_number="+918000000025")
    connection, _ = google(asha.id, "sub-shared", "shared@gmail.com")
    member = sign_in(client, asha.id)
    assert member.post(f"/api/google-accounts/{connection.id}/primary").status_code == 409


@requires_db
def test_a_sign_in_only_primary_is_listed_with_a_connect_button(live_db, client):  # noqa: F811
    asha = live_db.user(email="asha@gmail.com", google_sub="sub-1")
    accounts = sign_in(client, asha.id).get("/api/google-accounts").json()["accounts"]
    assert accounts == [{"id": None, "email": "asha@gmail.com", "primary": True, "status": "sign_in_only", "access": []}]


@requires_db
def test_someone_elses_google_account_is_not_found(live_db, client, google):  # noqa: F811
    asha = live_db.user(phone_number="+918000000026")
    bob = live_db.user(phone_number="+918000000027")
    connection, _ = google(bob.id, "sub-bob", "bob@gmail.com")
    member = sign_in(client, asha.id)
    assert member.post(f"/api/google-accounts/{connection.id}/primary").status_code == 404
    assert member.post(f"/api/google-accounts/{connection.id}/disconnect").status_code == 404
    assert live_db.get(GoogleConnection, connection.id).status == GoogleConnectionStatus.ACTIVE
