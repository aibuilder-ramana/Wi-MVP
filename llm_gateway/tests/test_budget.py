"""The daily LLM spend cap (llm_gateway/budget.py). Storage is faked except
in the last test, which uses a real Postgres when DATABASE_URL points at one."""
import os
from types import SimpleNamespace

import pytest

from llm_gateway import budget
from llm_gateway.clients import llm_client


@pytest.fixture
def ledger(monkeypatch):
    """An in-memory stand-in for the llm_daily_spend table."""
    state = SimpleNamespace(spent=0.0, calls=0, fail=False)

    def execute(sql, params):
        if state.fail:
            raise ConnectionError("db down")
        if sql.startswith("SELECT"):
            return (state.spent,)
        state.spent += params[1]
        state.calls += 1
        return (state.spent,)

    monkeypatch.setattr(budget, "_execute", execute)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://x/y")
    monkeypatch.delenv("LLM_DAILY_BUDGET_USD", raising=False)
    return state


@pytest.mark.parametrize("model,expected", [
    ("gpt-4o-mini", (0.15, 0.60)),
    ("gpt-4o-mini-2024-07-18", (0.15, 0.60)),
    ("gpt-4o", (2.50, 10.00)),
    ("gpt-4o-2024-08-06", (2.50, 10.00)),
    ("text-embedding-3-small", (0.02, 0.0)),
    ("some-new-model", budget.UNKNOWN_MODEL_PRICE),
    ("", budget.UNKNOWN_MODEL_PRICE),
])
def test_prices_match_by_longest_prefix(model, expected):
    assert budget.price_for(model) == expected


def test_cost_estimate():
    assert budget.estimate_cost("gpt-4o", 1_000_000, 100_000) == pytest.approx(3.50)
    assert budget.estimate_cost("gpt-4o-mini", 10_000, 1_000) == pytest.approx(0.0021)


def test_the_default_cap_is_five_dollars(ledger):
    assert budget.daily_budget_usd() == 5.0
    ledger.spent = 4.99
    budget.ensure_within_budget()
    ledger.spent = 5.0
    with pytest.raises(budget.LLMBudgetExceeded):
        budget.ensure_within_budget()


def test_the_cap_is_configurable(ledger, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_BUDGET_USD", "1.5")
    ledger.spent = 1.6
    with pytest.raises(budget.LLMBudgetExceeded):
        budget.ensure_within_budget()


def test_a_database_failure_does_not_block_calls(ledger):
    ledger.fail = True
    budget.ensure_within_budget()
    assert budget.record_usage("gpt-4o", 1000, 100) > 0


def test_usage_is_added_to_todays_total(ledger):
    budget.record_usage("gpt-4o", 1_000_000, 0)
    budget.record_usage("gpt-4o-mini", 1_000_000, 0)
    assert ledger.spent == pytest.approx(2.65) and ledger.calls == 2


class _FakeOpenAI:
    def __init__(self):
        self.calls = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls += 1
        return SimpleNamespace(
            model="gpt-4o-mini-2024-07-18",
            usage=SimpleNamespace(prompt_tokens=1_000_000, completion_tokens=0),
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
        )


def _client(fake):
    client = llm_client.OpenAIChatLLMClient.__new__(llm_client.OpenAIChatLLMClient)
    client._client, client._model = fake, "gpt-4o-mini"
    return client


def test_the_gateway_client_records_each_call(ledger):
    fake = _FakeOpenAI()
    assert _client(fake).complete("s", "u") == "ok"
    assert fake.calls == 1 and ledger.spent == pytest.approx(0.15)


def test_the_gateway_client_refuses_without_calling_openai_once_over_budget(ledger):
    fake = _FakeOpenAI()
    ledger.spent = 5.0
    with pytest.raises(budget.LLMBudgetExceeded):
        _client(fake).complete("s", "u")
    assert fake.calls == 0


@pytest.mark.asyncio
async def test_embeddings_are_capped_too(ledger, monkeypatch):
    from llm_gateway.clients import embeddings

    ledger.spent = 5.0
    with pytest.raises(budget.LLMBudgetExceeded):
        await embeddings.get_embeddings(["hi"], api_key="sk-test")


@pytest.mark.asyncio
async def test_langchain_models_are_refused_once_over_budget(ledger):
    pytest.importorskip("langchain_core")
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage

    model = GenericFakeChatModel(messages=iter([AIMessage(content="hi")]), callbacks=[budget.BudgetCallback()])
    ledger.spent = 5.0
    with pytest.raises(budget.LLMBudgetExceeded):
        await model.ainvoke("hello")


@pytest.mark.asyncio
async def test_langchain_usage_is_recorded(ledger):
    from langchain_core.outputs import LLMResult

    result = LLMResult(generations=[], llm_output={"model_name": "gpt-4o", "token_usage": {"prompt_tokens": 1_000_000, "completion_tokens": 100_000}})
    await budget.BudgetCallback().on_llm_end(result)
    assert ledger.spent == pytest.approx(3.50)


@pytest.mark.skipif("localhost" not in os.environ.get("DATABASE_URL", ""), reason="needs the local Postgres")
def test_against_real_postgres(monkeypatch):
    monkeypatch.setenv("LLM_DAILY_BUDGET_USD", "1000000")
    before = budget.spent_today()
    budget.record_usage("gpt-4o", 1000, 1000)
    assert budget.spent_today() == pytest.approx(before + 0.0125)
    budget.ensure_within_budget()
