"""CASA sign-in hardening: the Postgres auth store (single-use codes and
links, shared rate limits), the cross-site request check, one-time link
tokens kept out of logs, and the placeholder encryption key refused."""
import logging
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from llm_gateway.pii import mask_text
from wi_common.config import PLACEHOLDER_ENCRYPTION_KEY, get_settings
from wi_common.db.models import AuthLoginCode, AuthRateLimit, AuthUsedToken
from wi_common.security import whatsapp_signing
from wi_common.security.encryption import TokenEncryption
from wi_common.tests.test_web_live_db import live_db, requires_db, run  # noqa: F401 - fixtures
from wi_web_service import main
from wi_web_service.auth import store

PHONE = "+918000000001"
NOW = datetime.now(UTC)


@pytest.fixture
def pg(live_db):  # noqa: F811
    return store.PostgresStore()


# --- Postgres store ----------------------------------------------------------------

@requires_db
def test_rate_limits_are_shared_and_keyed_by_an_hmac_not_the_phone(pg, live_db):  # noqa: F811
    results = [run(pg.hit(f"otp_send:{PHONE}", 3, 3600)) for _ in range(4)]
    assert results == [True, True, True, False]
    (row,) = live_db.scalars(select(AuthRateLimit))
    assert row.count == 4 and PHONE not in row.key_hash and len(row.key_hash) == 64


@requires_db
def test_a_rate_limit_window_starts_again_once_it_has_passed(pg, live_db):  # noqa: F811
    run(pg.hit("ip:1.2.3.4", 1, 3600))
    live_db.sql("UPDATE auth_rate_limits SET resets_at = now() - interval '1 second'")
    assert run(pg.hit("ip:1.2.3.4", 1, 3600)) is True


@requires_db
def test_a_login_code_is_stored_hashed_and_works_once(pg, live_db):  # noqa: F811
    run(pg.save_code(PHONE, "482913", NOW + timedelta(minutes=5)))
    (row,) = live_db.scalars(select(AuthLoginCode))
    assert "482913" not in row.code_hash and PHONE not in row.phone_hash
    assert run(pg.check_code(PHONE, "482913", NOW)) == "ok"
    assert run(pg.check_code(PHONE, "482913", NOW)) == "missing"
    assert live_db.scalars(select(AuthLoginCode)) == []


@requires_db
def test_wrong_guesses_then_the_code_is_dropped(pg, live_db):  # noqa: F811
    run(pg.save_code(PHONE, "482913", NOW + timedelta(minutes=5)))
    outcomes = [run(pg.check_code(PHONE, "000000", NOW)) for _ in range(store.MAX_CODE_ATTEMPTS)]
    assert outcomes == ["wrong"] * store.MAX_CODE_ATTEMPTS
    assert run(pg.check_code(PHONE, "482913", NOW)) == "missing"


@requires_db
def test_an_expired_code_or_a_replaced_one_fails(pg):
    run(pg.save_code(PHONE, "111111", NOW - timedelta(seconds=1)))
    assert run(pg.check_code(PHONE, "111111", NOW)) == "missing"
    run(pg.save_code(PHONE, "222222", NOW + timedelta(minutes=5)))
    run(pg.save_code(PHONE, "333333", NOW + timedelta(minutes=5)))     # asked again
    assert run(pg.check_code(PHONE, "222222", NOW)) == "wrong"
    assert run(pg.check_code(PHONE, "333333", NOW)) == "ok"


@requires_db
def test_a_link_token_is_usable_once(pg, live_db):  # noqa: F811
    assert run(pg.use_token("connect:abc", NOW + timedelta(minutes=30))) is True
    assert run(pg.use_token("connect:abc", NOW + timedelta(minutes=30))) is False
    (row,) = live_db.scalars(select(AuthUsedToken))
    assert "abc" not in row.token_hash


def test_a_link_is_remembered_until_it_would_have_expired_anyway():
    token = whatsapp_signing.mint_token("connect", uuid.uuid4())
    expiry = whatsapp_signing.expires_at(token)
    assert expiry is not None and timedelta(minutes=20) <= expiry - datetime.now(UTC) <= timedelta(minutes=31)
    assert whatsapp_signing.expires_at("not-a-token") is None


# --- cross-site requests (CSRF) -------------------------------------------------------

@pytest.fixture
def client():
    return TestClient(main.app, base_url="https://testserver")


@pytest.mark.parametrize("headers", [
    {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
    {"Sec-Fetch-Site": "same-site", "Origin": "https://other.getwi.app"},
    {"Origin": "https://evil.example"},                     # older browser: no Sec-Fetch-Site
    {"Sec-Fetch-Site": "cross-site"},
], ids=["cross-site", "sibling-subdomain", "origin-only", "fetch-site-only"])
def test_a_state_change_from_another_site_is_refused(client, headers):
    response = client.post("/auth/logout", headers=headers)
    assert response.status_code == 403


@pytest.mark.parametrize("headers", [
    {"Sec-Fetch-Site": "same-origin", "Origin": "https://testserver"},
    {"Origin": "https://testserver"},
    {},                                                     # a server-to-server caller
], ids=["same-origin", "own-origin", "no-browser-headers"])
def test_our_own_pages_and_servers_are_not_refused(client, headers):
    assert client.post("/auth/logout", headers=headers).status_code == 200


def test_reading_is_never_refused(client):
    assert client.get("/health", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200


def test_an_allowlisted_origin_may_post(client, monkeypatch):
    monkeypatch.setattr(get_settings().security, "cors_allowed_origins", "https://getwi.app")
    response = client.post("/auth/logout", headers={"Sec-Fetch-Site": "same-site", "Origin": "https://getwi.app"})
    assert response.status_code == 200


# --- one-time tokens never reach a log --------------------------------------------------

@pytest.mark.parametrize("line", [
    'GET /connect/whatsapp/7f0c.2941.ab12cd HTTP/1.1" 200',
    "https://beta.getwi.app/connect/whatsapp/7f0c.2941.ab12cd",
    "/expert/Zx-9_kQ2/answer",
])
def test_link_tokens_in_a_path_are_redacted(line):
    masked = mask_text(line)
    assert "7f0c.2941" not in masked and "Zx-9_kQ2" not in masked and "<redacted>" in masked


def test_a_link_request_logs_no_token(client, caplog):
    token = whatsapp_signing.mint_token("connect", uuid.uuid4())
    with caplog.at_level(logging.INFO):
        logging.getLogger("uvicorn.access").info('"GET /connect/whatsapp/%s HTTP/1.1" 200', token)
    from llm_gateway.logging_config import JsonFormatter
    assert all(token not in JsonFormatter("test").format(r) for r in caplog.records)


# --- the committed placeholder encryption key ---------------------------------------------

def test_the_placeholder_encryption_key_is_refused_outside_development(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings.encryption, "key", PLACEHOLDER_ENCRYPTION_KEY)
    monkeypatch.setattr(settings.app, "env", "production")
    with pytest.raises(RuntimeError, match="ENCRYPTION_KEY"):
        TokenEncryption()
    monkeypatch.setattr(settings.app, "env", "development")
    TokenEncryption()                                       # local runs and tests still work
