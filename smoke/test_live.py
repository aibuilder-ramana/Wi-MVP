"""What every deploy must keep true. See conftest.py for how these run."""
import uuid

import pytest

from .conftest import SERVICE_NAMES, URLS

_ANY_USER = str(uuid.uuid4())


# --- 1. every service is up -------------------------------------------------------

@pytest.mark.parametrize("name", sorted(URLS))
def test_service_is_healthy(http, name):
    response = http.get(f"{URLS[name]}/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy" and body["service"] == SERVICE_NAMES[name]


# --- 2. the website works for a signed-out visitor ----------------------------------

def test_the_old_login_page_goes_to_the_chat(http):
    # Owner, 2026-12-16: no sign-in page - the chat is the first page and the WhatsApp code comes inside it.
    response = http.get(f"{URLS['web']}/login", follow_redirects=False)
    assert response.status_code in (302, 303, 307) and response.headers["location"] == "/"


def test_a_visitor_gets_the_chat_or_the_welcome_page(http):
    # A visitor sees the chat at / (3 free messages, then sign up with WhatsApp). The chat page picks its chat from the
    # address in the browser (?c=, #364), so the served HTML is the app's frame
    # ("New problem") rather than the message box.
    response = http.get(f"{URLS['web']}/")
    assert response.status_code == 200 and any(
        marker in response.text for marker in ("Message Wi", "Chat with Wi", "Welcome to Wi"))
    me = http.get(f"{URLS['web']}/api/chat/me")
    assert me.status_code == 401 or me.json()["kind"] == "visitor"


@pytest.mark.parametrize("path", ["/settings", "/workspace"])
def test_signed_in_pages_send_a_visitor_to_login(http, path):
    response = http.get(f"{URLS['web']}{path}")
    assert response.status_code in (302, 303, 307)
    assert response.headers["location"].endswith("/login")


def test_security_headers_are_set(http):
    headers = http.get(f"{URLS['web']}/login").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert "max-age=" in headers["strict-transport-security"]
    assert "default-src" in headers["content-security-policy"]


# --- 3. nothing internal answers without the service token ----------------------------

_PROTECTED = [
    ("ingestion", "POST", f"/sync/cancel/{_ANY_USER}"),
    ("ingestion", "POST", f"/push/gmail/watch/{_ANY_USER}"),
    ("ingestion", "POST", f"/push/gmail/stop/{_ANY_USER}"),
    ("super_root", "POST", "/internal/google-connected"),
    ("super_root", "POST", "/internal/agent/run"),
    # Not a phone number: even with auth broken this could never match an account.
    ("web", "DELETE", "/internal/ops/accounts/by-phone/not-a-phone"),
    # wi-expert has no public address: this one crosses the web's gate and is
    # refused by wi-expert itself (a 502 here means the gate cannot reach it).
    ("web", "POST", "/internal/expert-chats/open"),
    ("llm_gateway", "GET", "/v1/models"),
    ("llm_gateway", "POST", "/v1/chat/completions"),
    ("llm_gateway", "POST", "/v1/embeddings"),
]


@pytest.mark.parametrize(("name", "method", "path"), _PROTECTED, ids=[f"{n}{p}" for n, _, p in _PROTECTED])
def test_internal_routes_refuse_anonymous_callers(http, name, method, path):
    response = http.request(method, f"{URLS[name]}{path}", json={})
    assert response.status_code in (401, 403), f"{method} {path} answered {response.status_code}"


def test_an_unknown_chat_link_goes_to_the_login(http):
    """GET /c/{token} asks wi-expert (private) through the gate: an unknown
    token is a redirect to the user app's WhatsApp sign-in (since 2026-12-17)
    and no session. A 502 means the web cannot reach wi-expert."""
    response = http.get(f"{URLS['web']}/c/smoke-not-a-real-token")
    assert response.status_code == 303, response.status_code
    assert response.headers["location"] == "/?signup=&next=%2Fexperts%2Fchats"
    assert "wi_session=" not in response.headers.get("set-cookie", "")


# --- 4. webhooks refuse anything Google or Meta didn't sign ---------------------------

def test_gmail_webhook_refuses_an_unsigned_push(http):
    response = http.post(f"{URLS['ingestion']}/webhooks/gmail-pubsub", json={"message": {"data": "e30="}})
    assert response.status_code in (401, 403)


def test_calendar_webhook_ignores_an_unknown_channel(http):
    """Also proves wi-ingestion can reach its database (it looks the channel up)."""
    response = http.post(f"{URLS['ingestion']}/webhooks/google-calendar", headers={"x-goog-channel-id": f"smoke-{_ANY_USER}"})
    assert response.status_code == 200 and response.json() == {"status": "ignored"}


def test_whatsapp_webhook_refuses_a_bad_signature(http):
    # Empty body: even if signature checks were off, there is nothing to process.
    response = http.post(f"{URLS['super_root']}/webhooks/whatsapp-meta", content=b"{}",
                         headers={"content-type": "application/json", "x-hub-signature-256": "sha256=0"})
    assert response.status_code == 403


def test_whatsapp_webhook_handshake_refuses_a_wrong_verify_token(http):
    response = http.get(f"{URLS['super_root']}/webhooks/whatsapp-meta",
                        params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "x"})
    assert response.status_code == 403


# --- 5. no API map published -------------------------------------------------------

@pytest.mark.parametrize("name", sorted(URLS))
@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_api_docs_are_not_published(http, name, path):
    """They'd hand anyone a full map of every route (CASA / ZAP finding)."""
    assert http.get(f"{URLS[name]}{path}").status_code == 404


def test_becoming_an_expert_is_one_address(http):
    """Owner, 2026-12-17: /expert for everyone; the old /expert-signup moves there once."""
    assert http.get(f"{URLS['web']}/expert", follow_redirects=False).status_code == 200
    old = http.get(f"{URLS['web']}/expert-signup", follow_redirects=False)
    assert (old.status_code, old.headers.get("location")) == (301, "/expert")
