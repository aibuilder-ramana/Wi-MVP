"""FeatureFlags' email-tools additions - defaults safe-off, and the
allowlist parses/normalizes without needing an "allow all" shorthand.
"""
from wi_data_access.config import FeatureFlags


def test_email_tools_default_off(monkeypatch):
    monkeypatch.delenv("FEATURE_EMAIL_TOOLS_SHADOW_ENABLED", raising=False)
    monkeypatch.delenv("FEATURE_EMAIL_TOOLS_ENABLED", raising=False)
    flags = FeatureFlags()
    assert flags.email_tools_shadow_enabled is False
    assert flags.email_tools_enabled is False


def test_email_tools_allowlist_empty_means_nobody(monkeypatch):
    monkeypatch.delenv("FEATURE_EMAIL_TOOLS_ALLOWLIST", raising=False)
    flags = FeatureFlags()
    assert flags.email_tools_allowed_phones == frozenset()


def test_email_tools_allowlist_parses_and_strips_whitespace(monkeypatch):
    monkeypatch.setenv("FEATURE_EMAIL_TOOLS_ALLOWLIST", "+15551234567, +15557654321 ,")
    flags = FeatureFlags()
    assert flags.email_tools_allowed_phones == frozenset({"+15551234567", "+15557654321"})


def test_email_tools_can_be_enabled_via_env(monkeypatch):
    monkeypatch.setenv("FEATURE_EMAIL_TOOLS_SHADOW_ENABLED", "true")
    monkeypatch.setenv("FEATURE_EMAIL_TOOLS_ENABLED", "true")
    flags = FeatureFlags()
    assert flags.email_tools_shadow_enabled is True
    assert flags.email_tools_enabled is True
