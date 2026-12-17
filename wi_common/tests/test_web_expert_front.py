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
    (tmp_path / "onboarding").mkdir()
    (tmp_path / "onboarding" / "phone.html").write_text(
        "<!doctype html><html><head></head><body>PHONE</body></html>"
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


def test_root_serves_index_html_with_microphone_and_no_store(front):
    response = front.get("/experts")
    assert response.status_code == 200
    assert "HOME" in response.text
    # StrictCSPMiddleware hardens the HTML with a fresh nonce.
    assert "nonce=" in response.text
    assert response.headers["permissions-policy"] == "camera=(), microphone=(self), geolocation=(), payment=()"
    assert response.headers["cache-control"] == "no-store"


def test_pages_use_the_export_shape_and_head_works(front):
    response = front.get("/experts/onboarding/phone")
    assert response.status_code == 200 and "PHONE" in response.text
    head = front.head("/experts/onboarding/phone")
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
    # The directory exists but has no onboarding.html or onboarding/index.html.
    response = front.get("/experts/onboarding")
    assert response.status_code == 404


def test_an_experts_public_page_is_the_one_exported_page_for_every_id(front):
    # /experts/p/<id> (owner, 2026-12-17): p.html reads the id from the address.
    response = front.get("/experts/p/0b6f5a8e-1d2c-4f3a-9a7e-3c1d2b4a5f60")
    assert response.status_code == 200 and "PUBLIC" in response.text
    assert front.get("/experts/p/abc/def").status_code == 404
    assert front.get("/experts/p/x.js").status_code == 404
