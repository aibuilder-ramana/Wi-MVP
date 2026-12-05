"""The HTTP API: auth, limits, health, and starting up."""
import uuid

import pytest
from fastapi.testclient import TestClient

from wi_criticality.config import Settings
from wi_criticality.main import create_app
from wi_criticality.providers.fake import FakeProvider

TOKEN = "test-service-token"  # noqa: S105 - a made-up value


@pytest.fixture
def provider():
    return FakeProvider(0.9)


@pytest.fixture
def client(provider, monkeypatch):
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", TOKEN)
    with TestClient(create_app(Settings(_env_file=None), provider, self_check=False)) as running:
        yield running


def _body(**changes):
    return {"request_id": str(uuid.uuid4()), "prompt": "my dog will not eat", **changes}


def _post(client, body, token=TOKEN):
    return client.post("/v1/classify", json=body, headers={"X-Service-Token": token} if token else {})


def test_health_names_the_service_and_bundle(client):
    body = client.get("/health").json()
    assert (body["status"], body["service"], body["config_version"]) == ("healthy", "wi-criticality", "criticality/v1.1")
    assert body["commit"]


def test_classify(client):
    response = _post(client, _body(context=[{"role": "user", "text": "He is nine"}]))
    assert response.status_code == 200
    body = response.json()
    assert (body["status"], body["band"], body["score"]) == ("ok", "critical", 0.9)


@pytest.mark.parametrize("token", [None, "wrong"])
def test_classify_needs_the_service_token(client, provider, token):
    assert _post(client, _body(), token).status_code == 401
    assert provider.calls == []


def test_with_no_token_configured_everything_is_refused(client, monkeypatch):
    monkeypatch.delenv("INTERNAL_SERVICE_TOKEN")
    assert _post(client, _body()).status_code == 401


@pytest.mark.parametrize("changes", [
    {"prompt": ""},
    {"prompt": "private-words" * 200},
    {"context": [{"role": "user", "text": "private-words"}] * 3},
    {"context": [{"role": "user", "text": "private-words" * 50}]},
    {"context": [{"role": "assistant", "text": "private-words"}]},
    {"classifier": "other"},
    {"request_id": "private-words"},
    {"user_id": "private-words"},
])
def test_bad_requests_are_refused_without_repeating_the_values(client, provider, changes):
    response = _post(client, _body(**changes))
    assert response.status_code == 422
    assert "private-words" not in response.text and provider.calls == []


def test_the_limits_themselves_are_accepted(client):
    body = _body(prompt="a" * 2000, context=[{"role": "user", "text": "b" * 500}] * 2)
    assert _post(client, body).status_code == 200


def test_without_an_api_key_the_service_runs_and_answers_unknown(monkeypatch):
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", TOKEN)
    monkeypatch.delenv("JEV_API_KEY", raising=False)
    with TestClient(create_app(Settings(_env_file=None))) as client:
        body = _post(client, _body()).json()
    assert (body["status"], body["band"]) == ("provider_error", "unknown")


def test_the_provider_is_closed_on_shutdown(provider):
    with TestClient(create_app(Settings(_env_file=None), provider, self_check=False)):
        assert not provider.closed
    assert provider.closed


@pytest.mark.parametrize("settings", [
    {"CRITICALITY_BUNDLE": "criticality/v0.0"},
    {"JEV_BASE_URL": "https://example.com"},
])
def test_a_bad_release_fails_at_startup(settings):
    with pytest.raises((ValueError, OSError)):
        create_app(Settings(_env_file=None, **settings))


def test_the_agents_window_is_accepted_and_older_callers_still_work(client, provider):
    window = {"conversation": [{"role": "user", "text": "my son is warm"}, {"role": "wi", "text": "Did you check?"}],
              "summary": "- planning a trip", "about_user": "Son is 18 months old."}
    assert _post(client, _body(**window)).status_code == 200
    assert _post(client, _body()).status_code == 200                       # without the new fields


@pytest.mark.parametrize("changes", [
    {"conversation": [{"role": "assistant", "text": "x"}]},                # only "user" or "wi"
    {"conversation": [{"role": "user", "text": "x" * 601}]},
    {"conversation": [{"role": "user", "text": "x"}] * 21},
    {"summary": "x" * 1501},
    {"about_user": "x" * 2001},
])
def test_an_oversized_or_unknown_window_is_refused(client, provider, changes):
    assert _post(client, _body(**changes)).status_code == 422 and provider.calls == []
