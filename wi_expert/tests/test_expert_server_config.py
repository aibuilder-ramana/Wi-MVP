"""EXPERT_SIGNING_KEY (plan-expert-server, S03): the one secret wi-expert has
of its own. It signs the expert's Google state and the twin's challenge
tokens; SESSION_SECRET_KEY, which signs the web's session cookies, is never
given to wi-expert."""
import base64
import os
import subprocess
import sys
import uuid
from pathlib import Path

import jwt
import pytest

from wi_common.config import get_settings as common_settings
from wi_expert.config import DEV_PLACEHOLDER_SIGNING_KEY, AppConfig, Settings, SigningConfig, get_settings
from wi_expert.expert_onboarding import google
from wi_expert.twin_training import tokens


def test_the_signing_key_has_a_dev_default_and_is_read_from_its_own_variable(monkeypatch):
    monkeypatch.delenv("EXPERT_SIGNING_KEY", raising=False)
    assert SigningConfig().key == DEV_PLACEHOLDER_SIGNING_KEY
    monkeypatch.setenv("EXPERT_SIGNING_KEY", "k" * 40)
    assert SigningConfig().key == "k" * 40
    monkeypatch.setenv("SESSION_SECRET_KEY", "s" * 40)         # not it
    monkeypatch.delenv("EXPERT_SIGNING_KEY")
    assert SigningConfig().key == DEV_PLACEHOLDER_SIGNING_KEY


def test_the_onboarding_v2_flag_is_off_by_default_and_read_from_its_variable(monkeypatch):
    monkeypatch.delenv("EXPERT_ONBOARDING_V2_ENABLED", raising=False)
    assert AppConfig(_env_file=None).expert_onboarding_v2_enabled is False
    monkeypatch.setenv("EXPERT_ONBOARDING_V2_ENABLED", "true")
    assert AppConfig(_env_file=None).expert_onboarding_v2_enabled is True


def test_production_refuses_to_start_with_the_placeholder_key(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("EXPERT_SIGNING_KEY", raising=False)
    with pytest.raises(RuntimeError, match="EXPERT_SIGNING_KEY"):
        Settings(_env_file=None, app=AppConfig(_env_file=None), signing=SigningConfig())
    monkeypatch.setenv("EXPERT_SIGNING_KEY", "a-real-secret-" + "x" * 30)
    assert Settings(_env_file=None, app=AppConfig(_env_file=None), signing=SigningConfig()).signing.key.startswith("a-real")


def test_the_google_state_is_signed_with_the_signing_key_only(monkeypatch):
    monkeypatch.setattr(get_settings().signing, "key", "signing-" + "k" * 30)
    monkeypatch.setattr(common_settings().session, "secret_key", "the-web-session-" + "s" * 30)
    state = google._issue_state(uuid.uuid4(), uuid.uuid4(), None)
    assert google._read_state(state) is not None
    assert jwt.decode(state, get_settings().signing.key, algorithms=["HS256"], audience=google.STATE_AUDIENCE)
    # A state signed with the session secret (what the web used to do) is refused.
    forged = jwt.encode(jwt.decode(state, get_settings().signing.key, algorithms=["HS256"], audience=google.STATE_AUDIENCE),
                        common_settings().session.secret_key, algorithm="HS256")
    assert google._read_state(forged) is None


def test_the_challenge_token_is_signed_with_the_signing_key_only(monkeypatch):
    monkeypatch.setattr(get_settings().signing, "key", "signing-" + "k" * 30)
    monkeypatch.setattr(common_settings().session, "secret_key", "the-web-session-" + "s" * 30)
    expert_id = uuid.uuid4()
    token = tokens.sign(expert_id, "question?", "answer", "grounding", [])
    assert tokens.read(token, expert_id) is not None
    claims = jwt.decode(token, get_settings().signing.key, algorithms=["HS256"])
    forged = jwt.encode(claims, common_settings().session.secret_key, algorithm="HS256")
    assert tokens.read(forged, expert_id) is None


def _import_the_app(**extra: str) -> subprocess.CompletedProcess[str]:
    """Imports wi_expert.main in a fresh interpreter, as a production start would."""
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(Path(__file__).resolve().parents[2]), "APP_ENV": "production",
           "ENCRYPTION_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode(), "INTERNAL_SERVICE_TOKEN": "t" * 24, **extra}
    return subprocess.run([sys.executable, "-c", "import wi_expert.main"], env=env, capture_output=True,  # noqa: S603
                          text=True, timeout=120)


def test_the_service_does_not_start_in_production_without_the_signing_key():
    refused = _import_the_app()
    assert refused.returncode != 0 and "EXPERT_SIGNING_KEY" in refused.stderr
    assert _import_the_app(EXPERT_SIGNING_KEY="a-real-secret-" + "x" * 30).returncode == 0
