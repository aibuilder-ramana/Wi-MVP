"""The wi-expert app: /health is open, everything else needs the service
token, the security headers are on every answer, the chat-link lookup answers
"no such link" with the chats off or an unknown token (the real lookup is in
test_expert_chats_links.py), and the gate's request id reaches the log lines."""
import logging

import pytest
from fastapi.testclient import TestClient

from wi_common.config import get_settings as common_settings
from wi_common.security.gate import REQUEST_ID_HEADER, RESOLVE_LINK_PATH
from wi_expert import main, request_id
from wi_expert.config import get_settings
from wi_expert.tests.conftest import SERVICE_TOKEN

AUTH = {"X-Service-Token": SERVICE_TOKEN}


@pytest.fixture
def client(service_token):
    return TestClient(main.app)     # no lifespan: no schema check, no database


def test_health_is_open_and_says_who_it_is(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy" and body["service"] == "wi-expert" and body["commit"]


def test_everything_else_needs_the_service_token(client):
    for path in ("/api/me/expert", "/nothing-here", "/docs", "/openapi.json", RESOLVE_LINK_PATH):
        assert client.get(path).status_code == 401, path
        assert client.get(path, headers={"X-Service-Token": "wrong"}).status_code == 401, path
        assert client.post(path, json={}).status_code == 401, path
    # With the token a path that does not exist is a plain 404, not a 401.
    assert client.get("/nothing-here", headers=AUTH).status_code == 404


def test_without_a_token_configured_only_development_is_open(client, monkeypatch):
    monkeypatch.setattr(common_settings().security, "internal_service_token", "")
    monkeypatch.setattr(common_settings().app, "env", "production")
    assert client.get("/nothing-here").status_code == 401
    assert client.get("/nothing-here", headers=AUTH).status_code == 401      # fail closed: never silently open
    monkeypatch.setattr(common_settings().app, "env", "development")
    assert client.get("/nothing-here").status_code == 404


def test_the_security_headers_are_on_every_answer_even_a_refusal(client):
    for response in (client.get("/health"), client.get("/nothing-here"), client.get("/nothing-here", headers=AUTH)):
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
        assert response.headers["cache-control"] == "no-store"
        assert "access-control-allow-origin" not in response.headers      # no browser ever calls this service


def test_the_chat_link_lookup_answers_no_such_link_with_the_chats_off(client):
    assert client.post(RESOLVE_LINK_PATH, json={"token": "t" * 43}, headers=AUTH).status_code == 404
    assert client.post(RESOLVE_LINK_PATH, json={}, headers=AUTH).status_code == 404      # off: nothing is read
    assert client.post(RESOLVE_LINK_PATH, json={"token": "t" * 43}).status_code == 401


def test_the_chat_link_lookup_needs_a_token_in_the_body(client, monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_chats_enabled", True)
    assert client.post(RESOLVE_LINK_PATH, json={}, headers=AUTH).status_code == 422


def test_the_gates_request_id_is_on_the_lines_of_that_request_only(client, caplog):
    from fastapi import APIRouter

    router = APIRouter()
    logger = logging.getLogger("wi_expert.test")

    @router.get("/log-something")
    async def log_something() -> dict[str, str]:
        logger.info("inside the request")
        return {}

    main.app.include_router(router)
    caplog.handler.addFilter(request_id.RequestIdFilter())
    caplog.set_level(logging.INFO)
    try:
        client.get("/log-something", headers={**AUTH, REQUEST_ID_HEADER: "0af7651916cd43dd8448eb211c80319c"})
        client.get("/log-something", headers={**AUTH, REQUEST_ID_HEADER: "bad id\nforged line"})
        client.get("/log-something", headers=AUTH)
    finally:
        main.app.router.routes.pop()
    lines = [r for r in caplog.records if r.name == "wi_expert.test"]
    assert [getattr(r, "request_id", None) for r in lines] == ["0af7651916cd43dd8448eb211c80319c", None, None]
    assert request_id.current() is None


def test_a_request_id_is_a_trace_id_or_a_uuid_and_nothing_else():
    assert request_id.clean("0af7651916cd43dd8448eb211c80319c")
    assert request_id.clean("1b4e28ba-2fa1-11d2-883f-0016d3cca427")
    for bad in (None, "", "x" * 10, "a" * 65, "abc\ndef", "abc def", "../etc"):
        assert request_id.clean(bad) is None, bad
