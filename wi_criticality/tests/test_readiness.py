"""/ready: set up, and has actually classified something. /health stays a plain
liveness check."""
import asyncio
import logging

import pytest
from fastapi.testclient import TestClient

from llm_gateway.telemetry import testing
from wi_criticality.breaker import CircuitBreaker
from wi_criticality.bundle import load_bundle
from wi_criticality.config import Settings
from wi_criticality.engine import Engine
from wi_criticality.main import create_app
from wi_criticality.providers import ProviderError
from wi_criticality.providers.fake import FakeProvider
from wi_criticality.readiness import SelfCheck


def _engine(provider, breaker=None):
    return Engine(load_bundle("criticality/v1.1"), provider, breaker or CircuitBreaker(1, 60), 1.0)


def _settings(**values):
    return Settings(_env_file=None, **values)


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", "t")
    monkeypatch.delenv("JEV_API_KEY", raising=False)


def _wait_for(client, status):
    for _ in range(200):
        response = client.get("/ready")
        if response.status_code == status and response.json()["checks"]["classification"] != "pending":
            return response.json()
        asyncio.run(asyncio.sleep(0.01))
    raise AssertionError(client.get("/ready").json())


def test_ready_once_a_classification_has_worked():
    provider = FakeProvider(0.1)
    with TestClient(create_app(_settings(JEV_API_KEY="k"), provider)) as client:
        body = _wait_for(client, 200)
    assert body == {
        "ready": True, "config_version": "criticality/v1.1",
        "checks": {"api_key": True, "service_token": True, "classification": "ok"},
    }
    assert [state["prompt"] for _, state, _ in provider.calls] == ["Self-check: what is two plus two?"]


def test_not_ready_while_the_check_is_pending_but_still_alive():
    with TestClient(create_app(_settings(JEV_API_KEY="k"), FakeProvider(), self_check=False)) as client:
        assert client.get("/health").status_code == 200
        response = client.get("/ready")
    assert response.status_code == 503 and response.json()["checks"]["classification"] == "pending"


def test_a_refused_key_is_not_ready():
    provider = FakeProvider(error=ProviderError("Jev returned HTTP 401"))
    with TestClient(create_app(_settings(JEV_API_KEY="bad"), provider)) as client:
        body = _wait_for(client, 503)
        assert client.get("/health").status_code == 200
    assert body["ready"] is False and body["checks"]["classification"] == "provider_error"


def test_no_key_is_not_ready():
    with TestClient(create_app(_settings())) as client:
        body = _wait_for(client, 503)
    assert body["checks"]["api_key"] is False and body["ready"] is False


def test_no_service_token_is_not_ready(monkeypatch):
    monkeypatch.delenv("INTERNAL_SERVICE_TOKEN")
    with TestClient(create_app(_settings(JEV_API_KEY="k"), FakeProvider())) as client:
        body = _wait_for(client, 503)
    assert body["checks"] == {"api_key": True, "service_token": False, "classification": "ok"}


async def test_it_retries_until_it_works_and_reports_one_error(caplog):
    class Recovers(FakeProvider):
        async def ask(self, model, state, questions):
            if len(self.calls) == 7:
                self.error = None
            return await super().ask(model, state, questions)

    check = SelfCheck(_engine(Recovers(error=ProviderError("down"))), True, first_delay=0, max_delay=0)
    with caplog.at_level(logging.INFO, logger="wi_criticality.readiness"):
        await asyncio.wait_for(check.run(), 2)
    assert check.result == "ok"
    levels = [r.levelno for r in caplog.records if r.name == "wi_criticality.readiness"]
    assert levels.count(logging.ERROR) == 1 and levels.count(logging.WARNING) == 6


async def test_a_crashing_check_is_retried(monkeypatch):
    engine = _engine(FakeProvider())
    results = iter([RuntimeError("bug"), "ok"])

    async def self_check():
        result = next(results)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(engine, "self_check", self_check)
    check = SelfCheck(engine, True, first_delay=0)
    await asyncio.wait_for(check.run(), 2)
    assert check.result == "ok"


async def test_the_self_check_is_not_a_request_and_leaves_the_breaker_alone():
    testing.start_metrics()
    before = testing.metric_value("wi.criticality.requests")
    breaker = CircuitBreaker(1, 60)
    engine = _engine(FakeProvider(error=ProviderError("down")), breaker)
    assert await engine.self_check() == "provider_error"
    assert not breaker.is_open and testing.metric_value("wi.criticality.requests") == before
