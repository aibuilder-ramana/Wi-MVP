"""Service-token auth, Pub/Sub OIDC verification, CORS allowlist and
security headers (wi_common.security.service_auth)."""
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from wi_common.config import get_settings
from wi_common.security import service_auth


@pytest.fixture
def production(monkeypatch):
    monkeypatch.setattr(get_settings().app, "env", "production")
    security = get_settings().security
    monkeypatch.setattr(security, "internal_service_token", "s3cret-token")
    monkeypatch.setattr(security, "gmail_pubsub_audience", "https://wi-ingestion.example/webhooks/gmail-pubsub")
    monkeypatch.setattr(security, "gmail_pubsub_service_account", "pubsub-push@wi.iam.gserviceaccount.com")
    return security


def _app():
    app = FastAPI()
    service_auth.install_http_hardening(app, csp="default-src 'self'", browser_facing=True)

    @app.get("/internal/thing", dependencies=[Depends(service_auth.require_service_token)])
    async def thing():
        return {"ok": True}

    @app.get("/public")
    async def public():
        return {"ok": True}

    return TestClient(app)


def test_internal_routes_refuse_callers_without_the_service_token(production):
    client = _app()
    assert client.get("/internal/thing").status_code == 401
    assert client.get("/internal/thing", headers={"X-Service-Token": "wrong"}).status_code == 401
    assert client.get("/internal/thing", headers={"X-Service-Token": "s3cret-token"}).status_code == 200


def test_an_unset_token_refuses_everyone_outside_development(production, monkeypatch):
    monkeypatch.setattr(production, "internal_service_token", "")
    assert _app().get("/internal/thing").status_code == 401
    monkeypatch.setattr(get_settings().app, "env", "development")
    assert _app().get("/internal/thing").status_code == 200


def test_service_headers_carry_the_token(production):
    assert service_auth.service_headers() == {"X-Service-Token": "s3cret-token"}


def test_every_response_has_the_security_headers(production):
    response = _app().get("/public")
    for name in ("Strict-Transport-Security", "X-Content-Type-Options", "X-Frame-Options", "Content-Security-Policy"):
        assert name in response.headers, name


def test_only_the_logo_and_expert_pictures_may_be_shown_on_other_sites(production):
    """ChatGPT and Claude show Wi's cards with the logo and expert pictures;
    everything else stays same-origin."""
    app = FastAPI()
    service_auth.install_http_hardening(app, csp="default-src 'self'", browser_facing=True)

    @app.get("/{path:path}")
    async def anything(path: str):
        return {"ok": True}

    client = TestClient(app)
    for path in ("/static/experts/priya-raman.png", "/static/wi-logo.png"):
        assert client.get(path).headers["Cross-Origin-Resource-Policy"] == "cross-origin", path
    for path in ("/static/app.js", "/expert/tok", "/public", "/static/wi-logo.png.bak/x"):
        assert client.get(path).headers["Cross-Origin-Resource-Policy"] == "same-origin", path


def test_cors_allows_only_the_configured_origins(production):
    client = _app()
    ok = client.options("/public", headers={"Origin": "https://beta.getwi.app", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "https://beta.getwi.app"
    evil = client.options("/public", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert evil.headers.get("access-control-allow-origin") is None


def test_pubsub_push_needs_a_google_token_for_our_audience_and_service_account(production, monkeypatch):
    from google.oauth2 import id_token

    claims = {"email": "pubsub-push@wi.iam.gserviceaccount.com", "email_verified": True}
    seen = {}

    def verify(token, request, audience):
        seen["audience"] = audience
        if token != "good":
            raise ValueError("bad signature")
        return claims

    monkeypatch.setattr(id_token, "verify_oauth2_token", verify)
    assert service_auth.verify_pubsub_push("Bearer good") is True
    assert seen["audience"] == production.gmail_pubsub_audience
    assert service_auth.verify_pubsub_push("Bearer forged") is False
    assert service_auth.verify_pubsub_push(None) is False
    claims["email"] = "someone-else@attacker.iam.gserviceaccount.com"
    assert service_auth.verify_pubsub_push("Bearer good") is False


def test_pubsub_push_is_refused_when_verification_is_not_configured(production, monkeypatch):
    monkeypatch.setattr(production, "gmail_pubsub_audience", "")
    assert service_auth.verify_pubsub_push("Bearer anything") is False


def test_emails_and_phone_numbers_are_masked_in_log_lines():
    import json
    import logging

    from wi_common.utils.logging import JsonFormatter

    record = logging.LogRecord("x", logging.INFO, "f", 1, "sync for %s from %s", ("me@gmail.com", "+918307952536"), None)
    record.phone_number = "+918307952536"
    line = json.loads(JsonFormatter("t").format(record))
    assert "me@gmail.com" not in line["message"] and "8307952536" not in json.dumps(line)
    assert line["message"].endswith("+********2536")


def test_encryption_keys_rotate_without_breaking_old_tokens(monkeypatch):
    from cryptography.fernet import Fernet

    from wi_common.security.encryption import TokenEncryption

    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    monkeypatch.setattr(get_settings().encryption, "key", old)
    stored = TokenEncryption().encrypt({"refresh_token": "r"})
    monkeypatch.setattr(get_settings().encryption, "key", f"{new},{old}")
    rotated = TokenEncryption().rotate(stored)
    monkeypatch.setattr(get_settings().encryption, "key", new)
    assert TokenEncryption().decrypt(rotated) == {"refresh_token": "r"}


def test_phone_numbers_in_request_paths_are_masked():
    from wi_common.utils.pii import mask_text
    assert mask_text('"DELETE /internal/users/by-phone/%2B919999900001 HTTP/1.1"') == '"DELETE /internal/users/by-phone/+********0001 HTTP/1.1"'
