"""acomplete(): model calls that don't hold a worker thread while the model
answers, through SDK clients built once per process."""
import asyncio
import time
import uuid
from types import SimpleNamespace

import pytest

from llm_gateway.clients import llm_client
from llm_gateway.clients.llm_client import OpenAIChatLLMClient, acomplete, build_client
from llm_gateway.usage import Feature, LLMUsage

USAGE = LLMUsage(Feature.AGENT_REPLY, uuid.uuid4())


class FakeAsyncOpenAI:
    """Stands in for openai.AsyncOpenAI: each call sleeps like a model would."""

    def __init__(self, delay=0.2):
        self.delay, self.calls, self.active, self.peak = delay, [], 0, 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        self.calls.append(kwargs)
        self.active += 1
        self.peak = max(self.peak, self.active)
        await asyncio.sleep(self.delay)
        self.active -= 1
        return SimpleNamespace(
            model="gpt-4o-2024-08-06", usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20),
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
        )


@pytest.fixture
def fake_sdk(monkeypatch):
    fake = FakeAsyncOpenAI()
    recorded = []
    monkeypatch.setattr(llm_client, "_sdk", lambda provider, key, base, *, sync: fake if not sync else None)
    monkeypatch.setattr(llm_client.budget, "ensure_within_budget", lambda: None)
    monkeypatch.setattr(llm_client.budget, "record_usage", lambda model, i, o, *, usage: recorded.append((model, i, o, usage)))
    return SimpleNamespace(sdk=fake, recorded=recorded)


async def test_acomplete_uses_the_async_sdk_and_records_the_cost(fake_sdk):
    client = OpenAIChatLLMClient("gpt-4o", "k", usage=USAGE)
    assert await acomplete(client, "sys", "hi", 50, {"type": "json_object"}, 0.0) == "ok"
    [call] = fake_sdk.sdk.calls
    assert call["model"] == "gpt-4o" and call["max_tokens"] == 50 and call["store"] is False      # ZDR kept
    assert call["response_format"] == {"type": "json_object"} and call["temperature"] == 0.0
    assert call["messages"] == [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}]
    assert fake_sdk.recorded == [("gpt-4o-2024-08-06", 100, 20, USAGE)]


async def test_concurrent_calls_overlap_instead_of_queueing_for_threads(fake_sdk):
    """50 calls of 0.2s each finish in about 0.2s, not 50 x 0.2 / threads."""
    client = OpenAIChatLLMClient("gpt-4o", "k", usage=USAGE)
    started = time.monotonic()
    await asyncio.gather(*(acomplete(client, "s", "p") for _ in range(50)))
    assert time.monotonic() - started < 1.0 and fake_sdk.sdk.peak == 50


async def test_the_concurrency_cap_still_applies(fake_sdk, monkeypatch):
    monkeypatch.setattr(llm_client, "_openai_max_concurrent", 3)
    monkeypatch.setattr(llm_client, "_async_semaphore", None)
    client = OpenAIChatLLMClient("gpt-4o", "k", usage=USAGE)
    await asyncio.gather(*(acomplete(client, "s", "p") for _ in range(9)))
    assert fake_sdk.sdk.peak == 3


async def test_a_refused_budget_means_no_call(fake_sdk, monkeypatch):
    def spent():
        raise llm_client.budget.LLMBudgetExceeded("spent")

    monkeypatch.setattr(llm_client.budget, "ensure_within_budget", spent)
    with pytest.raises(llm_client.budget.LLMBudgetExceeded):
        await acomplete(OpenAIChatLLMClient("gpt-4o", "k", usage=USAGE), "s", "p")
    assert fake_sdk.sdk.calls == []


async def test_a_client_with_only_complete_still_works():
    class SyncOnly:
        def complete(self, system, prompt, max_tokens, response_format, temperature):
            return f"{system}|{prompt}|{max_tokens}|{temperature}"

    assert await acomplete(SyncOnly(), "s", "p", 7, None, 0.5) == "s|p|7|0.5"


async def test_the_offline_client_answers_through_the_default():
    assert "No backend is configured" in await acomplete(build_client("offline", usage=USAGE), "s", "p")


def test_sdk_clients_are_built_once_per_key(monkeypatch):
    built = []

    class Fake:
        def __init__(self, **kwargs):
            built.append(kwargs)

    import openai

    monkeypatch.setattr(openai, "OpenAI", Fake)
    monkeypatch.setattr(openai, "AsyncOpenAI", Fake)
    monkeypatch.setattr(llm_client, "_sdk_clients", {})
    a = llm_client._sdk("openai", "k1", None, sync=True)
    assert llm_client._sdk("openai", "k1", None, sync=True) is a                  # reused
    assert llm_client._sdk("openai", "k1", None, sync=False) is not a            # async is its own
    llm_client._sdk("openai", "k2", None, sync=True)
    assert built == [{"api_key": "k1", "base_url": None}, {"api_key": "k1", "base_url": None},
                     {"api_key": "k2", "base_url": None}]
