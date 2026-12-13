"""The public expert Google sign-in config (wi_web_service/auth/expert_signin.py,
D42/V00). It is the one flag source the expert front can read before it has a
session; it carries no personal data and is never cached."""
from fastapi.testclient import TestClient

from wi_web_service import main
from wi_web_service.config import AppConfig, get_settings


def _client() -> TestClient:
    return TestClient(main.app)


def test_the_flag_is_off_by_default_and_read_from_its_variable(monkeypatch):
    monkeypatch.delenv("EXPERT_ONBOARDING_V2_ENABLED", raising=False)
    assert AppConfig(_env_file=None).expert_onboarding_v2_enabled is False
    monkeypatch.setenv("EXPERT_ONBOARDING_V2_ENABLED", "true")
    assert AppConfig(_env_file=None).expert_onboarding_v2_enabled is True


def test_the_public_config_says_v2_is_off(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_onboarding_v2_enabled", False)
    response = _client().get("/auth/expert-google/config")
    assert response.status_code == 200
    assert response.json() == {"onboarding_v2": False, "signin_available": False}
    assert response.headers["cache-control"] == "no-store"


def test_the_public_config_follows_the_flag_and_never_offers_sign_in_in_v00(monkeypatch):
    monkeypatch.setattr(get_settings().app, "expert_onboarding_v2_enabled", True)
    response = _client().get("/auth/expert-google/config")
    assert response.status_code == 200
    assert response.json() == {"onboarding_v2": True, "signin_available": False}
    assert response.headers["cache-control"] == "no-store"
