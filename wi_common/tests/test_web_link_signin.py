"""Sign-in by a WhatsApp link (wi_web_service/auth/link_signin.py; owner,
2026-12-31): the number, a link on WhatsApp, tap it, signed in - on the
device that opened it and on the one still waiting. Off (404) until
SIGNIN_LINK_ENABLED. Same fakes as test_web_auth.py; the store, tokens and
session code are the real thing."""
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import jwt
import pytest
from fastapi.testclient import TestClient

from llm_gateway.pii import mask_text
from wi_common.tests.test_web_auth import (  # noqa: F401 - fixtures
    PHONE,
    USER_ID,
    existing_user,
    session_key,
    users,
)
from wi_common.tests.web_routes import patch_routes
from wi_meta import Sent
from wi_web_service import main
from wi_web_service.auth import invites, link_signin, session
from wi_web_service.config import get_settings


def _client():
    return TestClient(main.app, base_url="https://testserver")


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(get_settings().app, "signin_link_enabled", True)


@pytest.fixture
def whatsapp(monkeypatch):
    sent = []

    def send(to, template, language, suffix):
        sent.append((to, template, suffix))
        return Sent(wamid="wamid.test")

    monkeypatch.setattr(link_signin._whatsapp_client, "send_url_button_template", send)
    return sent


def _signed_in_as(response):
    token = response.cookies[session.SESSION_COOKIE]
    return jwt.decode(token, get_settings().session.secret_key, algorithms=[session.JWT_ALGORITHM])["sub"]


def test_off_until_the_template_is_approved(users, whatsapp):
    client = _client()
    assert client.get("/auth/methods").json() == {"link": False}
    assert client.post("/auth/link/request", json={"phone_number": PHONE}).status_code == 404
    assert client.get("/l/anything", follow_redirects=False).status_code == 404
    assert whatsapp == []


def test_the_link_signs_in_the_phone_that_opens_it_and_the_laptop_that_waits(on, existing_user, whatsapp):
    laptop, phone = _client(), _client()
    assert laptop.get("/auth/methods").json() == {"link": True}
    asked = laptop.post("/auth/link/request", json={"phone_number": PHONE})
    assert asked.status_code == 200 and asked.json() == {"status": "sent"}
    [(to, template, token)] = whatsapp
    assert to == PHONE.lstrip("+") and template == "wi_signin_link_v1"
    assert PHONE.lstrip("+") not in token and "=" not in token        # the number is not readable from the link
    assert "HttpOnly" in asked.headers["set-cookie"] and link_signin.WAIT_COOKIE in asked.headers["set-cookie"]
    assert laptop.post("/auth/link/status").json() == {"status": "waiting"}

    # The GET never signs in (scanners fetch links): it hands the token to the page in the #fragment.
    followed = phone.get(f"/l/{token}", follow_redirects=False)
    assert followed.status_code == 303 and followed.headers["location"] == f"/signin/link#{token}"
    assert session.SESSION_COOKIE not in followed.cookies and followed.headers["cache-control"] == "no-store"

    opened = phone.post("/auth/link/open", json={"token": token})
    assert opened.status_code == 200 and opened.json() == {"status": "signed_in", "name": "Asha"}
    assert _signed_in_as(opened) == str(USER_ID)
    assert phone.post("/auth/link/open", json={"token": token}).status_code == 410          # once only

    came_in = laptop.post("/auth/link/status")
    assert came_in.json() == {"status": "signed_in", "name": "Asha"} and _signed_in_as(came_in) == str(USER_ID)
    assert laptop.post("/auth/link/status").json() == {"status": "expired"}                 # the wait is over


@pytest.mark.parametrize("token", ["", "not-a-token", "gAAAAABlinkthatwasnevermadebyusxxxxxxxxxx"])
def test_a_made_up_token_is_refused_without_a_cookie(on, existing_user, token):
    response = _client().post("/auth/link/open", json={"token": token})
    assert response.status_code == 410 and session.SESSION_COOKIE not in response.cookies


def test_an_expired_link_is_refused(on, existing_user, whatsapp, monkeypatch):
    client = _client()
    client.post("/auth/link/request", json={"phone_number": PHONE})
    [(_, _, token)] = whatsapp
    later = datetime.now(UTC) + link_signin.LINK_TTL + timedelta(seconds=1)
    monkeypatch.setattr(link_signin, "_now", lambda: later)
    assert client.post("/auth/link/open", json={"token": token}).status_code == 410
    assert client.post("/auth/link/status").json() == {"status": "expired"}


def test_the_waiting_cookie_is_not_a_link(on, existing_user, whatsapp):
    client = _client()
    asked = client.post("/auth/link/request", json={"phone_number": PHONE})
    wait = asked.cookies[link_signin.WAIT_COOKIE]
    assert client.post("/auth/link/open", json={"token": wait}).status_code == 410


def test_the_same_signup_rules_and_send_limits_as_the_code(on, users, monkeypatch, whatsapp):
    patch_routes(monkeypatch, "find_user_by_phone", AsyncMock(return_value=None))
    monkeypatch.setattr(invites, "resolve_inviter", AsyncMock(side_effect=invites.SignupNotAllowed("Wi is full")))
    refused = _client().post("/auth/link/request", json={"phone_number": PHONE})
    assert refused.status_code == 403 and whatsapp == []
    assert _client().post("/auth/link/request", json={"phone_number": "not a phone"}).status_code == 400

    patch_routes(monkeypatch, "find_user_by_phone", AsyncMock(return_value=users[USER_ID]))
    statuses = [_client().post("/auth/link/request", json={"phone_number": PHONE}).status_code for _ in range(6)]
    assert statuses == [200] * link_signin.MAX_SENDS_PER_HOUR + [429]


def test_a_failed_whatsapp_send_is_reported(on, existing_user, monkeypatch):
    monkeypatch.setattr(link_signin._whatsapp_client, "send_url_button_template", lambda *a: "failed")
    response = _client().post("/auth/link/request", json={"phone_number": PHONE})
    assert response.status_code == 502 and link_signin.WAIT_COOKIE not in response.cookies


def test_the_link_never_shows_in_logs():
    assert mask_text("GET /l/gAAAAABnBXqZ3k-_abcdefghijklmnop HTTP/1.1") == "GET /l/<redacted> HTTP/1.1"
    assert "/l/" in main._PUBLIC_PREFIXES        # the per-IP limit on public sign-in routes
