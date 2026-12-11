"""EXPERT_SIGNING_KEY (plan-expert-server, S03): the one secret wi-expert has
of its own. It signs the expert's Google state and the twin's challenge
tokens; SESSION_SECRET_KEY, which signs the web's session cookies, is never
given to wi-expert."""
import uuid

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
