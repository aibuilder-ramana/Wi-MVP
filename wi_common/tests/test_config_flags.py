"""Per-phone feature gates and small config properties (wi_common/config).

Every allowlist matches on the national number (last 10 digits), because an
inbound WhatsApp number carries its country code ("918307952536") while a
hand-typed allowlist entry often does not - the bug each of these once had.
Configs are built with _env_file=None so a local .env can't change results.
"""
import pytest
from pydantic import ValidationError

from wi_common.config import EncryptionConfig, FeatureFlags, LLMConfig

INBOUND = "918307952536"        # what Meta sends
TYPED = "8307952536"            # what someone types into the allowlist
OTHER = "+14155550123"


def _flags(**kwargs) -> FeatureFlags:
    return FeatureFlags(_env_file=None, **kwargs)


# ------------------------------------------- open-when-empty allowlists

@pytest.mark.parametrize("enabled_field,allowlist_field,method", [
    ("personfinder_enabled", "personfinder_phone_allowlist", "personfinder_enabled_for"),
    ("swiggy_connectors_enabled", "swiggy_phone_allowlist", "swiggy_enabled_for"),
    ("langgraph_agent_enabled", "langgraph_agent_phone_allowlist", "agent_enabled_for"),
    ("whatsapp_onboarding_enabled", "whatsapp_onboarding_phone_allowlist", "whatsapp_onboarding_enabled_for"),
])
class TestOpenAllowlists:
    def test_off_means_nobody(self, enabled_field, allowlist_field, method):
        flags = _flags(**{enabled_field: False, allowlist_field: TYPED})
        assert getattr(flags, method)(INBOUND) is False

    def test_on_with_an_empty_allowlist_means_everyone(self, enabled_field, allowlist_field, method):
        flags = _flags(**{enabled_field: True, allowlist_field: ""})
        assert getattr(flags, method)(OTHER) is True

    def test_on_with_an_allowlist_matches_by_national_number(self, enabled_field, allowlist_field, method):
        flags = _flags(**{enabled_field: True, allowlist_field: f" +1 415 555 9999 , {TYPED} ,"})
        check = getattr(flags, method)
        assert check(INBOUND) is True
        assert check(f"+{INBOUND}") is True
        assert check(OTHER) is False


# ------------------------------------------------------------------ nudges

def test_nudges_need_plumbing_and_the_feature_switch():
    assert _flags(nudges_plumbing_enabled=False, nudges_enabled=True, nudges_allowlist=TYPED).nudges_enabled_for(INBOUND) is False
    assert _flags(nudges_plumbing_enabled=True, nudges_enabled=False, nudges_allowlist=TYPED).nudges_enabled_for(INBOUND) is False
    assert _flags(nudges_plumbing_enabled=True, nudges_enabled=True, nudges_allowlist=TYPED).nudges_enabled_for(INBOUND) is True


def test_an_empty_nudges_allowlist_means_nobody():
    flags = _flags(nudges_plumbing_enabled=True, nudges_enabled=True, nudges_allowlist="")
    assert flags.nudges_enabled_for(INBOUND) is False


def test_a_star_nudges_allowlist_means_everyone_with_a_number():
    flags = _flags(nudges_plumbing_enabled=True, nudges_enabled=True, nudges_allowlist="*")
    assert flags.nudges_enabled_for(OTHER) is True
    assert flags.nudges_enabled_for("") is False
    assert flags.nudges_enabled_for(None) is False


def test_nudges_allowlist_rejects_unlisted_numbers():
    flags = _flags(nudges_plumbing_enabled=True, nudges_enabled=True, nudges_allowlist=f"{TYPED}, 9999999999")
    assert flags.nudges_enabled_for(OTHER) is False


@pytest.mark.parametrize("switch,method", [
    ("nudges_deadlines_enabled", "nudges_deadlines_enabled_for"),
    ("nudges_commitments_enabled", "nudges_commitments_enabled_for"),
])
def test_deadline_and_commitment_gates(switch, method):
    on = _flags(nudges_plumbing_enabled=True, nudges_allowlist=TYPED, **{switch: True})
    assert getattr(on, method)(INBOUND) is True
    assert getattr(on, method)(OTHER) is False
    assert getattr(on, method)("") is False
    assert getattr(_flags(nudges_plumbing_enabled=False, nudges_allowlist=TYPED, **{switch: True}), method)(INBOUND) is False
    assert getattr(_flags(nudges_plumbing_enabled=True, nudges_allowlist=TYPED, **{switch: False}), method)(INBOUND) is False
    # Empty allowlist: nobody, even with every switch on.
    assert getattr(_flags(nudges_plumbing_enabled=True, nudges_allowlist="", **{switch: True}), method)(INBOUND) is False


# -------------------------------------------------------------------- demo

def test_demo_phone_allowlist_is_closed_by_default():
    assert _flags().is_demo_phone(INBOUND) is False


def test_demo_phone_matches_by_national_number():
    flags = _flags(DEMO_PHONE_ALLOWLIST=f"{TYPED},")
    assert flags.is_demo_phone(INBOUND) is True
    assert flags.is_demo_phone(OTHER) is False
    assert flags.is_demo_phone(None) is False
    assert flags.is_demo_phone("") is False


# ----------------------------------------------------------- other config

def test_llm_api_key_follows_the_provider():
    anthropic = LLMConfig(_env_file=None, LLM_PROVIDER="anthropic", ANTHROPIC_API_KEY="a-key", OPENAI_API_KEY="o-key")
    openai = LLMConfig(_env_file=None, LLM_PROVIDER="openai", ANTHROPIC_API_KEY="a-key", OPENAI_API_KEY="o-key")
    assert anthropic.api_key == "a-key"
    assert openai.api_key == "o-key"
    assert anthropic.embedding_api_key == "o-key"  # embeddings are always OpenAI


def test_encryption_keys_split_for_rotation():
    first, second = "a" * 44, "b" * 32
    config = EncryptionConfig(_env_file=None, key=f"{first}, {second}")
    assert config.keys == [first, second]


@pytest.mark.parametrize("bad", ["short", "a" * 44 + ",tooshort", "a" * 33])
def test_malformed_encryption_keys_are_refused(bad):
    with pytest.raises(ValidationError, match="32 bytes or 44 chars"):
        EncryptionConfig(_env_file=None, key=bad)
