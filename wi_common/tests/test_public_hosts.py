"""Google comes back to the domain the person started on (askwi.ai or beta.getwi.app),
never to a host that isn't Wi's (wi_common/security/public_hosts.py, W-163)."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from wi_common.security.public_hosts import PUBLIC_HOST_HEADER, on_host, public_host

BETA_SIGNIN = "https://beta.getwi.app/auth/google/callback"


def test_only_wis_domains_count():
    assert public_host("askwi.ai") == "askwi.ai"
    assert public_host("ASKWI.AI:443") == "askwi.ai"
    assert public_host("beta.getwi.app") == "beta.getwi.app"
    for other in ("", None, "evil.example", "askwi.ai.evil.example", "getwi.app.evil", "localhost:8003"):
        assert public_host(other) is None, other


def test_the_return_address_moves_to_the_request_domain():
    assert on_host(BETA_SIGNIN, "askwi.ai") == "https://askwi.ai/auth/google/callback"
    assert on_host(BETA_SIGNIN, "beta.getwi.app") == BETA_SIGNIN
    assert on_host("https://beta.getwi.app/auth/callback?x=1", "askwi.ai") == "https://askwi.ai/auth/callback?x=1"


def test_a_foreign_host_or_a_dev_address_stays_as_configured():
    assert on_host(BETA_SIGNIN, "evil.example") == BETA_SIGNIN
    assert on_host(BETA_SIGNIN, None) == BETA_SIGNIN
    local = "http://localhost:8003/auth/callback"
    assert on_host(local, "askwi.ai") == local


@pytest.fixture
def live_signin(monkeypatch):
    from wi_web_service.auth import google_signin
    from wi_web_service.config import get_settings

    app = get_settings().app
    monkeypatch.setattr(app, "google_signin_mode", "live")
    monkeypatch.setattr(google_signin, "_mode", lambda: "live")      # CI has no Google client id
    monkeypatch.setattr(app, "google_signin_redirect_uri", BETA_SIGNIN)
    asked: list[str] = []

    def authorization_url(redirect_uri, state):
        asked.append(redirect_uri)
        return "https://accounts.google.com/o/oauth2/auth?fake=1", "verifier"

    monkeypatch.setattr(google_signin.oauth_manager, "get_identity_authorization_url", authorization_url)
    return asked


@pytest.mark.parametrize(("host", "expected"), [
    ("askwi.ai", "https://askwi.ai/auth/google/callback"),
    ("beta.getwi.app", BETA_SIGNIN),
    ("evil.example", BETA_SIGNIN),
])
def test_continue_with_google_comes_back_to_the_domain_it_started_on(live_signin, host, expected):
    from wi_web_service import main

    client = TestClient(main.app, base_url="https://testserver")
    response = client.get("/auth/google", headers={"host": host}, follow_redirects=False)
    assert response.status_code == 307
    assert live_signin == [expected]


def test_the_gate_tells_wi_expert_the_domain_and_never_passes_a_browsers_copy():
    from wi_web_service.experts.gate import proxy
    from wi_web_service.experts.gate.table import Auth

    route = SimpleNamespace(auth=Auth.OPTIONAL_USER)

    def headers_for(host):
        request = SimpleNamespace(headers={"host": host, PUBLIC_HOST_HEADER: "evil.example"})
        return proxy._upstream_headers(request, route, None, "req-1")  # noqa: SLF001

    assert headers_for("askwi.ai:443")[PUBLIC_HOST_HEADER] == "askwi.ai"
    assert headers_for("beta.getwi.app")[PUBLIC_HOST_HEADER] == "beta.getwi.app"
    assert PUBLIC_HOST_HEADER not in headers_for("evil.example")


def test_an_expert_page_link_is_shared_on_askwi():
    from wi_common.security.public_hosts import share_link

    assert share_link("https://beta.getwi.app/@gourav") == "https://askwi.ai/@gourav"
    assert share_link("https://askwi.ai/@gourav") == "https://askwi.ai/@gourav"
    assert share_link("http://localhost:8003/@gourav") == "http://localhost:8003/@gourav"
