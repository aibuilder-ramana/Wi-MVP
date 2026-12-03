"""atranscribe(): speech to text through the gateway, with the real OpenAI
SDK against a fake API (only the network is fake): the request it builds,
the budget check, the tokens recorded, and the guards."""
import json
import uuid

import openai
import pytest

from llm_gateway import budget
from llm_gateway.clients import TranscriptionUnavailable, atranscribe, llm_client
from llm_gateway.clients.llm_client import DisallowedLLMEndpoint
from llm_gateway.tests.test_provider_http import FakeAPI, _sdk_httpx
from llm_gateway.usage import Feature, LLMUsage

USAGE = LLMUsage(Feature.INTERNAL_SCRIPT, uuid.UUID("33333333-3333-3333-3333-333333333333"))


@pytest.fixture
def api(monkeypatch):
    recorded = {"checks": 0, "usage": []}

    def check():
        recorded["checks"] += 1

    monkeypatch.setattr(budget, "ensure_within_budget", check)
    monkeypatch.setattr(budget, "record_usage",
                        lambda model, i, o=0, *, usage: recorded["usage"].append((model, i, o, usage)))
    mod = _sdk_httpx(openai)

    def respond(request):
        body = {"text": "  I treat dogs and cats.  ",
                "usage": {"type": "tokens", "input_tokens": 83, "output_tokens": 31, "total_tokens": 114}}
        return mod.Response(200, content=json.dumps(body).encode(), headers={"content-type": "application/json"})

    fake = FakeAPI(respond, mod)
    sdk = openai.AsyncOpenAI(api_key="sk-test", max_retries=0,
                             http_client=mod.AsyncClient(transport=mod.MockTransport(fake.handler)))
    monkeypatch.setattr(llm_client, "_sdk", lambda provider, key, base, *, sync: sdk)
    fake.recorded = recorded
    return fake


async def test_audio_is_sent_as_multipart_and_its_tokens_are_recorded(api):
    text = await atranscribe(b"\x1aE\xdf\xa3fake-webm", "voice.webm", "audio/webm",
                             provider="openai", model="gpt-4o-mini-transcribe", api_key="sk-test", usage=USAGE)
    assert text == "I treat dogs and cats."
    [request] = api.requests
    assert request.url.path.endswith("/audio/transcriptions")
    assert request.headers["content-type"].startswith("multipart/form-data")
    assert b"gpt-4o-mini-transcribe" in request.content and b"fake-webm" in request.content
    assert api.recorded["checks"] == 1
    assert api.recorded["usage"] == [("gpt-4o-mini-transcribe", 83, 31, USAGE)]


async def test_only_openai_transcribes(api):
    with pytest.raises(TranscriptionUnavailable):
        await atranscribe(b"x", "v.webm", "audio/webm", provider="anthropic", model="m", api_key="k", usage=USAGE)
    assert api.requests == []


async def test_audio_only_goes_to_an_approved_endpoint(api, monkeypatch):
    monkeypatch.delenv("LLM_ALLOWED_BASE_URLS", raising=False)
    with pytest.raises(DisallowedLLMEndpoint):
        await atranscribe(b"x", "v.webm", "audio/webm", provider="openai", model="m", api_key="k",
                          base_url="https://somewhere.example", usage=USAGE)
    assert api.requests == []
