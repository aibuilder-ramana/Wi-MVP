"""The agent's criticality client against the real wi-criticality app (Jev
faked): the two share only a JSON contract, so this is what keeps them in step."""
from functools import partial
from types import SimpleNamespace

import httpx
import pytest

from wi_criticality.config import Settings
from wi_criticality.contract import MAX_CONTEXT_CHARS, MAX_CONTEXT_MESSAGES, MAX_PROMPT_CHARS
from wi_criticality.main import create_app
from wi_criticality.providers import ProviderError
from wi_criticality.providers.fake import FakeProvider
from wi_super_root.agent.tools.answers.criticality import client as criticality_client
from wi_super_root.agent.tools.answers.criticality import context as criticality_context

TOKEN = "contract-token"  # noqa: S105 - a made-up value


def _connect(monkeypatch, provider, token=TOKEN):
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", TOKEN)
    app = create_app(Settings(_env_file=None), provider)
    config = SimpleNamespace(url="http://wi-criticality", timeout_ms=2000)
    monkeypatch.setattr(criticality_client, "_client", None)      # a fresh shared client, built below
    monkeypatch.setattr(criticality_client, "get_settings", lambda: SimpleNamespace(criticality=config))
    monkeypatch.setattr(criticality_client, "service_headers", lambda: {"X-Service-Token": token})
    monkeypatch.setattr(
        criticality_client.httpx, "AsyncClient", partial(httpx.AsyncClient, transport=httpx.ASGITransport(app=app)),
    )


def test_both_sides_agree_on_the_limits():
    assert (criticality_context.MAX_PROMPT_CHARS, criticality_context.MAX_CONTEXT_CHARS,
            criticality_context.MAX_CONTEXT_MESSAGES) == (MAX_PROMPT_CHARS, MAX_CONTEXT_CHARS, MAX_CONTEXT_MESSAGES)


@pytest.mark.parametrize(("probability", "band", "suppresses"), [
    (0.05, "non_critical", True), (0.7, "uncertain", False), (0.95, "critical", False),
])
async def test_a_verdict_crosses_the_service(monkeypatch, probability, band, suppresses):
    provider = FakeProvider(probability)
    _connect(monkeypatch, provider)
    verdict = await criticality_client.classify("x" * MAX_PROMPT_CHARS, ["y" * MAX_CONTEXT_CHARS] * MAX_CONTEXT_MESSAGES)
    assert (verdict.status, verdict.band, verdict.score, verdict.suppresses) == ("ok", band, probability, suppresses)
    assert verdict.config_version == "criticality/v1.1" and len(provider.calls) == 1


async def test_a_provider_failure_crosses_as_unknown(monkeypatch):
    _connect(monkeypatch, FakeProvider(error=ProviderError("down")))
    verdict = await criticality_client.classify("hi", [])
    assert (verdict.status, verdict.band) == ("provider_error", "unknown")


async def test_a_wrong_token_is_unavailable(monkeypatch):
    provider = FakeProvider()
    _connect(monkeypatch, provider, token="wrong")  # noqa: S106 - a made-up value
    assert (await criticality_client.classify("hi", [])).status == "unavailable"
    assert provider.calls == []
