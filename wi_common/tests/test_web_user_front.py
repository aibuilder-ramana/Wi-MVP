"""The Wi web app for users served at the site root (wi_web_service/fronts/user_app.py).

No database: the export is a temporary directory and sign-in is faked. With
the build there, a signed-in user gets the new app at /, /circle,
/connectors, /channels and /settings; a visitor keeps the welcome page and
/login. Without it, the old pages are served (test_web_misc.py et al.)."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from wi_common.tests.web_routes import patch_routes
from wi_web_service import main
from wi_web_service.fronts import user_app as user_front

PAGES = {"/": "HOME", "/circle": "CIRCLE", "/connectors": "CONNECTORS", "/channels": "CHANNELS", "/settings": "SETTINGS",
         "/settings/usage": "USAGE", "/expert-chat": "EXPERTCHAT"}


def _page(text: str) -> str:
    return f"<!doctype html><html><head></head><body>{text}</body></html>"


@pytest.fixture
def build(tmp_path: Path, monkeypatch):
    for name, text in {"index": "HOME", "circle": "CIRCLE", "connectors": "CONNECTORS", "channels": "CHANNELS",
                       "settings": "SETTINGS", "expert-chat": "EXPERTCHAT", "404": "NOTFOUND"}.items():
        (tmp_path / f"{name}.html").write_text(_page(text))
    (tmp_path / "settings").mkdir()
    (tmp_path / "settings" / "usage.html").write_text(_page("USAGE"))
    (tmp_path / "circle.txt").write_text("rsc payload")
    (tmp_path / "circle").mkdir()
    (tmp_path / "circle" / "__next._tree.txt").write_text("tree")
    (tmp_path / "_next" / "static").mkdir(parents=True)
    (tmp_path / "_next" / "static" / "app.js").write_text("console.log('wi');")
    settings = SimpleNamespace(app=SimpleNamespace(user_front_dir=str(tmp_path)))
    monkeypatch.setattr(user_front, "get_settings", lambda: settings)
    return tmp_path


def _signed_in(monkeypatch, who):
    async def current(request):
        return who
    monkeypatch.setattr(user_front, "get_signed_in_user_or_none", current)
    patch_routes(monkeypatch, "get_signed_in_user_or_none", current)


@pytest.fixture
def user(build, monkeypatch):
    _signed_in(monkeypatch, SimpleNamespace(id="u1"))
    return TestClient(main.app)


@pytest.fixture
def visitor(build, monkeypatch):
    _signed_in(monkeypatch, None)
    return TestClient(main.app)


@pytest.mark.parametrize(("path", "text"), PAGES.items())
def test_a_signed_in_user_gets_the_new_app_pages(user, path, text):
    response = user.get(path, follow_redirects=False)
    assert response.status_code == 200 and text in response.text
    assert response.headers["cache-control"] == "no-store"
    assert "nonce=" in response.text           # the strict CSP still hardens the page


@pytest.mark.parametrize("who", ["user", "visitor"])
def test_the_old_usage_page_moved_into_settings(who, request):
    # Owner, 2026-12-31: usage lives under Settings now; old links still arrive.
    response = request.getfixturevalue(who).get("/usage", follow_redirects=False)
    assert response.status_code in (302, 303, 307) and response.headers["location"] == "/settings/usage"


def test_the_old_workspace_sends_a_signed_in_user_home(user):
    assert user.get("/workspace", follow_redirects=False).headers["location"] == "/"


@pytest.mark.parametrize("path", ["/circle", "/connectors", "/channels", "/settings", "/settings/usage", "/expert-chat",
                                  "/workspace"])
def test_a_visitor_is_sent_to_login(visitor, path):
    response = visitor.get(path, follow_redirects=False)
    assert response.status_code in (302, 303, 307) and response.headers["location"] == "/login"


def test_the_login_page_sends_a_visitor_to_the_chat(visitor):
    """Owner, 2026-12-16: the first page is the chat; signing up happens inside it."""
    response = visitor.get("/login", follow_redirects=False)
    assert response.status_code in (302, 303, 307) and response.headers["location"] == "/"


def test_a_visitor_gets_the_chat(visitor):
    """Owner, 2026-12-16: free messages, then sign up with WhatsApp - whatever Google sign-in says."""
    response = visitor.get("/", follow_redirects=False)
    assert response.status_code == 200 and "HOME" in response.text


def test_the_app_files_and_page_data_are_served(visitor):
    js = visitor.get("/_next/static/app.js")
    assert js.status_code == 200 and js.headers["cache-control"] == "public, max-age=31536000, immutable"
    assert visitor.get("/circle.txt").text == "rsc payload"
    assert visitor.get("/circle/__next._tree.txt").text == "tree"


@pytest.mark.parametrize("path", ["/index.html", "/circle.html", "/api/nothing-here", "/internal/x.js",
                                  "/nothing.js", "/circle/", "/%2e%2e/%2e%2e/etc/passwd"])
def test_html_api_paths_and_missing_files_are_not_answered_from_the_build(visitor, path):
    assert visitor.get(path, follow_redirects=False).status_code == 404


def test_without_the_build_the_old_pages_are_served(tmp_path, monkeypatch):
    monkeypatch.setattr(user_front, "get_settings", lambda: SimpleNamespace(app=SimpleNamespace(user_front_dir=str(tmp_path))))
    _signed_in(monkeypatch, SimpleNamespace(id="u1"))
    client = TestClient(main.app)
    assert client.get("/", follow_redirects=False).headers["location"] == "/workspace"
    assert client.get("/connectors", follow_redirects=False).headers["location"] == "/workspace"
    assert client.get("/_next/static/app.js").status_code == 404


def test_become_an_expert_is_one_address_for_everyone(build, visitor):
    # Owner, 2026-12-17: /expert, open to anyone; the page works out where you are.
    (build / "expert.html").write_text(_page("EXPERT"))
    assert "EXPERT" in visitor.get("/expert").text
    # The old address moves once, keeping Google's ?google=... answer.
    old = visitor.get("/expert-signup?google=ok", follow_redirects=False)
    assert (old.status_code, old.headers["location"]) == (301, "/expert?google=ok")
    assert visitor.get("/expert-signup", follow_redirects=False).headers["location"] == "/expert"
