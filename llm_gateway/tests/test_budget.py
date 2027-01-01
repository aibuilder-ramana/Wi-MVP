"""The daily LLM spend cap (llm_gateway/budget.py). Storage is faked except
in the last test, which uses a real Postgres when DATABASE_URL points at one."""
import os
import uuid
from collections import defaultdict
from types import SimpleNamespace

import pytest

from llm_gateway import budget
from llm_gateway.clients import llm_client
from llm_gateway.usage import Feature, LLMUsage

USER = uuid.UUID("11111111-1111-1111-1111-111111111111")
USAGE = LLMUsage(Feature.RAG_ANSWER, USER)


@pytest.fixture
def ledger(monkeypatch):
    """An in-memory stand-in for llm_daily_spend (the total) and
    llm_usage (rows keyed by user, feature and model)."""
    state = SimpleNamespace(spent=0.0, calls=0, fail=False, rows=defaultdict(float))

    def execute(sql, params):
        if state.fail:
            raise ConnectionError("db down")
        if sql.startswith("SELECT"):
            return (state.spent,)
        state.spent += params["cost"]
        state.calls += 1
        state.rows[(params["user_id"], params["feature"], params["model"])] += params["cost"]
        return (state.spent,)

    monkeypatch.setattr(budget, "_execute", execute)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://x/y")
    monkeypatch.delenv("LLM_DAILY_BUDGET_USD", raising=False)
    return state


@pytest.mark.parametrize("model,expected", [
    ("gpt-4o-mini", (0.15, 0.60)),
    ("gpt-4o-mini-2024-07-18", (0.15, 0.60)),
    ("gpt-6-luna", (0.10, 0.50)),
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


def test_the_default_cap_is_ten_dollars(ledger):
    assert budget.daily_budget_usd() == 10.0
    ledger.spent = 4.99
    budget.ensure_within_budget()
    ledger.spent = 10.0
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
    assert budget.record_usage("gpt-4o", 1000, 100, usage=USAGE) > 0


def test_usage_is_added_to_todays_total(ledger):
    budget.record_usage("gpt-4o", 1_000_000, 0, usage=USAGE)
    budget.record_usage("gpt-4o-mini", 1_000_000, 0, usage=LLMUsage(Feature.INTERNAL_SCRIPT))
    assert ledger.spent == pytest.approx(2.65) and ledger.calls == 2
    assert ledger.rows == {
        (str(USER), "rag.answer", "gpt-4o"): pytest.approx(2.50),
        (None, "internal.script", "gpt-4o-mini"): pytest.approx(0.15),
    }


def test_a_paid_search_call_counts_against_the_same_budget(ledger):
    research = LLMUsage(Feature.AGENT_RESEARCH, USER)
    assert budget.record_service_cost("exa-search", 0.007, usage=research) == pytest.approx(0.007)
    budget.record_service_cost("exa-search", -1, usage=research)    # a bad price never lowers the total
    assert ledger.spent == pytest.approx(0.007) and ledger.calls == 1
    assert ledger.rows == {(str(USER), "agent.research", "exa-search"): pytest.approx(0.007)}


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
    client._client, client._model, client._usage = fake, "gpt-4o-mini", USAGE
    return client


def test_the_gateway_client_records_each_call(ledger):
    fake = _FakeOpenAI()
    assert _client(fake).complete("s", "u") == "ok"
    assert fake.calls == 1 and ledger.spent == pytest.approx(0.15)
    assert ledger.rows == {(str(USER), "rag.answer", "gpt-4o-mini-2024-07-18"): pytest.approx(0.15)}


def test_the_gateway_client_refuses_without_calling_openai_once_over_budget(ledger):
    fake = _FakeOpenAI()
    ledger.spent = 10.0
    with pytest.raises(budget.LLMBudgetExceeded):
        _client(fake).complete("s", "u")
    assert fake.calls == 0


async def test_embeddings_are_capped_too(ledger, monkeypatch):
    from llm_gateway.clients import embeddings

    ledger.spent = 10.0
    with pytest.raises(budget.LLMBudgetExceeded):
        await embeddings.get_embeddings(["hi"], api_key="sk-test", usage=USAGE)


async def test_langchain_models_are_refused_once_over_budget(ledger):
    pytest.importorskip("langchain_core")
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage

    model = GenericFakeChatModel(messages=iter([AIMessage(content="hi")]), callbacks=[budget.BudgetCallback(USAGE)])
    ledger.spent = 10.0
    with pytest.raises(budget.LLMBudgetExceeded):
        await model.ainvoke("hello")


async def test_langchain_usage_is_recorded(ledger):
    from langchain_core.outputs import LLMResult

    result = LLMResult(generations=[], llm_output={"model_name": "gpt-4o", "token_usage": {"prompt_tokens": 1_000_000, "completion_tokens": 100_000}})
    await budget.BudgetCallback(USAGE).on_llm_end(result, run_id=uuid.uuid4())
    assert ledger.spent == pytest.approx(3.50)
    assert ledger.rows == {(str(USER), "rag.answer", "gpt-4o"): pytest.approx(3.50)}


async def test_a_shared_model_attributes_each_run_to_its_own_user(ledger):
    """The WhatsApp agent's model is built once for everyone: the user of
    each call comes from the run's metadata, not the callback."""
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage

    class _Model(GenericFakeChatModel):
        def _generate(self, *args, **kwargs):  # type: ignore[no-untyped-def]  # adds token usage to the fake's result
            result = super()._generate(*args, **kwargs)
            result.llm_output = {"model_name": "gpt-4o", "token_usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0}}
            return result

    model = _Model(
        messages=iter([AIMessage(content="a"), AIMessage(content="b")]),
        callbacks=[budget.BudgetCallback(LLMUsage(Feature.AGENT_REPLY))],
    )
    alice, bob = uuid.uuid4(), uuid.uuid4()
    await model.ainvoke("hi", config={"metadata": budget.usage_metadata(LLMUsage(Feature.AGENT_REPLY, alice))})
    await model.ainvoke("hi", config={"metadata": budget.usage_metadata(LLMUsage(Feature.AGENT_REPLY, bob))})
    assert set(ledger.rows) == {(str(alice), "agent.reply", "gpt-4o"), (str(bob), "agent.reply", "gpt-4o")}


@pytest.mark.skipif("localhost" not in os.environ.get("DATABASE_URL", ""), reason="needs the local Postgres")
def test_against_real_postgres(monkeypatch):
    monkeypatch.setenv("LLM_DAILY_BUDGET_USD", "1000000")
    before = budget.spent_today()
    budget.record_usage("gpt-4o", 1000, 1000, usage=LLMUsage(Feature.INTERNAL_SCRIPT))
    assert budget.spent_today() == pytest.approx(before + 0.0125)
    budget.ensure_within_budget()
