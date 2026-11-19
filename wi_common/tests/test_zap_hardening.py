"""Fixes for the OWASP ZAP pre-CASA scan: response headers, self-hosted
fonts, no published API map, and no 500 on a malformed phone number."""
import pytest
from fastapi.testclient import TestClient

from llm_gateway.main import app as gateway_app
from wi_web_service import main as web
from wi_web_service.auth import rate_limit
from wi_web_service.csp import build_csp


@pytest.fixture(autouse=True)
def _fresh_limits():
    rate_limit._counters.clear()
    yield
    rate_limit._counters.clear()


@pytest.fixture
def client():
    return TestClient(web.app, base_url="https://testserver")


def test_pages_carry_the_isolation_and_no_store_headers(client):
    headers = client.get("/login").headers
    assert headers["cross-origin-resource-policy"] == "same-origin"
    assert headers["cross-origin-embedder-policy"] == "credentialless"
    assert headers["cross-origin-opener-policy"] == "same-origin"
    assert headers["cache-control"] == "no-store"


def test_api_answers_are_never_cached(client):
    assert client.get("/health").headers["cache-control"] == "no-store"
    assert client.post("/auth/logout").headers["cache-control"] == "no-store"


def test_static_files_keep_their_caching(client):
    response = client.get("/static/fonts/fonts.css")
    assert response.status_code == 200
    assert response.headers.get("cache-control") != "no-store"
    assert "/static/fonts/poppins-400-latin.woff2" in response.text


def test_fonts_are_self_hosted_and_the_csp_allows_no_third_party_fonts(client):
    page = client.get("/login").text
    assert "fonts.googleapis.com" not in page and "fonts.gstatic.com" not in page
    assert "/static/fonts/fonts.css" in page
    csp = build_csp("n")
    assert "googleapis" not in csp and "gstatic" not in csp and "font-src 'self';" in csp


@pytest.mark.parametrize("phone", ["not a phone", "123", ""])
def test_verifying_with_a_malformed_phone_is_a_400_not_a_500(client, phone):
    response = client.post("/auth/otp/verify", json={"phone_number": phone, "code": "123456"})
    assert response.status_code == 400 and "valid phone number" in response.json()["detail"]


def test_the_gateway_sends_security_headers():
    headers = TestClient(gateway_app).get("/health").headers
    assert headers["strict-transport-security"].startswith("max-age=")
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["cross-origin-resource-policy"] == "same-origin"
    assert headers["cache-control"] == "no-store"
