"""Short chat links on wi-expert: service.create_chat_link / resolve_chat_link,
POST /internal/expert-chats/links/resolve (what the gate's GET /c/{token}
asks) and POST /internal/expert-chats/{id}/link, against a disposable
Postgres. A link is a bearer credential: these tests pin down when it
resolves to a user, what it says when it does not, and that the token never
lands in the database or the logs. The cookie and the redirect are the gate's
(wi_common/tests/test_expert_gate.py, test_expert_chats_links.py).
"""
import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

import pytest
from sqlalchemy import select

from wi_common.db.models import ChatLink, Expert, ExpertChat, User, UserStatus
from wi_common.security.gate import RESOLVE_LINK_PATH
from wi_common.utils.logging import JsonFormatter
from wi_expert.config import AppConfig, get_settings
from wi_expert.expert_chats import service
from wi_expert.tests.support import SERVICE_TOKEN, client, live_db, requires_db, run  # noqa: F401 - fixtures
from wi_expert.tests.test_expert_chats_open import _consumer, _open, _seed, chats_on  # noqa: F401 - fixture

BASE = "https://links.example.test"
UNKNOWN = "AbCdEfGhIjKlMnOpQrStUv"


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


def _token(url: str) -> str:
    return urlsplit(url).path.removeprefix("/c/")


def _resolve(client, token, headers):  # noqa: F811
    return client.post(RESOLVE_LINK_PATH, json={"token": token}, headers=headers)


def _make_link(live_db, user_id, chat_id) -> str:  # noqa: F811
    async def go() -> str:
        async with live_db.factory() as session:
            url = await service.create_chat_link(session, user_id, chat_id)
            await session.commit()
            return url
    return run(go())


# ---------------------------------------------------------------- a valid link

@requires_db
def test_a_valid_link_resolves_to_its_user_and_chat(live_db, client, chats):  # noqa: F811
    chat_id, url, consumer, _ = _opened(live_db, client, chats)
    assert url.startswith(BASE + "/c/")                      # PUBLIC_BASE_URL, trailing slash dropped
    response = _resolve(client, _token(url), chats)
    assert response.status_code == 200
    assert response.json() == {"user_id": str(consumer.id), "chat_id": str(chat_id), "reason": "ok"}
    assert live_db.scalars(select(ChatLink))[0].last_used_at is not None


@requires_db
def test_a_link_is_reusable_until_it_expires(live_db, client, chats):  # noqa: F811
    chat_id, url, consumer, _ = _opened(live_db, client, chats)
    for _ in range(3):
        assert _resolve(client, _token(url), chats).json()["user_id"] == str(consumer.id)


@requires_db
def test_a_link_without_a_chat_resolves_without_one(live_db, client, chats):  # noqa: F811
    _, _, consumer, _ = _opened(live_db, client, chats)
    token = _token(_make_link(live_db, consumer.id, None))
    assert _resolve(client, token, chats).json() == {"user_id": str(consumer.id), "chat_id": None, "reason": "ok"}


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
def test_the_link_belongs_to_its_user_even_for_someone_elses_chat(live_db, client, chats):  # noqa: F811
    # Should never be created, but if a link names a chat of another user,
    # it still resolves only to its own user (the chat API then answers 404).
    chat_id, _, _, _ = _opened(live_db, client, chats)
    stranger = live_db.user(name="Stranger", phone_number="+15550100998")
    token = _token(_make_link(live_db, stranger.id, chat_id))
    assert _resolve(client, token, chats).json()["user_id"] == str(stranger.id)


# ---------------------------------------------------------------- links that no longer work

@requires_db
def test_an_expired_link_names_the_chat_but_no_user(live_db, client, chats):  # noqa: F811
    chat_id, url, _, _ = _opened(live_db, client, chats)
    live_db.sql("UPDATE chat_links SET expires_at = now() - interval '1 second'")
    assert _resolve(client, _token(url), chats).json() == {"user_id": None, "chat_id": str(chat_id), "reason": "expired"}


@requires_db
@pytest.mark.parametrize("token", [UNKNOWN, "short", "x" * 65, "has.dots.in.it.and.more"])
def test_an_unknown_token_is_a_404(live_db, client, chats, token):  # noqa: F811
    _opened(live_db, client, chats)
    assert _resolve(client, token, chats).status_code == 404


@requires_db
def test_a_deleted_user_gets_no_session(live_db, client, chats):  # noqa: F811
    chat_id, url, consumer, _ = _opened(live_db, client, chats)
    live_db.sql("UPDATE users SET status = 'DELETED' WHERE id = :id", id=consumer.id)
    assert _resolve(client, _token(url), chats).json() == {"user_id": None, "chat_id": str(chat_id), "reason": "user_gone"}
    # The row gone altogether: the link cascades away with it.
    live_db.sql("DELETE FROM users WHERE id = :id", id=consumer.id)
    assert _resolve(client, _token(url), chats).status_code == 404


@requires_db
def test_signing_out_everywhere_ends_the_links_issued_before(live_db, client, chats):  # noqa: F811
    chat_id, url, consumer, _ = _opened(live_db, client, chats)
    live_db.sql("UPDATE users SET sessions_revoked_at = now() + interval '1 second' WHERE id = :id", id=consumer.id)
    assert _resolve(client, _token(url), chats).json() == {"user_id": None, "chat_id": str(chat_id), "reason": "revoked"}


# ---------------------------------------------------------------- the flag, the token, the logs

@requires_db
def test_the_lookup_needs_the_service_token(live_db, client, chats):  # noqa: F811
    _, url, _, _ = _opened(live_db, client, chats)
    client.headers.pop("X-Service-Token")
    assert _resolve(client, _token(url), {}).status_code == 401
    assert _resolve(client, _token(url), {"X-Service-Token": "wrong"}).status_code == 401


@requires_db
def test_the_lookup_is_a_404_while_the_flag_is_off(live_db, client, chats, monkeypatch):  # noqa: F811
    _, url, _, _ = _opened(live_db, client, chats)
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", False)
    assert _resolve(client, _token(url), chats).status_code == 404


@requires_db
def test_the_token_never_reaches_the_logs(live_db, client, chats, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    chat_id, url, consumer, _ = _opened(live_db, client, chats)
    token = _token(url)
    _resolve(client, token, chats)
    expert_url = client.post(f"/internal/expert-chats/{chat_id}/link", json={"for": "expert"}, headers=chats).json()["url"]
    live_db.sql("UPDATE chat_links SET expires_at = now() - interval '1 second'")
    _resolve(client, token, chats)
    _resolve(client, UNKNOWN, chats)
    # What production writes: every line through the JSON formatter (uvicorn's
    # access line and httpx's request line hold the path; they are masked).
    formatter = JsonFormatter("wi-expert")
    written = "\n".join(formatter.format(record) for record in caplog.records)
    for secret in (token, _token(expert_url), hashlib.sha256(token.encode()).hexdigest()):
        assert secret not in written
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
        found = _resolve(client, _token(response.json()["url"]), chats).json()
        assert found == {"user_id": str(user_id), "chat_id": str(chat_id), "reason": "ok"}


@requires_db
def test_the_link_endpoint_refuses_what_it_should(live_db, client, chats, monkeypatch):  # noqa: F811
    chat_id, _, consumer, expert = _opened(live_db, client, chats)
    path = f"/internal/expert-chats/{chat_id}/link"
    client.headers.pop("X-Service-Token")
    assert client.post(path, json={"for": "user"}).status_code == 401
    client.headers["X-Service-Token"] = SERVICE_TOKEN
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
