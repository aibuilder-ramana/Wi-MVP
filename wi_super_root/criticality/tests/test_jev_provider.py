"""The Jev client against the vendor's documented request and response
(POST /v1/systemone, "noul" questions), with a fake transport."""
import json

import httpx
import pytest

from wi_super_root.criticality.providers import InvalidOutput, JevProvider, ProviderError, ProviderTimeout

BASE_URL = "https://api.typesafe.ai"
QUESTIONS = {"critical": {"type": "noul", "instructions": "Is it?", "criteria": {"true": "yes", "false": "no"}}}
STATE = {"prompt": "hi", "earlier_messages": []}
GOOD = {
    "model": "jev-1.14.0",
    "answers": {"critical": {"type": "noul", "noul": 0.98}},
    "usage": {"input_tokens": 120, "output_tokens": 12},
}


def _provider(handler, key="test-key"):
    return JevProvider(key, BASE_URL, 1.0, transport=httpx.MockTransport(handler))


async def _ask(provider):
    try:
        return await provider.ask("jev-1.14.0", STATE, QUESTIONS)
    finally:
        await provider.aclose()


async def test_the_request_and_answer_match_the_api():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=GOOD)

    answer = await _ask(_provider(handler))
    request, = seen
    assert (request.method, str(request.url)) == ("POST", "https://api.typesafe.ai/v1/systemone")
    assert request.headers["authorization"] == "Bearer test-key"
    assert json.loads(request.content) == {"model": "jev-1.14.0", "state": STATE, "questions": QUESTIONS}
    assert (answer.signals, answer.model, answer.input_tokens) == ({"critical": 0.98}, "jev-1.14.0", 120)


@pytest.mark.parametrize("probability", [0, 1])
async def test_the_ends_of_the_range_are_valid(probability):
    body = {**GOOD, "answers": {"critical": {"type": "noul", "noul": probability}}, "usage": None}
    answer = await _ask(_provider(lambda r: httpx.Response(200, json=body)))
    assert answer.signals == {"critical": float(probability)} and answer.input_tokens == 0


@pytest.mark.parametrize("content", [
    b"not json",
    b"[]",
    b"{}",
    b'{"answers": []}',
    b'{"answers": {}}',
    b'{"answers": {"other": {"type": "noul", "noul": 0.5}}}',
    b'{"answers": {"critical": {"type": "choice", "choice": "a"}}}',
    b'{"answers": {"critical": {"type": "noul"}}}',
    b'{"answers": {"critical": {"type": "noul", "noul": "0.5"}}}',
    b'{"answers": {"critical": {"type": "noul", "noul": true}}}',
    b'{"answers": {"critical": {"type": "noul", "noul": 1.2}}}',
    b'{"answers": {"critical": {"type": "noul", "noul": -0.1}}}',
    b'{"answers": {"critical": {"type": "noul", "noul": NaN}}}',
])
async def test_anything_but_the_asked_for_probability_is_invalid(content):
    with pytest.raises(InvalidOutput):
        await _ask(_provider(lambda r: httpx.Response(200, content=content)))


@pytest.mark.parametrize(("status", "retryable"), [
    (400, False), (401, False), (422, False), (429, True), (500, True), (529, True), (302, False),
])
async def test_http_errors_say_whether_a_retry_could_help_and_never_repeat_the_body(status, retryable):
    with pytest.raises(ProviderError) as raised:
        await _ask(_provider(lambda r: httpx.Response(status, text="echo of the user's words")))
    assert raised.value.retryable is retryable
    assert str(status) in str(raised.value) and "echo" not in str(raised.value)


async def test_timeouts_and_connection_errors():
    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    def down(request):
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(ProviderTimeout):
        await _ask(_provider(slow))
    with pytest.raises(ProviderError, match="unreachable"):
        await _ask(_provider(down))


async def test_without_a_key_nothing_is_sent():
    def never(request):
        raise AssertionError("no request expected")

    with pytest.raises(ProviderError, match="JEV_API_KEY"):
        await _ask(_provider(never, key=""))


@pytest.mark.parametrize("url", [
    "http://api.typesafe.ai", "https://thejevai.com", "https://api.typesafe.ai.evil.com",
    "https://api.typesafe.ai@evil.com", "https://evil.com/api.typesafe.ai", "",
])
def test_user_text_only_goes_to_the_vendors_own_host(url):
    with pytest.raises(ValueError, match="JEV_BASE_URL"):
        JevProvider("k", url, 1.0)
