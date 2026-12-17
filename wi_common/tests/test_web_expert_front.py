"""The static Wi Experts front served under /experts (wi_web_service/expert_front.py).

No database: these tests only read a temporary directory. The web-service
tests live here (wi_common/tests/test_web_*) by repo convention; the
pytest command in CI already runs this directory.
"""
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from wi_web_service import expert_front, main


def _settings(enabled: bool, directory: Path) -> SimpleNamespace:
    return SimpleNamespace(
        app=SimpleNamespace(expert_front_enabled=enabled, expert_front_dir=str(directory))
    )


@pytest.fixture
def front(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<!doctype html><html><head></head><body>HOME</body></html>")
    (tmp_path / "chats.html").write_text("<!doctype html><html><head></head><body>CHATS</body></html>")
    (tmp_path / "calendar").mkdir()
    (tmp_path / "calendar" / "past.html").write_text(
        "<!doctype html><html><head></head><body>PAST</body></html>"
    )
    (tmp_path / "p.html").write_text("<!doctype html><html><head></head><body>PUBLIC</body></html>")
    (tmp_path / "404.html").write_text("<!doctype html><html><head></head><body>NOTFOUND</body></html>")
    (tmp_path / "_next" / "static").mkdir(parents=True)
    (tmp_path / "_next" / "static" / "app.js").write_text("console.log('wi');")
    monkeypatch.setattr(expert_front, "get_settings", lambda: _settings(True, tmp_path))
    return TestClient(main.app)


def test_front_is_404_when_the_flag_is_off(monkeypatch, tmp_path):
    monkeypatch.setattr(expert_front, "get_settings", lambda: _settings(False, tmp_path))
    response = TestClient(main.app).get("/experts")
    assert response.status_code == 404
    assert response.json()["detail"] == "Not Found"


def test_root_goes_to_the_chats_and_pages_carry_microphone_and_no_store(front):
    root = front.get("/experts", follow_redirects=False)
    assert root.status_code == 302 and root.headers["location"] == "/experts/chats"
    response = front.get("/experts/chats")
    assert response.status_code == 200 and "CHATS" in response.text
    # StrictCSPMiddleware hardens the HTML with a fresh nonce.
    assert "nonce=" in response.text
    assert response.headers["permissions-policy"] == "camera=(), microphone=(self), geolocation=(), payment=()"
    assert response.headers["cache-control"] == "no-store"


def test_pages_use_the_export_shape_and_head_works(front):
    response = front.get("/experts/calendar/past")
    assert response.status_code == 200 and "PAST" in response.text
    head = front.head("/experts/calendar/past")
    assert head.status_code == 200
    assert head.headers["permissions-policy"].startswith("camera=(), microphone=(self)")


def test_static_assets_are_immutable(front):
    response = front.get("/experts/_next/static/app.js")
    assert response.status_code == 200
    assert response.text == "console.log('wi');"
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"


@pytest.mark.parametrize("path", ["/experts/../main.py", "/experts/%2e%2e/main.py", "/experts/..%2fmain.py"])
def test_path_traversal_is_refused(front, path):
    assert front.get(path).status_code == 404


def test_missing_page_serves_the_export_404(front):
    response = front.get("/experts/does-not-exist")
    assert response.status_code == 404
    assert "NOTFOUND" in response.text
    assert response.headers["cache-control"] == "no-store"


def test_directory_listing_is_never_served(front):
    # The directory exists but has no calendar.html or calendar/index.html.
    response = front.get("/experts/calendar")
    assert response.status_code == 404


def test_an_experts_public_page_is_the_one_exported_page_for_every_id(front):
    # /experts/p/<id> (owner, 2026-12-17): p.html reads the id from the address.
    response = front.get("/experts/p/0b6f5a8e-1d2c-4f3a-9a7e-3c1d2b4a5f60")
    assert response.status_code == 200 and "PUBLIC" in response.text
    assert front.get("/experts/p/abc/def").status_code == 404
    assert front.get("/experts/p/x.js").status_code == 404


def test_a_chat_has_its_own_address_and_old_addresses_move_in_one_step(front):
    # Owner, 2026-12-17: real addresses, one redirect from the server, never a chain.
    chat = front.get("/experts/chats/0b6f5a8e-1d2c-4f3a-9a7e-3c1d2b4a5f60")
    assert chat.status_code == 200 and "CHATS" in chat.text
    moved = {
        "/experts/chat?c=abc": "/experts/chats/abc",
        "/experts/chat?c=wi": "/experts/chats",
        "/experts/expert?c=abc": "/expert-chat?chat=abc",
        "/experts/onboarding/phone": "/expert-signup",
        "/experts/onboarding": "/expert-signup",
        "/experts/login?next=/experts/chats": "/expert-signup",
    }
    for old, new in moved.items():
        response = front.get(old, follow_redirects=False)
        assert (response.status_code, response.headers["location"]) == (302, new), old
    # Nothing from the request leaves the site.
    assert front.get("/experts/chat?c=//evil.example", follow_redirects=False).headers["location"] == "/experts/chats/%2F%2Fevil.example"
