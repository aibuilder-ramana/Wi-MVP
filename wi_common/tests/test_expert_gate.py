"""The expert gate (wi_web_service/expert_gate/, plan-expert-server S02)
against a fake wi-expert: what is forwarded in each direction, who the caller
is, what is never forwarded, and that with EXPERT_SERVER_ENABLED off the old
routers answer exactly as before. The sessions are real (disposable Postgres,
fixtures in test_web_live_db); wi-expert is a FastAPI app that records what it
receives, reached through httpx's ASGI transport.
"""
import logging
import re
import uuid

import httpx
import pytest
from fastapi import FastAPI, Request, Response
from fastapi.routing import APIRoute
from starlette.routing import Match

from wi_common.config import get_settings as common_settings
from wi_common.security.gate import RESOLVE_LINK_PATH, USER_ID_HEADER
from wi_common.tests.test_web_live_db import client, live_db, requires_db, run, session_cookie  # noqa: F401 - fixtures
from wi_web_service import main
from wi_web_service.auth import session as web_session
from wi_web_service.config import AppConfig, Settings, get_settings
from wi_web_service.expert_gate import proxy, use_client
from wi_web_service.expert_gate.table import ROUTES, SSE, UPLOAD, Auth

TOKEN = "gate-test-service-token"  # noqa: S105 - a test value
EXPERT_PACKAGES = re.compile(r"wi_web_service\.(expert_calendar|expert_chats|expert_onboarding|twin_training)\b")
STAYS_IN_THE_GATE = {("GET", "/c/{token}")}


class FakeExpert:
    """wi-expert, as far as the gate can tell: every request is recorded and
    answered by `reply` (a 200 JSON by default)."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.reply = lambda request: Response(content=b'{"ok": true}', media_type="application/json")
        app = FastAPI()

        @app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
        async def anything(request: Request, path: str) -> Response:
            self.calls.append({
                "method": request.method, "path": request.url.path, "query": request.url.query,
                "headers": dict(request.headers), "body": await request.body(),
            })
            return self.reply(request)

        self.app = app

    @property
    def last(self) -> dict:
        return self.calls[-1]


@pytest.fixture
def expert(monkeypatch):
    """The gate on, wi-expert fake behind it."""
    monkeypatch.setattr(get_settings().app, "expert_server_enabled", True)
    monkeypatch.setattr(common_settings().security, "internal_service_token", TOKEN)
    fake = FakeExpert()
    connection = httpx.AsyncClient(transport=httpx.ASGITransport(app=fake.app), base_url="http://wi-expert")
    previous = use_client(connection)
    yield fake
    use_client(previous)
    run(connection.aclose())


def _user(live_db, **fields):  # noqa: F811
    return live_db.user(name="Asha", phone_number=f"+9180{uuid.uuid4().int % 10**8:08d}", **fields)


def _signed_in(client, user):  # noqa: F811
    client.cookies.set(web_session.SESSION_COOKIE, session_cookie(user.id))
    return client


# --- the table ---------------------------------------------------------------

def _registered(routes, prefix=""):
    """(path, APIRoute) of every route in the app, through the included routers."""
    for route in routes:
        if hasattr(route, "original_router"):
            yield from _registered(route.original_router.routes, prefix + route.include_context.prefix)
        elif isinstance(route, APIRoute):
            yield prefix + route.path, route


def test_the_table_is_exactly_the_routes_the_expert_packages_register():
    """A new expert route that is not in the table would be answered by the
    old code even with the gate on. This is the test that stops that."""
    registered = {
        (method, path)
        for path, route in _registered(main.app.router.routes)
        if EXPERT_PACKAGES.match(route.endpoint.__module__)
        for method in route.methods
    } - STAYS_IN_THE_GATE
    table = {route.key for route in ROUTES}
    assert registered - table == set(), "expert routes missing from expert_gate/table.py"
    assert table - registered == set(), "rows in expert_gate/table.py that no expert route registers"
    assert len(table) == len(ROUTES), "a row twice in the table"


def test_wi_expert_serves_exactly_the_routes_of_the_table():
    """The gate forwards every row of the table to wi-expert (S03): each one
    must be answered there, and wi-expert has no route the gate would not
    forward (its /health and the /c/{token} lookup the gate calls itself)."""
    from wi_expert import main as expert_main

    served = {
        (method, path)
        for path, route in _registered(expert_main.app.router.routes)
        for method in route.methods
    } - {("GET", "/health"), ("POST", RESOLVE_LINK_PATH)}
    table = {route.key for route in ROUTES}
    assert table - served == set(), "table rows that wi-expert does not serve"
    assert served - table == set(), "wi-expert routes that the gate would not forward"


def test_the_chat_link_stays_in_the_gate():
    registered = {(method, path) for path, route in _registered(main.app.router.routes) for method in route.methods}
    assert registered >= STAYS_IN_THE_GATE
    assert not STAYS_IN_THE_GATE & {route.key for route in ROUTES}


def test_every_row_is_the_first_gate_route_to_match_its_own_path(monkeypatch):
    """A fixed word comes before a parameter (/api/chats/events before
    /api/chats/{chat_id}), so no row is shadowed and each keeps its marks."""
    monkeypatch.setattr(get_settings().app, "expert_server_enabled", True)
    routes = proxy.gate_routes()
    for row in ROUTES:
        scope = {"type": "http", "method": row.method, "path": re.sub(r"\{[^}]+\}", "x", row.path)}
        first = next(r for r in routes if r.matches(scope)[0] is Match.FULL)
        assert first.name == f"expert_gate:{row.method}:{row.path}", row.key


def test_the_gate_routes_come_first_in_the_app():
    names = [getattr(route, "name", "") or "" for route in main.app.router.routes[: len(ROUTES)]]
    assert all(name.startswith("expert_gate:") for name in names)


def test_what_the_table_marks_matches_the_routes_that_need_it():
    by_key = {route.key: route for route in ROUTES}
    assert SSE in by_key[("GET", "/api/chats/events")].marks
    assert by_key[("POST", "/api/me/expert/identity-check")].marks == (UPLOAD,)
    assert by_key[("GET", "/auth/expert-google/callback")].auth is Auth.OPTIONAL_USER
    assert by_key[("POST", "/internal/expert-chats/open")].auth is Auth.SERVICE
    assert by_key[("GET", "/api/chats/me")].auth is Auth.USER
    assert {route.auth for route in ROUTES if route.path.startswith("/internal/")} == {Auth.SERVICE}


def test_timeouts_follow_the_marks():
    by_key = {route.key: route for route in ROUTES}
    assert proxy._timeout(by_key[("GET", "/api/chats/events")]).read is None
    assert proxy._timeout(by_key[("POST", "/api/me/expert/identity-check")]).read == proxy.UPLOAD_READ_SECONDS
    assert proxy._timeout(by_key[("GET", "/api/chats/me")]).read == proxy.API_READ_SECONDS
    assert proxy._timeout(by_key[("GET", "/api/chats/me")]).connect == proxy.CONNECT_SECONDS


# --- the flag ----------------------------------------------------------------

@requires_db
def test_with_the_gate_off_the_old_routers_answer_and_nothing_is_sent(live_db, client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings().app, "expert_server_enabled", False)
    fake = FakeExpert()
    previous = use_client(httpx.AsyncClient(transport=httpx.ASGITransport(app=fake.app), base_url="http://wi-expert"))
    try:
        # EXPERT_CHATS_ENABLED is off by default: the old router says 404 before any session check.
        assert client.get("/api/chats/me").status_code == 404
        assert client.get("/api/me/expert").status_code == 404
        assert client.get("/experts/anything", follow_redirects=False).status_code == 404   # the front's own answer
    finally:
        use_client(previous)
    assert fake.calls == []


@requires_db
def test_with_the_gate_on_the_old_routers_do_not_answer(live_db, client, expert):  # noqa: F811
    user = _user(live_db)
    # The old router would say 404 (chats are off); the gate forwards, wi-expert answers.
    assert _signed_in(client, user).get("/api/chats/me").json() == {"ok": True}
    assert expert.last["path"] == "/api/chats/me"


def test_the_flag_defaults_to_off_and_a_url_is_needed_to_turn_it_on():
    assert AppConfig().expert_server_enabled is False
    with pytest.raises(RuntimeError, match="EXPERT_SERVER_URL"):
        Settings(app=AppConfig(EXPERT_SERVER_ENABLED=True, EXPERT_SERVER_URL="wi-expert"))
    Settings(app=AppConfig(EXPERT_SERVER_ENABLED=True, EXPERT_SERVER_URL="http://wi-expert.railway.internal:8000"))


# --- identity ------------------------------------------------------------------

@requires_db
def test_a_signed_in_route_goes_with_the_service_token_and_the_user_the_session_names(live_db, client, expert):  # noqa: F811
    user = _user(live_db)
    response = _signed_in(client, user).get("/api/me/availability?week=2026-12-14&x=1")
    assert response.status_code == 200 and response.json() == {"ok": True}
    call = expert.last
    assert (call["method"], call["path"], call["query"]) == ("GET", "/api/me/availability", "week=2026-12-14&x=1")
    assert call["headers"]["x-service-token"] == TOKEN
    assert call["headers"][USER_ID_HEADER.lower()] == str(user.id)
    assert call["headers"]["x-request-id"]


@requires_db
def test_without_a_session_the_answer_is_the_401_of_today_and_nothing_is_sent(live_db, client, expert):  # noqa: F811
    assert client.get("/api/me/availability").status_code == 401
    assert client.get("/api/me/availability").json() == {"detail": "Not signed in"}
    client.cookies.set(web_session.SESSION_COOKIE, "not-a-token")
    assert client.get("/api/me/availability").status_code == 401
    assert expert.calls == []


@requires_db
def test_a_revoked_or_deleted_session_is_refused_at_the_gate(live_db, client, expert):  # noqa: F811
    from datetime import UTC, datetime, timedelta

    user = _user(live_db, sessions_revoked_at=datetime.now(UTC) + timedelta(minutes=5))
    assert _signed_in(client, user).get("/api/me/availability").status_code == 401
    assert _signed_in(client, type("Gone", (), {"id": uuid.uuid4()})).get("/api/me/availability").status_code == 401
    assert expert.calls == []


@requires_db
def test_a_user_id_header_from_the_browser_is_never_trusted(live_db, client, expert):  # noqa: F811
    asha, other = _user(live_db), _user(live_db)
    # Signed in as Asha, claiming to be someone else: wi-expert gets Asha.
    _signed_in(client, asha).get("/api/me/availability", headers={USER_ID_HEADER: str(other.id)})
    assert expert.last["headers"][USER_ID_HEADER.lower()] == str(asha.id)
    # Not signed in at all: refused, and not forwarded.
    anonymous = type(client)(main.app, base_url="https://testserver")
    assert anonymous.get("/api/me/availability", headers={USER_ID_HEADER: str(other.id)}).status_code == 401
    # A route that works without a session forwards it, but never as a user.
    anonymous.get("/auth/expert-google/callback?state=s&code=c", headers={USER_ID_HEADER: str(other.id)})
    assert USER_ID_HEADER.lower() not in expert.last["headers"]


@requires_db
def test_the_session_cookie_never_leaves_but_the_oauth_cookies_do(live_db, client, expert):  # noqa: F811
    user = _user(live_db)
    _signed_in(client, user)
    client.get("/api/me/expert/google/connect", headers={
        "cookie": f"{web_session.SESSION_COOKIE}={session_cookie(user.id)}; expert_google_pkce=abc123; other=1"})
    cookie = expert.last["headers"]["cookie"]
    assert "expert_google_pkce=abc123" in cookie and "other=1" in cookie
    assert web_session.SESSION_COOKIE not in cookie
    # Only the session cookie: no Cookie header at all.
    client.get("/api/me/availability")
    assert "cookie" not in expert.last["headers"]


@requires_db
def test_a_route_that_works_with_or_without_a_session_sends_the_user_only_when_there_is_one(live_db, client, expert):  # noqa: F811
    user = _user(live_db)
    anonymous = type(client)(main.app, base_url="https://testserver")
    assert anonymous.get("/auth/expert-google/callback?state=s&code=c", follow_redirects=False).status_code == 200
    assert USER_ID_HEADER.lower() not in expert.last["headers"]
    _signed_in(client, user).get("/auth/expert-google/callback?state=s&code=c", follow_redirects=False)
    assert expert.last["headers"][USER_ID_HEADER.lower()] == str(user.id)


@requires_db
def test_a_service_route_carries_the_callers_own_token_and_never_the_gates(live_db, client, expert):  # noqa: F811
    body = {"expert_id": str(uuid.uuid4())}
    client.post("/internal/expert-chats/open", json=body, headers={"X-Service-Token": "the-callers-token"})
    call = expert.last
    assert call["headers"]["x-service-token"] == "the-callers-token"
    assert USER_ID_HEADER.lower() not in call["headers"]
    assert b"expert_id" in call["body"]
    # No token from the caller: none is added, wi-expert refuses it. The gate never lends its own.
    client.post("/internal/expert-chats/open", json=body)
    assert "x-service-token" not in expert.last["headers"]
    # Even a signed-in browser calling an internal path is not given the token.
    _signed_in(client, _user(live_db)).get("/internal/taxonomy")
    assert "x-service-token" not in expert.last["headers"] and USER_ID_HEADER.lower() not in expert.last["headers"]


@requires_db
def test_every_route_of_the_table_is_forwarded_as_itself(live_db, client, expert):  # noqa: F811
    user = _user(live_db)
    _signed_in(client, user)
    for row in ROUTES:
        path = re.sub(r"\{[^}]+\}", str(uuid.uuid4()), row.path)
        before = len(expert.calls)
        response = client.request(row.method, path, headers={"X-Service-Token": "caller"})
        assert response.status_code == 200, row.key
        assert len(expert.calls) == before + 1, row.key
        call = expert.last
        assert (call["method"], call["path"]) == (row.method, path), row.key
        sent_user = USER_ID_HEADER.lower() in call["headers"]
        assert sent_user is (row.auth is not Auth.SERVICE), row.key


@requires_db
def test_the_path_and_query_arrive_as_they_were_sent(live_db, client, expert):  # noqa: F811
    _signed_in(client, _user(live_db)).patch("/api/me/expert/expertises/dog%20walker?q=a%20b&z=%2F&e=%C3%A9")
    call = expert.last
    assert call["path"] == "/api/me/expert/expertises/dog walker"
    assert call["query"] == "q=a%20b&z=%2F&e=%C3%A9"


@requires_db
def test_a_dot_segment_never_turns_one_route_into_another(live_db, client, expert):  # noqa: F811
    """/api/chats/../messages would be resolved to /api/messages on the way to wi-expert,
    a different route of there, carrying the gate's token."""
    user = _signed_in(client, _user(live_db))
    for path in ("/api/chats/../messages", "/api/chats/%2e%2e/messages", "/api/me/consultations/./cancel",
                 "/api/chats/x/slots/.."):
        assert user.request("POST", path).status_code in (404, 405), path
    assert expert.calls == []


# --- the way back ----------------------------------------------------------------

@requires_db
def test_status_body_cookies_and_redirects_come_back_as_they_are(live_db, client, expert):  # noqa: F811
    def reply(request):
        response = Response(status_code=302, headers={"Location": "https://accounts.google.com/o/oauth2/v2/auth?x=1"})
        response.headers.append("Set-Cookie", "expert_google_pkce=abc; Max-Age=600; HttpOnly; Secure; SameSite=lax")
        response.headers.append("Set-Cookie", "expert_google_state=def; Max-Age=600; HttpOnly; Secure; SameSite=lax")
        response.headers["X-Internal-Detail"] = "never shown to a browser"
        response.headers["Content-Security-Policy"] = "default-src 'none'"
        return response

    expert.reply = reply
    user = _user(live_db)
    response = _signed_in(client, user).get("/api/me/expert/google/connect", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "https://accounts.google.com/o/oauth2/v2/auth?x=1"
    cookies = response.headers.get_list("set-cookie")
    assert len(cookies) == 2 and cookies[0].startswith("expert_google_pkce=abc") and cookies[1].startswith("expert_google_state=def")
    assert "x-internal-detail" not in response.headers
    assert response.headers["content-security-policy"] != "default-src 'none'"   # this service's own, not wi-expert's


@requires_db
def test_an_error_of_wi_expert_is_passed_on_and_logged_without_the_body(live_db, client, expert, caplog):  # noqa: F811
    expert.reply = lambda request: Response(status_code=500, content=b"traceback with secret-body-text")
    caplog.set_level(logging.INFO)
    response = _signed_in(client, _user(live_db)).get("/api/me/consultations")
    assert response.status_code == 500
    errors = [r for r in caplog.records if r.name == "wi_web_service.expert_gate" and r.levelno >= logging.ERROR]
    assert errors and errors[0].status == 500
    assert "secret-body-text" not in caplog.text


@requires_db
@pytest.mark.parametrize("failure", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow"), httpx.RemoteProtocolError("bad")])
def test_wi_expert_not_answering_is_a_502_logged_as_an_error(live_db, client, caplog, failure, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings().app, "expert_server_enabled", True)

    def refuse(request):
        raise failure

    connection = httpx.AsyncClient(transport=httpx.MockTransport(refuse), base_url="http://wi-expert")
    previous = use_client(connection)
    caplog.set_level(logging.INFO)
    try:
        user = _user(live_db)
        client.cookies.set(web_session.SESSION_COOKIE, session_cookie(user.id))
        response = client.post("/api/me/expert/ai/profile", json={"private": "what the expert teaches"},
                               headers={"cookie": f"{web_session.SESSION_COOKIE}={session_cookie(user.id)}; k=v-secret"})
    finally:
        use_client(previous)
        run(connection.aclose())
    assert response.status_code == 502
    assert response.json()["detail"] == "expert_server_unavailable"
    errors = [r for r in caplog.records if r.name == "wi_web_service.expert_gate" and r.levelno == logging.ERROR]
    assert len(errors) == 1 and errors[0].error == type(failure).__name__ and errors[0].request_id
    # Neither the body nor a cookie is in any log line.
    assert "what the expert teaches" not in caplog.text and "v-secret" not in caplog.text and session_cookie(user.id) not in caplog.text


# --- bodies --------------------------------------------------------------------------

@requires_db
def test_an_upload_reaches_wi_expert_byte_for_byte(live_db, client, expert):  # noqa: F811
    payload = bytes(range(256)) * 4096          # 1 MB, every byte value
    user = _user(live_db)
    _signed_in(client, user).post(
        "/api/me/expert/identity-check", files={"file": ("id.jpg", payload, "image/jpeg")}, data={"kind": "photo"})
    call = expert.last
    assert call["headers"]["content-type"].startswith("multipart/form-data; boundary=")
    assert payload in call["body"] and b'name="kind"' in call["body"]


@requires_db
def test_a_body_over_the_limit_is_a_413_and_nothing_is_sent(live_db, client, expert, monkeypatch):  # noqa: F811
    user = _signed_in(client, _user(live_db))
    too_big = b"x" * (proxy.MAX_BODY_BYTES + 1)
    response = user.post("/api/me/expert/ai/profile", content=too_big)           # declared length
    assert response.status_code == 413 and response.json() == {"detail": "request_too_large"}
    # An upload has a higher ceiling than a JSON call.
    big_upload = b"y" * (proxy.MAX_BODY_BYTES + 10)
    assert user.post("/api/me/expert/identity-check", content=big_upload).status_code == 200
    assert user.post("/api/me/expert/identity-check", content=b"z" * (proxy.MAX_UPLOAD_BODY_BYTES + 1)).status_code == 413
    # A body with no declared length is counted as it streams.
    monkeypatch.setattr(proxy, "MAX_BODY_BYTES", 1000)
    before = len(expert.calls)

    def chunks():
        for _ in range(20):
            yield b"w" * 100

    assert user.post("/api/me/expert/ai/profile", content=chunks()).status_code == 413
    assert len([c for c in expert.calls[before:] if c["path"] == "/api/me/expert/ai/profile"]) <= 1


@requires_db
def test_an_event_stream_comes_back_with_its_events(live_db, client, expert):  # noqa: F811
    events = b"retry: 3000\n\nevent: message\ndata: {\"n\": 1}\n\nevent: message\ndata: {\"n\": 2}\n\n"
    expert.reply = lambda request: Response(content=events, media_type="text/event-stream",
                                            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
    response = _signed_in(client, _user(live_db)).get("/api/chats/events", headers={"Last-Event-ID": "41"})
    assert response.status_code == 200 and response.content == events
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache" and response.headers["x-accel-buffering"] == "no"
    assert expert.last["headers"]["last-event-id"] == "41"


# --- /c/{token} ------------------------------------------------------------------------

def _link_reply(expert, **resolution):
    expert.reply = lambda request: Response(content=__import__("json").dumps(resolution), media_type="application/json")


@requires_db
def test_a_chat_link_is_looked_up_in_wi_expert_and_the_session_is_issued_here(live_db, client, expert):  # noqa: F811
    user, chat_id = _user(live_db), uuid.uuid4()
    _link_reply(expert, user_id=str(user.id), chat_id=str(chat_id), reason="ok")
    response = client.get("/c/" + "t" * 43, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == f"/experts/chat?c={chat_id}"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert web_session.SESSION_COOKIE in response.cookies
    call = expert.last
    assert (call["method"], call["path"], call["query"]) == ("POST", RESOLVE_LINK_PATH, "")
    assert call["headers"]["x-service-token"] == TOKEN
    assert call["body"] == b'{"token":"' + b"t" * 43 + b'"}'          # in the body, never in a URL


@requires_db
def test_a_refused_chat_link_goes_to_the_login_and_back_to_its_chat(live_db, client, expert):  # noqa: F811
    chat_id = uuid.uuid4()
    _link_reply(expert, user_id=None, chat_id=str(chat_id), reason="expired")
    response = client.get("/c/" + "t" * 43, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"].startswith("/experts/login?next=")
    assert web_session.SESSION_COOKIE not in response.cookies
    expert.reply = lambda request: Response(status_code=404, content=b'{"detail":"Not Found"}', media_type="application/json")
    unknown = client.get("/c/" + "t" * 43, follow_redirects=False)
    assert unknown.headers["location"] == "/experts/login" and web_session.SESSION_COOKIE not in unknown.cookies


@requires_db
def test_a_chat_link_never_signs_anyone_in_when_wi_expert_is_down(live_db, client, expert, caplog):  # noqa: F811
    expert.reply = lambda request: Response(status_code=503)
    response = client.get("/c/" + "t" * 43, follow_redirects=False)
    assert response.status_code == 502 and web_session.SESSION_COOKIE not in response.cookies
    ours = " ".join(r.getMessage() + str(r.__dict__) for r in caplog.records if r.name.startswith("wi_web_service"))
    assert ours and "t" * 43 not in ours      # the token is a bearer credential: never in this service's logs


@requires_db
def test_the_chat_link_does_not_need_the_old_chats_flag_while_the_gate_is_on(live_db, client, expert):  # noqa: F811
    assert get_settings().app.expert_chats_enabled is False
    _link_reply(expert, user_id=None, reason="unknown")
    assert client.get("/c/" + "t" * 43, follow_redirects=False).status_code == 303


@requires_db
def test_with_the_gate_off_the_chat_link_is_the_old_one(live_db, client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(get_settings().app, "expert_server_enabled", False)
    assert client.get("/c/" + "t" * 43, follow_redirects=False).status_code == 404    # chats off: as before
