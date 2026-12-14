"""The agent's criticality client against the real criticality engine, which
now runs inside wi-super-root (wi_super_root/criticality; Jev faked): the
client builds the request and reads the answer as JSON, so this keeps the two
in step."""
from types import SimpleNamespace

import pytest

from wi_super_root.agent.answers.criticality import client as criticality_client
from wi_super_root.agent.answers.criticality import context as criticality_context
from wi_super_root.criticality import local
from wi_super_root.criticality.breaker import CircuitBreaker
from wi_super_root.criticality.bundle import load_bundle
from wi_super_root.criticality.contract import (
    MAX_ABOUT_USER_CHARS,
    MAX_CONTEXT_CHARS,
    MAX_CONTEXT_MESSAGES,
    MAX_CONVERSATION_CHARS,
    MAX_CONVERSATION_MESSAGES,
    MAX_PROMPT_CHARS,
    MAX_SUMMARY_CHARS,
)
from wi_super_root.criticality.engine import Engine
from wi_super_root.criticality.providers import ProviderError
from wi_super_root.criticality.providers.fake import FakeProvider


def _connect(monkeypatch, provider):
    """The check configured in-process (as with JEV_API_KEY set), Jev faked."""
    engine = Engine(load_bundle("criticality/v1.1"), provider, CircuitBreaker(5, 60), 2.0)
    monkeypatch.setattr(local, "_engine", engine)
    monkeypatch.setattr(local, "configured", lambda: True)
    config = SimpleNamespace(url="", timeout_ms=2000)
    monkeypatch.setattr(criticality_client, "get_settings", lambda: SimpleNamespace(criticality=config))


def test_both_sides_agree_on_the_limits():
    assert (criticality_context.MAX_PROMPT_CHARS, criticality_context.MAX_CONTEXT_CHARS,
            criticality_context.MAX_CONTEXT_MESSAGES) == (MAX_PROMPT_CHARS, MAX_CONTEXT_CHARS, MAX_CONTEXT_MESSAGES)
    assert (criticality_context.MAX_CONVERSATION_MESSAGES, criticality_context.MAX_CONVERSATION_CHARS,
            criticality_context.MAX_SUMMARY_CHARS, criticality_context.MAX_ABOUT_USER_CHARS) == (
        MAX_CONVERSATION_MESSAGES, MAX_CONVERSATION_CHARS, MAX_SUMMARY_CHARS, MAX_ABOUT_USER_CHARS)


async def test_the_agents_full_window_is_accepted_at_its_limits(monkeypatch):
    provider = FakeProvider(0.7)
    _connect(monkeypatch, provider)
    conversation = [("user" if i % 2 == 0 else "wi", "z" * MAX_CONVERSATION_CHARS) for i in range(MAX_CONVERSATION_MESSAGES)]
    verdict = await criticality_client.classify(
        "x" * MAX_PROMPT_CHARS, ["y" * MAX_CONTEXT_CHARS] * MAX_CONTEXT_MESSAGES, conversation=conversation,
        summary="s" * MAX_SUMMARY_CHARS, about_user="a" * MAX_ABOUT_USER_CHARS,
    )
    assert verdict.status == "ok" and len(provider.calls) == 1


@pytest.mark.parametrize(("probability", "band", "suppresses"), [
    (0.05, "non_critical", True), (0.7, "uncertain", False), (0.95, "critical", False),
])
async def test_a_verdict_comes_back_whole(monkeypatch, probability, band, suppresses):
    provider = FakeProvider(probability)
    _connect(monkeypatch, provider)
    verdict = await criticality_client.classify("x" * MAX_PROMPT_CHARS, ["y" * MAX_CONTEXT_CHARS] * MAX_CONTEXT_MESSAGES)
    assert (verdict.status, verdict.band, verdict.score, verdict.suppresses) == ("ok", band, probability, suppresses)
    assert verdict.config_version == "criticality/v1.1" and len(provider.calls) == 1


async def test_a_provider_failure_crosses_as_unknown(monkeypatch):
    _connect(monkeypatch, FakeProvider(error=ProviderError("down")))
    verdict = await criticality_client.classify("hi", [])
    assert (verdict.status, verdict.band) == ("provider_error", "unknown")


async def test_a_request_outside_the_contract_is_unavailable_and_jev_is_not_asked(monkeypatch):
    provider = FakeProvider()
    _connect(monkeypatch, provider)
    assert (await criticality_client.classify("x" * (MAX_PROMPT_CHARS + 1), [])).status == "unavailable"
    assert provider.calls == []
