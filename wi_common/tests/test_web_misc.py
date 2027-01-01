"""The rest of wi_web_service: the signed-in page gates and landing redirect,
the catch-all error handler, sign-up eligibility (user cap and invite codes),
the ops deletion check against a real schema, session edge cases and the
service's own settings."""
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import jwt
import pytest

from wi_common.db.models import UserStatus
from wi_common.tests.test_web_live_db import client, live_db, requires_db, run, sign_in  # noqa: F401 - fixtures
from wi_common.tests.web_routes import patch_routes
from wi_web_service import main
from wi_web_service.api import ops
from wi_web_service.auth import invites, session
from wi_web_service.config import AppConfig, SessionConfig, Settings, get_settings

PAGES = ["/settings", "/workspace", "/circle", "/invite", "/usage"]


# --- pages and redirects ----------------------------------------------------------------

def test_health(client):  # noqa: F811
    body = client.get("/health").json()
    assert body["status"] == "healthy" and body["service"] == "wi-web-service"


def test_a_signed_out_visitor_gets_the_welcome_page(client, monkeypatch):  # noqa: F811
    patch_routes(monkeypatch, "get_signed_in_user_or_none", AsyncMock(return_value=None))
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 200 and "Welcome to Wi" in response.text


@pytest.mark.parametrize("path", PAGES)
def test_signed_out_pages_go_to_login(client, monkeypatch, path):  # noqa: F811
    patch_routes(monkeypatch, "get_signed_in_user_or_none", AsyncMock(return_value=None))
    response = client.get(path, follow_redirects=False)
    assert response.status_code == 307 and response.headers["location"] == "/login"


@pytest.mark.parametrize("path", PAGES)
def test_signed_in_pages_render(client, monkeypatch, path):  # noqa: F811
    patch_routes(monkeypatch, "get_signed_in_user_or_none", AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4())))
    response = client.get(path)
    assert response.status_code == 200 and response.text.startswith("<!doctype html>")
    assert f'<a class="active" href="{path}"' in response.text


def test_a_signed_in_landing_goes_to_the_workspace(client, monkeypatch):  # noqa: F811
    patch_routes(monkeypatch, "get_signed_in_user_or_none", AsyncMock(return_value=SimpleNamespace(id=uuid.uuid4())))
    assert client.get("/", follow_redirects=False).headers["location"] == "/workspace"


def test_the_login_page_renders_for_a_signed_out_visitor(client, monkeypatch):  # noqa: F811
    patch_routes(monkeypatch, "get_signed_in_user_or_none", AsyncMock(return_value=None))
    assert client.get("/login").status_code == 200


def test_an_unhandled_error_is_a_plain_500_with_nothing_leaked(monkeypatch, caplog):
    from fastapi.testclient import TestClient

    patch_routes(monkeypatch, "get_signed_in_user_or_none", AsyncMock(side_effect=RuntimeError("db password=hunter2")))
    response = TestClient(main.app, base_url="https://testserver", raise_server_exceptions=False).get("/settings")
    assert response.status_code == 500 and response.json() == {"detail": "Internal server error"}
    assert "hunter2" not in response.text
    assert "unhandled exception" in caplog.text


def test_the_edge_ip_is_what_gets_rate_limited(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(main, "PUBLIC_REQUESTS_PER_MINUTE", 1)
    first = client.post("/auth/logout", headers={"x-real-ip": "203.0.113.1"})
    other_ip = client.post("/auth/logout", headers={"x-real-ip": "203.0.113.2"})
    again = client.post("/auth/logout", headers={"x-real-ip": "203.0.113.1"})
    assert (first.status_code, other_ip.status_code, again.status_code) == (200, 200, 429)


def test_a_made_up_forwarded_for_does_not_escape_the_limit(client, monkeypatch):  # noqa: F811
    # X-Forwarded-For comes from the client; a new value per request must not
    # count as a new caller.
    monkeypatch.setattr(main, "PUBLIC_REQUESTS_PER_MINUTE", 1)
    codes = [client.post("/auth/logout", headers={"x-real-ip": "203.0.113.5", "x-forwarded-for": f"198.51.100.{n}"}).status_code
             for n in range(2)]
    assert codes == [200, 429]


def test_usage_needs_a_session(client):  # noqa: F811
    assert client.get("/api/usage").status_code == 401


@requires_db
def test_usage_is_returned_when_signed_in(client, live_db):  # noqa: F811
    body = sign_in(client, live_db.user(phone_number="+918000000001").id).get("/api/usage").json()
    assert body == {"enabled": False, "can_buy": False}


# --- sessions ---------------------------------------------------------------------------

def _token(claims):
    return jwt.encode(claims, get_settings().session.secret_key, algorithm=session.JWT_ALGORITHM)


def test_a_session_without_a_subject_is_refused(client):  # noqa: F811
    now = datetime.now(UTC)
    client.cookies.set(session.SESSION_COOKIE, _token({"iat": now, "exp": now + timedelta(hours=1)}))
    response = client.get("/api/me")
    assert response.status_code == 401 and response.json()["detail"] == "Invalid session"


async def test_signed_in_row_treats_a_vanished_account_as_signed_out():
    from fastapi import HTTPException

    class Empty:
        async def get(self, *_):
            return None

    with pytest.raises(HTTPException) as error:
        await session.signed_in_row(Empty(), SimpleNamespace(id=uuid.uuid4()))
    assert error.value.status_code == 401


async def test_no_cookie_means_no_signed_in_user():
    assert await session.get_signed_in_user_or_none(SimpleNamespace(cookies={})) is None


def test_the_session_cookie_uses_the_configured_domain(client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings().session, "cookie_domain", "getwi.app")
    for host in ("getwi.app", "beta.getwi.app"):
        response = client.post("/auth/logout", headers={"host": host})
        assert "Domain=getwi.app" in response.headers["set-cookie"]


def test_on_another_host_the_cookie_belongs_to_that_host(client, monkeypatch):  # noqa: F811
    # W-163: on askwi.ai a Domain=.getwi.app cookie is thrown away by the browser,
    # so a WhatsApp sign-in "worked" and the person stayed signed out.
    monkeypatch.setattr(get_settings().session, "cookie_domain", ".getwi.app")
    for host in ("askwi.ai", "askwi.ai:443", "notgetwi.app", "wi-web-service-production.up.railway.app"):
        cookie = client.post("/auth/logout", headers={"host": host}).headers["set-cookie"]
        assert "wi_session=" in cookie and "Domain=" not in cookie, host


def test_the_cookie_domain_rule():
    from wi_web_service.auth import cookie_domain as rule

    settings = get_settings().session
    before = settings.cookie_domain
    try:
        settings.cookie_domain = ".getwi.app"
        cases = {"": ".getwi.app", "getwi.app": ".getwi.app", "beta.getwi.app": ".getwi.app",
                 "askwi.ai": None, "evilgetwi.app": None}
        for host, expected in cases.items():
            token = rule._request_host.set(host)
            try:
                assert rule.cookie_domain() == expected, host
            finally:
                rule._request_host.reset(token)
        settings.cookie_domain = ""
        assert rule.cookie_domain() is None
    finally:
        settings.cookie_domain = before


# --- sign-up eligibility ----------------------------------------------------------------

@requires_db
def test_an_invite_less_signup_is_fine_under_the_cap(live_db):  # noqa: F811
    async def check():
        async with live_db.factory() as s:
            return await invites.resolve_inviter(s, "+918000000009", None)
    assert run(check()) is None


@requires_db
def test_a_real_invite_code_resolves_to_its_inviter(live_db):  # noqa: F811
    inviter = live_db.user(phone_number="+918000000001", invite_code="ASHA2026")

    async def check(code):
        async with live_db.factory() as s:
            return await invites.resolve_inviter(s, "+918000000009", code)
    assert run(check("ASHA2026")) == inviter.id
    with pytest.raises(invites.SignupNotAllowed, match="isn't valid"):
        run(check("MADEUP99"))


@requires_db
def test_a_full_wi_refuses_new_signups_but_deleted_accounts_free_their_slot(live_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings().app, "max_users", 2)
    live_db.user(phone_number="+918000000001")
    gone = live_db.user(phone_number="+918000000002", status=UserStatus.DELETED)

    async def check():
        async with live_db.factory() as s:
            return await invites.resolve_inviter(s, "+918000000009", None)
    assert run(check()) is None
    live_db.sql("UPDATE users SET status = 'ACTIVE' WHERE id = :id", id=gone.id)
    with pytest.raises(invites.SignupNotAllowed, match="full"):
        run(check())


# --- ops: what is left after a deletion -------------------------------------------------

@pytest.fixture
def checkpoints(live_db):  # noqa: F811
    """wi-super-root's LangGraph table, which lives outside wi_common's models."""
    if live_db.sql("SELECT to_regclass('public.checkpoints')").scalar():
        pytest.skip("a real checkpoints table already exists here; not writing into it")
    live_db.sql("CREATE TABLE checkpoints (thread_id text NOT NULL)")
    yield live_db
    live_db.sql("DROP TABLE checkpoints")


@requires_db
def test_rows_left_finds_every_trace_of_a_number(checkpoints):
    asha = checkpoints.user(phone_number="+91 80000-00001")
    checkpoints.user(phone_number="+918000000002")
    checkpoints.sql("INSERT INTO checkpoints VALUES ('whatsapp:918000000001'), (:u), ('someone-else')", u=str(asha.id))

    assert run(ops._user_ids_for("918000000001")) == [asha.id]
    assert run(ops._user_ids_for("8000000001")) == []          # the last ten digits alone match nobody
    left = run(ops._rows_left([asha.id], "918000000001"))
    assert left == {"whatsapp_threads": 2, "users": 1}


@requires_db
def test_rows_left_is_empty_once_everything_is_gone(checkpoints):
    assert run(ops._user_ids_for("918000000001")) == []
    assert run(ops._rows_left([uuid.uuid4()], "918000000001")) == {}


def test_a_failed_ops_deletion_is_a_503_and_stops(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import wi_common.security.service_auth as service_auth

    monkeypatch.setattr(ops, "_user_ids_for", AsyncMock(return_value=[uuid.uuid4()]))
    monkeypatch.setattr(ops, "delete_account", AsyncMock(side_effect=ops.AccountDeletionFailed("super-root down")))
    monkeypatch.setattr(service_auth, "get_settings", lambda: SimpleNamespace(
        security=SimpleNamespace(internal_service_token="t" * 40), app=SimpleNamespace(env="production")))
    app = FastAPI()
    app.include_router(ops.router)

    response = TestClient(app).delete("/internal/ops/accounts/by-phone/+918000000001", headers={"X-Service-Token": "t" * 40})
    assert response.status_code == 503 and "safe to retry" in response.json()["detail"]


@pytest.mark.parametrize("phone", ["8000000001", "80000-00001", "1234"])
def test_ops_deletion_needs_the_country_code(monkeypatch, phone):
    """The last ten digits are shared across countries (+1 / +91): without the
    country code nothing is looked up or deleted, and ops is told why."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    import wi_common.security.service_auth as service_auth

    lookup = AsyncMock(return_value=[uuid.uuid4()])
    monkeypatch.setattr(ops, "_user_ids_for", lookup)
    monkeypatch.setattr(service_auth, "get_settings", lambda: SimpleNamespace(
        security=SimpleNamespace(internal_service_token="t" * 40), app=SimpleNamespace(env="production")))
    app = FastAPI()
    app.include_router(ops.router)

    response = TestClient(app).delete(f"/internal/ops/accounts/by-phone/{phone}", headers={"X-Service-Token": "t" * 40})
    assert response.status_code == 400 and "country code" in response.json()["detail"]
    lookup.assert_not_called()


# --- settings ---------------------------------------------------------------------------

@pytest.mark.parametrize(("allowlist", "phone", "expected"), [
    ("8307952536", "918307952536", True),
    ("+91 83079 52536, 9999999999", "+918307952536", True),
    ("8307952536", "+918307952537", False),
    ("", "+918307952536", False),
    ("8307952536", None, False),
])
def test_demo_phones_match_on_the_national_number(allowlist, phone, expected):
    assert AppConfig(DEMO_PHONE_ALLOWLIST=allowlist).is_demo_phone(phone) is expected


def test_a_real_deployment_refuses_the_placeholder_secrets(monkeypatch):
    for name in ("SESSION_SECRET_KEY", "SESSION_OTP_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("APP_ENV", "production")
    # The nested defaults are read when the module loads, so build them fresh here.
    with pytest.raises(RuntimeError, match="SESSION_SECRET_KEY and SESSION_OTP_SECRET_KEY"):
        Settings(app=AppConfig(), session=SessionConfig())

    monkeypatch.setenv("SESSION_SECRET_KEY", "a-real-secret")
    monkeypatch.setenv("SESSION_OTP_SECRET_KEY", "another-real-secret")
    assert Settings(app=AppConfig(), session=SessionConfig()).app.env == "production"


def test_redis_is_one_shared_lazy_client(monkeypatch):
    from wi_common.security import redis as shared_redis

    shared_redis.get_redis.cache_clear()
    try:
        first = shared_redis.get_redis()
        assert first is shared_redis.get_redis()
    finally:
        shared_redis.get_redis.cache_clear()
