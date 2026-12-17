"""GET /c/{token} end to end: the web's gate (wi_web_service/experts/gate/links.py,
which issues the session) in front of the real wi-expert app (which owns the
link and answers the lookup), against a disposable Postgres. Before S04 these
ran against the web's own copy of the chat code; now the only way a link
resolves is through wi-expert. The gate's half alone, against a fake
wi-expert: test_expert_gate.py. The lookup alone: wi_expert/tests/test_expert_chats_links.py.
"""
import hashlib
import logging
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from sqlalchemy import select

from wi_common.config import get_settings as common_settings
from wi_common.db.models import ChatLink
from wi_common.tests.test_web_live_db import client, live_db, requires_db, run, session_cookie  # noqa: F401 - fixtures
from wi_common.utils.logging import JsonFormatter
from wi_expert import main as expert_main
from wi_expert.config import get_settings as expert_settings
from wi_expert.tests.test_expert_chats_open import QUESTION, _consumer, _seed, seed_script
from wi_web_service import main
from wi_web_service.auth import session as web_session
from wi_web_service.config import get_settings
from wi_web_service.experts.gate import links, use_client

TOKEN = "gate-links-test-service-token"  # noqa: S105 - a test value
SERVICE = {"X-Service-Token": TOKEN}
BASE = "https://links.example.test"
UNKNOWN = "AbCdEfGhIjKlMnOpQrStUv"


@pytest.fixture
def wi_expert(monkeypatch):
    """The real wi-expert behind the gate, chats on."""
    monkeypatch.setattr(common_settings().security, "internal_service_token", TOKEN)
    monkeypatch.setattr(expert_settings().app, "expert_chats_enabled", True)
    monkeypatch.setattr(expert_settings().app, "public_base_url", BASE + "/")
    connection = httpx.AsyncClient(transport=httpx.ASGITransport(app=expert_main.app), base_url="http://wi-expert")
    previous = use_client(connection)
    yield
    use_client(previous)
    run(connection.aclose())


def _opened(live_db, client):  # noqa: F811
    """Seeds an expert and opens a chat for the test user the way super-root
    does, through the gate: (chat_id, url, consumer)."""
    expert_id = _seed(live_db)
    body = {"user_phone": seed_script.TEST_USER_PHONE, "expert_id": str(expert_id), "question": QUESTION,
            "expertise_id": "dog_walker"}
    response = client.post("/internal/expert-chats/open", json=body, headers=SERVICE)
    assert response.status_code == 200, response.text
    opened = response.json()
    return uuid.UUID(opened["chat_id"]), opened["url"], _consumer(live_db)


def _path(url: str) -> str:
    return urlsplit(url).path


def _go(client, url_or_path, **kwargs):  # noqa: F811
    path = _path(url_or_path) if "://" in url_or_path else url_or_path
    return client.get(path, follow_redirects=False, **kwargs)


def _session_user(response) -> uuid.UUID | None:
    cookie = response.cookies.get(web_session.SESSION_COOKIE)
    if cookie is None:
        return None
    payload = jwt.decode(cookie, get_settings().session.secret_key, algorithms=[web_session.JWT_ALGORITHM])
    return uuid.UUID(payload["sub"])


def _login_next(response) -> str | None:
    parts = urlsplit(response.headers["location"])
    # The user app's WhatsApp sign-in (owner, 2026-12-17: sign-in lives there).
    assert parts.path == "/" and not parts.netloc and "signup" in parse_qs(parts.query, keep_blank_values=True)
    return (parse_qs(parts.query).get("next") or [None])[0]


# ---------------------------------------------------------------- a valid link

@requires_db
def test_a_valid_link_signs_the_user_in_and_opens_the_chat(live_db, client, wi_expert):  # noqa: F811
    chat_id, url, consumer = _opened(live_db, client)
    assert url.startswith(BASE + "/c/")
    response = _go(client, url)
    assert response.status_code == 303
    # The link's user is the chat's user: the user app's chat, in one redirect.
    assert response.headers["location"] == f"/expert-chat?chat={chat_id}"
    assert _session_user(response) == consumer.id
    set_cookie = response.headers["set-cookie"].lower()
    assert "httponly" in set_cookie and "secure" in set_cookie and "samesite=lax" in set_cookie
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert live_db.scalars(select(ChatLink))[0].last_used_at is not None
    # The cookie it set is a real session of this service.
    assert client.get("/api/me/invite").status_code == 200


@requires_db
def test_a_link_replaces_another_users_session(live_db, client, wi_expert):  # noqa: F811
    _, url, consumer = _opened(live_db, client)
    someone = live_db.user(name="Someone", phone_number="+15550100999")
    client.cookies.set(web_session.SESSION_COOKIE, session_cookie(someone.id), domain="testserver.local", path="/")
    assert client.get("/api/me/invite").json()["invite_code"] == someone.invite_code
    response = _go(client, url)
    assert response.status_code == 303 and _session_user(response) == consumer.id
    assert client.get("/api/me/invite").json()["invite_code"] == consumer.invite_code


# ---------------------------------------------------------------- links that do not work

@requires_db
def test_an_expired_link_goes_to_the_login_and_back_to_the_chat(live_db, client, wi_expert):  # noqa: F811
    chat_id, url, _ = _opened(live_db, client)
    live_db.sql("UPDATE chat_links SET expires_at = now() - interval '1 second'")
    response = _go(client, url)
    assert response.status_code == 303 and _session_user(response) is None
    assert _login_next(response) == f"/experts/chats/{chat_id}"
    assert response.headers["cache-control"] == "no-store" and response.headers["referrer-policy"] == "no-referrer"


@requires_db
@pytest.mark.parametrize("token", [UNKNOWN, "short", "x" * 65, "has.dots.in.it.and.more"])
def test_an_unknown_token_goes_to_the_plain_login(live_db, client, wi_expert, token):  # noqa: F811
    _opened(live_db, client)
    response = _go(client, f"/c/{token}")
    assert response.status_code == 303 and _session_user(response) is None
    assert response.headers["location"] == "/?signup=&next=%2Fexperts%2Fchats"


@requires_db
def test_with_the_chats_off_in_wi_expert_a_link_signs_no_one_in(live_db, client, wi_expert, monkeypatch):  # noqa: F811
    _, url, _ = _opened(live_db, client)
    monkeypatch.setattr(expert_settings().app, "expert_chats_enabled", False)
    response = _go(client, url)
    assert response.status_code == 303 and _session_user(response) is None
    assert response.headers["location"] == "/?signup=&next=%2Fexperts%2Fchats"


@requires_db
@pytest.mark.parametrize("query", ["?next=https://evil.example/x", "?next=//evil.example", "?c=https://evil.example"])
def test_nothing_in_the_request_can_send_the_browser_off_site(live_db, client, wi_expert, query):  # noqa: F811
    chat_id, url, _ = _opened(live_db, client)
    valid = _go(client, _path(url) + query, headers={"Host": "evil.example", "X-Forwarded-Host": "evil.example"})
    assert valid.headers["location"] == f"/expert-chat?chat={chat_id}"
    assert _go(client, f"/c/{UNKNOWN}{query}").headers["location"] == "/?signup=&next=%2Fexperts%2Fchats"
    live_db.sql("UPDATE chat_links SET expires_at = now() - interval '1 second'")
    assert _login_next(_go(client, _path(url) + query)) == f"/experts/chats/{chat_id}"


def test_the_login_next_is_always_one_of_our_paths():
    chat_id = uuid.uuid4()
    assert links.login_path(None) == "/?signup=&next=%2Fexperts%2Fchats"
    assert links.login_path(chat_id) == f"/?signup=&next=%2Fexperts%2Fchats%2F{chat_id}"


# ---------------------------------------------------------------- the rate limit and the logs

@requires_db
def test_links_are_rate_limited_per_ip(live_db, client, wi_expert, monkeypatch):  # noqa: F811
    _, url, _ = _opened(live_db, client)
    monkeypatch.setattr(main, "PUBLIC_REQUESTS_PER_MINUTE", 2)
    ip = {"x-forwarded-for": "203.0.113.7"}
    assert [_go(client, url, headers=ip).status_code for _ in range(3)] == [303, 303, 429]
    assert _go(client, url, headers={"x-forwarded-for": "203.0.113.8"}).status_code == 303


@requires_db
def test_the_token_never_reaches_the_logs_of_either_service(live_db, client, wi_expert, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    _, url, _ = _opened(live_db, client)
    token = _path(url).removeprefix("/c/")
    _go(client, url)
    live_db.sql("UPDATE chat_links SET expires_at = now() - interval '1 second'")
    _go(client, url)
    _go(client, f"/c/{UNKNOWN}")
    assert "expert chat link used" in caplog.text and "expert chat link refused" in caplog.text
    written = "\n".join(JsonFormatter("wi-web-service").format(record) for record in caplog.records)
    for secret in (token, hashlib.sha256(token.encode()).hexdigest()):
        assert secret not in written
        for record in caplog.records:
            if record.name.startswith("wi_"):
                assert secret not in repr(record.__dict__)
