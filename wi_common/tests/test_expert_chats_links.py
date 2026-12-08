"""Short chat links (wi_web_service/expert_chats/: service.create_chat_link,
resolve_chat_link, links.py GET /c/{token}, internal.py /link) against a
disposable Postgres (fixtures in test_web_live_db). A link is a bearer
credential: these tests pin down when it signs someone in, as whom, where it
sends them, and that the token never lands in the database or the logs.
"""
import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from sqlalchemy import select

from wi_common.db.models import ChatLink, Expert, ExpertChat, User, UserStatus
from wi_common.tests.test_expert_chats_open import _consumer, _open, _seed, chats_on  # noqa: F401 - fixture
from wi_common.tests.test_web_live_db import client, live_db, requires_db, run, session_cookie  # noqa: F401 - fixtures
from wi_common.utils.logging import JsonFormatter
from wi_web_service import main
from wi_web_service.auth import session as web_session
from wi_web_service.config import AppConfig, get_settings
from wi_web_service.expert_chats import links, service

BASE = "https://links.example.test"


@pytest.fixture
def chats(chats_on, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings().app, "public_base_url", BASE + "/")
    return chats_on


def _opened(live_db, client, headers):  # noqa: F811
    """Seed, open a chat for the test user; (chat_id, url, consumer, expert)."""
    expert_id = _seed(live_db)
    body = _open(client, headers, expert_id, expertise_id="dog_walker").json()
    expert = live_db.get(Expert, expert_id)
    return uuid.UUID(body["chat_id"]), body["url"], _consumer(live_db), expert


def _path(url: str) -> str:
    return urlsplit(url).path


def _token(url: str) -> str:
    return _path(url).removeprefix("/c/")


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
    assert parts.path == "/experts/login" and not parts.netloc
    return (parse_qs(parts.query).get("next") or [None])[0]


def _make_link(live_db, user_id, chat_id) -> str:  # noqa: F811
    async def go() -> str:
        async with live_db.factory() as session:
            url = await service.create_chat_link(session, user_id, chat_id)
            await session.commit()
            return url
    return run(go())


# ---------------------------------------------------------------- a valid link

@requires_db
def test_a_valid_link_signs_the_user_in_and_opens_the_chat(live_db, client, chats):  # noqa: F811
    chat_id, url, consumer, _ = _opened(live_db, client, chats)
    assert url.startswith(BASE + "/c/")                      # PUBLIC_BASE_URL, trailing slash dropped
    response = _go(client, url)
    assert response.status_code == 303
    assert response.headers["location"] == f"/experts/chat?c={chat_id}"
    assert _session_user(response) == consumer.id
    set_cookie = response.headers["set-cookie"].lower()
    assert "httponly" in set_cookie and "secure" in set_cookie and "samesite=lax" in set_cookie
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    link = live_db.scalars(select(ChatLink))[0]
    assert link.last_used_at is not None
    # The cookie it set is a real session.
    assert client.get("/api/me/invite").status_code == 200


@requires_db
def test_a_link_is_reusable_until_it_expires(live_db, client, chats):  # noqa: F811
    chat_id, url, consumer, _ = _opened(live_db, client, chats)
    for _ in range(3):
        client.cookies.clear()
        response = _go(client, url)
        assert response.status_code == 303 and _session_user(response) == consumer.id


@requires_db
def test_a_link_without_a_chat_opens_the_list(live_db, client, chats):  # noqa: F811
    _, _, consumer, _ = _opened(live_db, client, chats)
    response = _go(client, _make_link(live_db, consumer.id, None))
    assert response.headers["location"] == "/experts/chats" and _session_user(response) == consumer.id


@requires_db
def test_only_the_hash_is_stored_and_it_expires_after_the_ttl(live_db, client, chats, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings().app, "expert_chat_link_ttl_hours", 5)
    _, url, _, _ = _opened(live_db, client, chats)
    token = _token(url)
    assert len(token) == 22                                  # token_urlsafe(16)
    link = live_db.scalars(select(ChatLink))[0]
    assert link.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token not in repr(live_db.sql("SELECT * FROM chat_links").all())
    hours = (link.expires_at - datetime.now(UTC)) / timedelta(hours=1)
    assert 4.9 < hours <= 5


@requires_db
def test_a_link_replaces_another_users_session(live_db, client, chats):  # noqa: F811
    chat_id, url, consumer, _ = _opened(live_db, client, chats)
    someone = live_db.user(name="Someone", phone_number="+15550100999")
    # The other session as the browser holds it: host-only, path /, like ours
    # (cookiejar files a dotless host under "<host>.local").
    client.cookies.set(web_session.SESSION_COOKIE, session_cookie(someone.id), domain="testserver.local", path="/")
    assert client.get("/api/me/invite").json()["invite_code"] == someone.invite_code
    response = _go(client, url)
    assert response.status_code == 303 and _session_user(response) == consumer.id
    assert client.cookies.get(web_session.SESSION_COOKIE) is not None
    assert client.get("/api/me/invite").json()["invite_code"] == consumer.invite_code


@requires_db
def test_the_session_is_the_link_owners_even_for_someone_elses_chat(live_db, client, chats):  # noqa: F811
    # Should never be created, but if a link names a chat of another user,
    # it still signs in only its own user (the chat API then answers 404).
    chat_id, _, _, _ = _opened(live_db, client, chats)
    stranger = live_db.user(name="Stranger", phone_number="+15550100998")
    response = _go(client, _make_link(live_db, stranger.id, chat_id))
    assert _session_user(response) == stranger.id


# ---------------------------------------------------------------- links that no longer work

@requires_db
def test_an_expired_link_goes_to_the_login_and_back_to_the_chat(live_db, client, chats):  # noqa: F811
    chat_id, url, _, _ = _opened(live_db, client, chats)
    live_db.sql("UPDATE chat_links SET expires_at = now() - interval '1 second'")
    response = _go(client, url)
    assert response.status_code == 303 and _session_user(response) is None
    assert _login_next(response) == f"/experts/chat?c={chat_id}"
    assert response.headers["cache-control"] == "no-store" and response.headers["referrer-policy"] == "no-referrer"


@requires_db
@pytest.mark.parametrize("token", ["AbCdEfGhIjKlMnOpQrStUv", "short", "x" * 65, "has.dots.in.it.and.more"])
def test_an_unknown_token_goes_to_the_plain_login(live_db, client, chats, token):  # noqa: F811
    _opened(live_db, client, chats)
    response = _go(client, f"/c/{token}")
    assert response.status_code == 303 and _session_user(response) is None
    assert response.headers["location"] == "/experts/login"


@requires_db
def test_a_deleted_user_gets_the_login_not_a_session(live_db, client, chats):  # noqa: F811
    chat_id, url, consumer, _ = _opened(live_db, client, chats)
    live_db.sql("UPDATE users SET status = 'DELETED' WHERE id = :id", id=consumer.id)
    response = _go(client, url)
    assert _session_user(response) is None and _login_next(response) == f"/experts/chat?c={chat_id}"
    # The row gone altogether: the link cascades away with it.
    live_db.sql("DELETE FROM users WHERE id = :id", id=consumer.id)
    response = _go(client, url)
    assert _session_user(response) is None and response.headers["location"] == "/experts/login"


@requires_db
def test_signing_out_everywhere_ends_the_links_issued_before(live_db, client, chats):  # noqa: F811
    chat_id, url, consumer, _ = _opened(live_db, client, chats)
    live_db.sql("UPDATE users SET sessions_revoked_at = now() + interval '1 second' WHERE id = :id", id=consumer.id)
    response = _go(client, url)
    assert _session_user(response) is None and _login_next(response) == f"/experts/chat?c={chat_id}"


@requires_db
@pytest.mark.parametrize("query", ["?next=https://evil.example/x", "?next=//evil.example", "?c=https://evil.example"])
def test_nothing_in_the_request_can_send_the_browser_off_site(live_db, client, chats, query):  # noqa: F811
    chat_id, url, _, _ = _opened(live_db, client, chats)
    valid = _go(client, _path(url) + query, headers={"Host": "evil.example", "X-Forwarded-Host": "evil.example"})
    assert valid.headers["location"] == f"/experts/chat?c={chat_id}"
    unknown = _go(client, "/c/AbCdEfGhIjKlMnOpQrStUv" + query)
    assert unknown.headers["location"] == "/experts/login"
    live_db.sql("UPDATE chat_links SET expires_at = now() - interval '1 second'")
    expired = _go(client, _path(url) + query)
    assert _login_next(expired) == f"/experts/chat?c={chat_id}"


def test_the_login_next_is_always_one_of_our_paths():
    chat_id = uuid.uuid4()
    assert links.login_path(None) == "/experts/login"
    assert links.login_path(chat_id) == f"/experts/login?next=%2Fexperts%2Fchat%3Fc%3D{chat_id}"


# ---------------------------------------------------------------- the flag, the rate limit, the logs

@requires_db
def test_the_link_is_a_404_while_the_flag_is_off(live_db, client, chats, monkeypatch):  # noqa: F811
    _, url, _, _ = _opened(live_db, client, chats)
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", False)
    response = _go(client, url)
    assert response.status_code == 404 and _session_user(response) is None


@requires_db
def test_links_are_rate_limited_per_ip(live_db, client, chats, monkeypatch):  # noqa: F811
    _, url, _, _ = _opened(live_db, client, chats)
    monkeypatch.setattr(main, "PUBLIC_REQUESTS_PER_MINUTE", 2)
    ip = {"x-forwarded-for": "203.0.113.7"}
    statuses = [_go(client, url, headers=ip).status_code for _ in range(3)]
    assert statuses == [303, 303, 429]
    assert _go(client, url, headers={"x-forwarded-for": "203.0.113.8"}).status_code == 303


@requires_db
def test_the_token_never_reaches_the_logs(live_db, client, chats, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    chat_id, url, consumer, _ = _opened(live_db, client, chats)
    token = _token(url)
    _go(client, url)
    expert_url = client.post(f"/internal/expert-chats/{chat_id}/link", json={"for": "expert"}, headers=chats).json()["url"]
    live_db.sql("UPDATE chat_links SET expires_at = now() - interval '1 second'")
    _go(client, url)
    _go(client, "/c/AbCdEfGhIjKlMnOpQrStUv")
    assert "expert chat link used" in caplog.text and "expert chat link refused" in caplog.text
    # What production writes: every line through the JSON formatter (uvicorn's
    # access line and httpx's request line hold the path; they are masked).
    formatter = JsonFormatter("wi-web-service")
    written = "\n".join(formatter.format(record) for record in caplog.records)
    assert "/c/<redacted>" in written
    for secret in (token, _token(expert_url), hashlib.sha256(token.encode()).hexdigest()):
        assert secret not in written
        # Our own records hold no token at all, before any masking.
        for record in caplog.records:
            if record.name.startswith("wi_"):
                assert secret not in repr(record.__dict__)


def test_public_links_use_public_base_url(monkeypatch):
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    assert AppConfig(_env_file=None).public_link("/c/x") == "http://localhost:8003/c/x"
    monkeypatch.setenv("PUBLIC_BASE_URL", " https://beta.getwi.app/ ")
    assert AppConfig(_env_file=None).public_link("/c/x") == "https://beta.getwi.app/c/x"


@requires_db
def test_creating_a_link_sweeps_the_users_expired_ones(live_db, client, chats):  # noqa: F811
    chat_id, _, consumer, _ = _opened(live_db, client, chats)
    live_db.sql("UPDATE chat_links SET expires_at = now() - interval '1 second'")
    _make_link(live_db, consumer.id, chat_id)
    assert len(live_db.scalars(select(ChatLink))) == 1


# ---------------------------------------------------------------- POST /internal/expert-chats/{id}/link

@requires_db
def test_a_new_link_for_the_user_or_for_the_expert(live_db, client, chats):  # noqa: F811
    chat_id, _, consumer, expert = _opened(live_db, client, chats)
    for who, user_id in (("user", consumer.id), ("expert", expert.user_id)):
        response = client.post(f"/internal/expert-chats/{chat_id}/link", json={"for": who}, headers=chats)
        assert response.status_code == 200 and set(response.json()) == {"url"}
        client.cookies.clear()
        opened = _go(client, response.json()["url"])
        assert opened.headers["location"] == f"/experts/chat?c={chat_id}" and _session_user(opened) == user_id


@requires_db
def test_the_link_endpoint_refuses_what_it_should(live_db, client, chats, monkeypatch):  # noqa: F811
    chat_id, _, consumer, expert = _opened(live_db, client, chats)
    path = f"/internal/expert-chats/{chat_id}/link"
    assert client.post(path, json={"for": "user"}).status_code == 401
    assert client.post(path, json={"for": "admin"}, headers=chats).status_code == 422
    assert client.post(path, json={}, headers=chats).status_code == 422
    missing = client.post(f"/internal/expert-chats/{uuid.uuid4()}/link", json={"for": "user"}, headers=chats)
    assert missing.status_code == 404 and missing.json()["detail"]["code"] == "chat_not_found"
    live_db.sql("UPDATE users SET status = 'DELETED' WHERE id = :id", id=expert.user_id)
    gone = client.post(path, json={"for": "expert"}, headers=chats)
    assert gone.status_code == 404 and gone.json()["detail"]["code"] == "user_not_found"
    assert client.post(path, json={"for": "user"}, headers=chats).status_code == 200
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", False)
    assert client.post(path, json={"for": "user"}, headers=chats).status_code == 404
    assert live_db.get(User, consumer.id).status == UserStatus.ACTIVE
    assert live_db.get(ExpertChat, chat_id) is not None
