"""Covers wi_super_root/query/helpers.py's classify_structured_intent -
the gate that decides whether a question needs the code-computed path
(counts/sums/comparisons/enumerations) at all. Verifies it degrades
safely (returns None, falling through to the normal free-text pipeline)
on any LLM failure, rather than ever raising or blocking a real question.
"""
import json
from types import SimpleNamespace

from wi_super_root.query import helpers as helpers_module


def _settings():
    return SimpleNamespace(
        llm=SimpleNamespace(provider="offline", model="m", fast_model="", api_key="", base_url=""),
        query=SimpleNamespace(classify_structured_max_tokens=120, llm_temperature=0.0),
    )


async def _fake_to_thread(fn, *args):
    return fn(*args)


def _mock_llm(monkeypatch, response: str, categories=None):
    monkeypatch.setattr(helpers_module, "get_settings", lambda: _settings())
    fake_client = SimpleNamespace(complete=lambda *a, **k: response)
    monkeypatch.setattr(helpers_module, "build_client", lambda *a, **k: fake_client)
    monkeypatch.setattr(helpers_module.asyncio, "to_thread", _fake_to_thread)

    async def fake_known_categories_with_examples(user_id):
        return categories or {}

    import wi_super_root.query.structured._shared as shared_module
    monkeypatch.setattr(shared_module, "known_categories_with_examples", fake_known_categories_with_examples)


async def test_a_real_people_domain_plan_is_returned(monkeypatch):
    _mock_llm(monkeypatch, json.dumps({"domain": "people", "intersection": False, "source": "email"}))

    plan = await helpers_module.classify_structured_intent(None, "Who has emailed me about Childcare?")

    assert plan == {"domain": "people", "intersection": False, "source": "email"}


async def test_domain_null_returns_none_not_a_dict_with_null(monkeypatch):
    _mock_llm(monkeypatch, json.dumps({"domain": None}))

    plan = await helpers_module.classify_structured_intent(None, "What did John say in his last email?")

    assert plan is None


async def test_unparseable_llm_output_falls_through_safely(monkeypatch):
    _mock_llm(monkeypatch, "not json")

    plan = await helpers_module.classify_structured_intent(None, "anything")

    assert plan is None


async def test_llm_call_raising_falls_through_safely(monkeypatch):
    def _raise_provider_down(*args, **kwargs):
        raise RuntimeError("provider down")

    _mock_llm(monkeypatch, json.dumps({"domain": "people"}))  # unused, build_client raises first
    monkeypatch.setattr(helpers_module, "build_client", _raise_provider_down)

    plan = await helpers_module.classify_structured_intent(None, "anything")

    assert plan is None


async def test_known_categories_lookup_failure_falls_through_safely(monkeypatch):
    """The category lookup hits the graph - if that fails (e.g. Neo4j
    briefly unavailable), the whole classification must still degrade to
    None, not raise and break the question."""
    monkeypatch.setattr(helpers_module, "get_settings", lambda: _settings())

    async def fake_known_categories_raises(user_id):
        raise RuntimeError("graph unavailable")

    import wi_super_root.query.structured._shared as shared_module
    monkeypatch.setattr(shared_module, "known_categories_with_examples", fake_known_categories_raises)

    plan = await helpers_module.classify_structured_intent(None, "anything")

    assert plan is None
