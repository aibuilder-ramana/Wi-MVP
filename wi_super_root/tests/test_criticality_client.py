"""criticality/client.py: only a well-formed "ok" answer says anything;
everything else is an unknown verdict, never an exception."""
import asyncio
import json
from functools import partial
from types import SimpleNamespace

import httpx
import pytest

from wi_super_root.agent.answers.criticality import client

OK = {"status": "ok", "band": "non_critical", "score": 0.1, "config_version": "criticality/v1.1"}


@pytest.fixture
def service(monkeypatch):
    """The service as a function of the request; `config` is the agent's setting."""
    state = SimpleNamespace(
        config=SimpleNamespace(url="http://criticality.internal:8000/", timeout_ms=200),
        requests=[], answer=lambda request: httpx.Response(200, json=OK),
    )

    async def handle(request):
        state.requests.append(request)
        result = state.answer(request)
        return await result if asyncio.iscoroutine(result) else result

    monkeypatch.setattr(client, "_client", None)      # a fresh shared client, on this test's loop
    monkeypatch.setattr(client, "get_settings", lambda: SimpleNamespace(criticality=state.config))
    monkeypatch.setattr(client, "service_headers", lambda: {"X-Service-Token": "t"})
    monkeypatch.setattr(client.httpx, "AsyncClient", partial(httpx.AsyncClient, transport=httpx.MockTransport(handle)))
    return state


async def test_an_ok_answer(service):
    verdict = await client.classify("hi", ["earlier"])
    assert (verdict.status, verdict.band, verdict.score) == ("ok", "non_critical", 0.1)
    assert verdict.suppresses and verdict.config_version == "criticality/v1.1"
    request, = service.requests
    assert str(request.url) == "http://criticality.internal:8000/v1/classify"
    assert request.headers["x-service-token"] == "t"
    body = json.loads(request.content)
    assert body == {
        "request_id": verdict.request_id, "classifier": "criticality", "prompt": "hi",
        "context": [{"role": "user", "text": "earlier"}], "conversation": [], "summary": "", "about_user": "",
    }


async def test_the_agents_window_and_about_the_user_are_sent(service):
    await client.classify("is 39 high?", [], conversation=[("user", "my son is warm"), ("wi", "Did you take his temperature?")],
                          summary="- planning a trip", about_user="Son is 18 months old.")
    body = json.loads(service.requests[0].content)
    assert body["conversation"] == [{"role": "user", "text": "my son is warm"}, {"role": "wi", "text": "Did you take his temperature?"}]
    assert (body["summary"], body["about_user"]) == ("- planning a trip", "Son is 18 months old.")


@pytest.mark.parametrize("band", ["uncertain", "critical"])
async def test_only_non_critical_suppresses(service, band):
    service.answer = lambda r: httpx.Response(200, json={**OK, "band": band, "score": 0.9})
    assert not (await client.classify("hi", [])).suppresses


async def test_without_a_url_nothing_is_called(service):
    service.config.url = "  "
    verdict = await client.classify("hi", [])
    assert (verdict.status, verdict.band) == ("unconfigured", "unknown") and service.requests == []


@pytest.mark.parametrize("status", ["timeout", "provider_error", "invalid_output", "breaker_open"])
async def test_the_services_failures_are_unknown_even_if_a_band_is_sent(service, status):
    service.answer = lambda r: httpx.Response(200, json={**OK, "status": status})
    verdict = await client.classify("hi", [])
    assert (verdict.status, verdict.band, verdict.score, verdict.suppresses) == (status, "unknown", None, False)


@pytest.mark.parametrize("response", [
    httpx.Response(500), httpx.Response(401), httpx.Response(200, content=b"junk"), httpx.Response(200, json=[1]),
    httpx.Response(200, json={}), httpx.Response(200, json={**OK, "status": "surprise"}),
    httpx.Response(200, json={**OK, "band": "unknown"}), httpx.Response(200, json={**OK, "score": None}),
    httpx.Response(200, json={**OK, "score": True}), httpx.Response(200, json={**OK, "score": 3}),
])
async def test_a_bad_response_is_unavailable(service, response):
    service.answer = lambda r: response
    verdict = await client.classify("hi", [])
    assert (verdict.status, verdict.band, verdict.suppresses) == ("unavailable", "unknown", False)


async def test_a_slow_service_times_out(service):
    async def slow():
        await asyncio.sleep(5)

    service.config.timeout_ms = 50
    service.answer = lambda r: slow()
    assert (await client.classify("hi", [])).status == "timeout"


async def test_an_unreachable_service(service):
    def down(request):
        raise httpx.ConnectError("refused", request=request)

    service.answer = down
    assert (await client.classify("hi", [])).status == "unavailable"


async def test_one_client_is_shared_and_closed_at_shutdown(service):
    await client.classify("one", [])
    shared = client._client
    await client.classify("two", [])
    assert client._client is shared and len(service.requests) == 2
    await client.aclose()
    assert shared.is_closed and client._client is None
    await client.aclose()                                   # nothing to close is fine
    assert (await client.classify("three", [])).status == "ok"


async def test_a_closed_client_is_replaced(service):
    await client.classify("one", [])
    await client._client.aclose()
    assert (await client.classify("two", [])).status == "ok"


async def test_failures_do_not_log_the_message(service, caplog):
    def down(request):
        raise RuntimeError(request.content.decode())

    service.answer = down
    await client.classify("zebra-diagnosis", [])
    assert not any("zebra" in str(record.__dict__) or record.exc_info for record in caplog.records)


async def test_with_the_jev_key_here_the_check_runs_in_process_and_the_old_service_is_not_called(service, monkeypatch):
    """The switch-over (wi_super_root/criticality/local.py): JEV_API_KEY on
    wi-super-root wins over CRITICALITY_URL."""
    seen = []

    async def in_process(payload):
        seen.append(payload)
        return {**OK, "request_id": payload["request_id"], "band": "critical", "score": 0.97}

    monkeypatch.setattr(client.local, "configured", lambda: True)
    monkeypatch.setattr(client.local, "classify", in_process)
    verdict = await client.classify("hi", [])
    assert (verdict.status, verdict.band, verdict.score) == ("ok", "critical", 0.97)
    assert service.requests == [] and seen[0]["prompt"] == "hi"


async def test_in_process_needs_no_url(service, monkeypatch):
    service.config.url = ""

    async def in_process(payload):
        return {**OK, "request_id": payload["request_id"]}

    monkeypatch.setattr(client.local, "configured", lambda: True)
    monkeypatch.setattr(client.local, "classify", in_process)
    assert (await client.classify("hi", [])).status == "ok"


async def test_an_in_process_failure_is_unavailable_never_an_exception(service, monkeypatch):
    async def broken(payload):
        raise RuntimeError("bundle problem")

    monkeypatch.setattr(client.local, "configured", lambda: True)
    monkeypatch.setattr(client.local, "classify", broken)
    assert (await client.classify("hi", [])).status == "unavailable"
