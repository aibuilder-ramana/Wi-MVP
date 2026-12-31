"""classify(): bands, failures, the breaker, and what gets logged."""
import logging
import uuid

import pytest

from llm_gateway.telemetry import testing
from wi_super_root.criticality.breaker import CircuitBreaker
from wi_super_root.criticality.bundle import load_bundle
from wi_super_root.criticality.contract import ClassifyRequest
from wi_super_root.criticality.engine import Engine
from wi_super_root.criticality.providers import InvalidOutput, ProviderError, ProviderTimeout
from wi_super_root.criticality.providers.base import ProviderAnswer
from wi_super_root.criticality.providers.fake import FakeProvider

BUNDLE = load_bundle("criticality/v1.1")


def _engine(provider, breaker=None, timeout=1.0, key=""):
    return Engine(BUNDLE, provider, breaker or CircuitBreaker(5, 60), timeout, key)


def _request(prompt="my dog will not eat", context=()):
    return ClassifyRequest(
        request_id=uuid.uuid4(), prompt=prompt, context=[{"role": "user", "text": text} for text in context],
    )


@pytest.mark.parametrize(("probability", "band"), [(0.1, "non_critical"), (0.7, "uncertain"), (0.9, "critical")])
async def test_a_good_answer_is_banded(probability, band):
    provider = FakeProvider(probability)
    request = _request(context=["He is nine"])
    response = await _engine(provider).classify(request)
    assert (response.status, response.band, response.score) == ("ok", band, probability)
    assert response.signals == {"critical": probability} and response.request_id == request.request_id
    assert (response.config_version, response.model) == ("criticality/v1.1", "jev-1.14.0")
    model, state, _ = provider.calls[0]
    assert model == "jev-1.14.0" and state["earlier_messages"] == ["He is nine"]


@pytest.mark.parametrize(("provider", "status"), [
    (FakeProvider(error=ProviderTimeout("t")), "timeout"),
    (FakeProvider(delay_seconds=1), "timeout"),
    (FakeProvider(error=ProviderError("429", retryable=True)), "provider_error"),
    (FakeProvider(error=RuntimeError("bug")), "provider_error"),
    (FakeProvider(error=InvalidOutput("junk")), "invalid_output"),
])
async def test_every_failure_is_an_unknown_answer(provider, status):
    response = await _engine(provider, timeout=0.05).classify(_request())
    assert (response.status, response.band, response.score, response.signals) == (status, "unknown", None, {})


async def test_an_answer_missing_the_scored_question_is_invalid():
    class Other(FakeProvider):
        async def ask(self, model, state, questions):
            return ProviderAnswer({"other": 0.5}, model, 1)

    assert (await _engine(Other()).classify(_request())).status == "invalid_output"


async def test_a_bug_before_the_call_still_returns_unknown(monkeypatch):
    def broken(self, prompt, context):
        raise RuntimeError("bug")

    monkeypatch.setattr(type(BUNDLE), "build_request", broken)
    response = await _engine(FakeProvider()).classify(_request())
    assert (response.status, response.band) == ("provider_error", "unknown")


async def test_the_breaker_stops_calls_then_recovers():
    now = [0.0]
    breaker = CircuitBreaker(2, 60, lambda: now[0])
    provider = FakeProvider(error=ProviderError("down"))
    engine = _engine(provider, breaker)
    for _ in range(2):
        await engine.classify(_request())
    skipped = await engine.classify(_request())
    assert (skipped.status, skipped.band) == ("breaker_open", "unknown") and len(provider.calls) == 2
    now[0] = 61
    provider.error = None
    assert (await engine.classify(_request())).status == "ok"
    assert (await engine.classify(_request())).status == "ok" and len(provider.calls) == 4


async def test_metrics_count_status_band_and_tokens():
    testing.start_metrics()
    labels = {"status": "ok", "band": "critical", "config_version": "criticality/v1.1"}
    before = testing.metric_value("wi.criticality.requests", **labels)
    tokens = testing.metric_value("wi.criticality.provider.input_tokens", model="jev-1.14.0")
    await _engine(FakeProvider(0.99)).classify(_request())
    assert testing.metric_value("wi.criticality.requests", **labels) == before + 1
    assert testing.metric_value("wi.criticality.provider.input_tokens", model="jev-1.14.0") == tokens + 100


async def test_logs_never_hold_the_prompt_only_a_keyed_hash(caplog):
    secret = "zebra-diagnosis"
    with caplog.at_level(logging.INFO, logger="wi_criticality"):
        await _engine(FakeProvider(), key="k1").classify(_request(secret, context=["quokka-context"]))
        await _engine(FakeProvider(), key="k2").classify(_request(secret))
        await _engine(FakeProvider(error=RuntimeError("x")), key="").classify(_request(secret))
    logged = [str(record.__dict__) for record in caplog.records]
    assert logged and not any(secret in line or "quokka" in line for line in logged)
    hashes = [record.prompt_hash for record in caplog.records if hasattr(record, "prompt_hash")]
    assert len(hashes) == 2 and hashes[0] != hashes[1]


async def test_budget_refusal_does_not_trip_breaker(monkeypatch):
    from llm_gateway import budget

    breaker = CircuitBreaker(1, 60)
    engine = _engine(FakeProvider(0.2), breaker)

    def refuse():
        raise budget.TaskLimitReached("limited")

    monkeypatch.setattr(budget, "ensure_within_budget", refuse)
    with pytest.raises(budget.TaskLimitReached):
        await engine.classify(_request())
    assert not breaker.is_open
