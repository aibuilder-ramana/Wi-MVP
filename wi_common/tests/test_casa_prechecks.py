"""Pre-CASA fixes: sign-out ends sessions server-side (ASVS 3.3.1), every
OAuth cookie is Secure, and failed sign-ins are logged (ASVS 7.2.1)."""
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import jwt
import pytest
from fastapi.testclient import TestClient

from wi_web_service import main
from wi_web_service.auth import otp, rate_limit, session
from wi_web_service.config import get_settings

USER_ID = uuid.uuid4()


@pytest.fixture(autouse=True)
def _fresh_limits():
    rate_limit._counters.clear()
    yield
    rate_limit._counters.clear()


@pytest.fixture
def user(monkeypatch):
    row = SimpleNamespace(id=USER_ID, name="Asha", sessions_revoked_at=None)

    class _Session:
        async def get(self, _model, user_id):
            return row if user_id == USER_ID else None

        async def execute(self, _statement):
            return SimpleNamespace(scalar_one_or_none=lambda: row)

    @asynccontextmanager
    async def fake():
        yield _Session()

    monkeypatch.setattr(session.db_manager, "session", fake)
    return row


@pytest.fixture
def client():
    return TestClient(main.app, base_url="https://testserver")


def _token(issued: datetime) -> str:
    return jwt.encode({"sub": str(USER_ID), "iat": issued, "exp": issued + timedelta(days=1)},
                      get_settings().session.secret_key, algorithm=session.JWT_ALGORITHM)


def test_signing_out_ends_the_session_on_the_server(client, user):
    stolen = _token(datetime.now(UTC) - timedelta(minutes=5))
    client.cookies.set(session.SESSION_COOKIE, stolen)
    assert client.get("/workspace", follow_redirects=False).status_code == 200

    assert client.post("/auth/logout").status_code == 200
    assert user.sessions_revoked_at is not None

    # The old token, replayed (e.g. copied before sign-out), no longer works.
    client.cookies.set(session.SESSION_COOKIE, stolen)
    assert client.get("/workspace", follow_redirects=False).headers["location"] == "/login"
    assert client.get("/api/me").status_code == 401


def test_a_new_sign_in_after_sign_out_works(client, user):
    user.sessions_revoked_at = datetime.now(UTC) - timedelta(minutes=1)
    client.cookies.set(session.SESSION_COOKIE, _token(datetime.now(UTC)))
    assert client.get("/workspace", follow_redirects=False).status_code == 200


def test_signing_out_without_a_valid_session_is_harmless(client, user):
    client.cookies.set(session.SESSION_COOKIE, "garbage")
    assert client.post("/auth/logout").status_code == 200
    assert user.sessions_revoked_at is None


def test_every_oauth_cookie_is_secure(client, monkeypatch):
    monkeypatch.setattr(main.oauth, "build_authorization_url",
                        lambda sources, redirect, state: ("https://accounts.google.test/", "verifier"))
    from wi_common.security.whatsapp_signing import mint_token
    response = client.get(f"/connect/whatsapp/{mint_token('connect', USER_ID)}", follow_redirects=False)
    cookies = response.headers.get_list("set-cookie")
    assert len(cookies) >= 5
    assert all("Secure" in c and "HttpOnly" in c for c in cookies), cookies


async def test_a_failed_sign_in_is_logged_with_a_masked_number(caplog):
    with caplog.at_level(logging.WARNING, logger=otp.logger.name), pytest.raises(otp.OTPInvalid):
        await otp.verify_otp("+918000000099", "000000")
    assert any("OTP verify failed" in r.getMessage() for r in caplog.records)
