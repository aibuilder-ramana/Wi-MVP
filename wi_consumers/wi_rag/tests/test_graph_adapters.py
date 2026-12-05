"""wi_rag/graph's Graphiti adapters over llm_gateway: the extraction LLM
client (prompt shaping, JSON repair, schema-echo retries, hard failures),
the embedder and the batched LLM reranker - all against fakes, never a real
provider."""
import enum
import json
import typing
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from graphiti_core.prompts.models import Message
from pydantic import BaseModel

from llm_gateway.usage import Feature, LLMUsage, usage_scope
from wi_rag.graph import embedder_adapter, llm_adapter, reranker
from wi_rag.graph.llm_adapter import GatewaySDKLLMClient


def _llm_settings(**overrides):
    llm = SimpleNamespace(provider="openai", model="main-model", extraction_model="extract-model",
                          api_key="test-key", base_url="", embedding_api_key="embed-key",
                          embedding_model="embed-model")
    for key, value in overrides.items():
        setattr(llm, key, value)
    return SimpleNamespace(llm=llm, graphiti=SimpleNamespace(rerank_batch_size=2, rerank_max_tokens=5))


# --- example shapes -----------------------------------------------------------------

class Colour(enum.Enum):
    RED = "red"
    BLUE = "blue"


class Inner(BaseModel):
    label: str


class Shape(BaseModel):
    name: str
    count: int
    ratio: float
    ok: bool
    colour: Colour
    tags: list[str]
    bare: typing.List  # noqa: UP006 - deliberately unparameterised
    inner: Inner
    maybe_new: Inner | None = None
    maybe_old: typing.Optional[int] = None  # noqa: UP045 - the pre-PEP 604 spelling
    blob: dict


def test_example_instance_fills_every_field_with_a_placeholder():
    assert llm_adapter._example_instance(Shape) == {
        "name": "string", "count": 0, "ratio": 0.0, "ok": False, "colour": "red",
        "tags": ["string"], "bare": ["value"], "inner": {"label": "string"},
        # Regression: on Python 3.11 `Inner | None` used to fall through to "value".
        "maybe_new": {"label": "string"}, "maybe_old": 0, "blob": "value",
    }


@pytest.mark.parametrize(("parsed", "echo"), [
    ({"$defs": {}}, True), ({"properties": {}}, True), ({"type": "object", "properties": {}}, True),
    ({"type": "object", "name": "x"}, False), ({"name": "x"}, False), ([1], False),
])
def test_schema_echo_detection(parsed, echo):
    assert llm_adapter._looks_like_schema_echo(parsed) is echo


def test_code_fences_are_stripped():
    assert llm_adapter._strip_code_fences('```json\n{"a": 1}\n```') == '{"a": 1}'
    assert llm_adapter._strip_code_fences('{"a": 1}') == '{"a": 1}'


class WithLists(BaseModel):
    required_list: list[str]
    optional_list: list[str] = []
    required_text: str


def test_only_missing_required_lists_are_backfilled():
    assert llm_adapter._backfill_missing_list_fields({}, WithLists) == {"required_list": []}
    assert llm_adapter._backfill_missing_list_fields({"required_list": ["x"]}, WithLists) == {"required_list": ["x"]}


def test_schema_fragment_values_are_unwrapped():
    parsed = {
        "role": {"anyOf": [{"type": "string", "value": "Manager"}, {"type": "null"}], "default": None},
        "empty": {"anyOf": [{"type": "null"}, "junk"]},
        "title": {"title": "Former VP Risk"},
        "other": {"unrelated": 1},
        "plain": "kept",
    }
    assert llm_adapter._unwrap_schema_fragment_values(parsed) == {
        "role": "Manager", "empty": None, "title": "Former VP Risk", "other": {"unrelated": 1}, "plain": "kept",
    }


# --- GatewaySDKLLMClient ------------------------------------------------------------

@pytest.fixture
def extraction(monkeypatch, fake_llm):
    built = []
    settings = _llm_settings()

    def build(provider, model, api_key, base_url, *, usage):
        built.append(model)
        return fake_llm

    monkeypatch.setattr(llm_adapter, "build_client", build)
    monkeypatch.setattr(llm_adapter, "get_settings", lambda: settings)
    fake_llm.built, fake_llm.settings = built, settings
    return fake_llm


def _messages():
    return [Message(role="system", content="You extract."), Message(role="user", content="Ana met Bo.")]


class Person(BaseModel):
    name: str
    aliases: list[str]


async def test_plain_completion_is_parsed_json_at_temperature_zero(extraction):
    extraction.script('```json\n{"ok": true}\n```')
    assert await GatewaySDKLLMClient()._generate_response(_messages(), max_tokens=99) == {"ok": True}
    call = extraction.calls[0]
    assert (call.system, call.prompt) == ("You extract.", "user: Ana met Bo.")
    assert call.max_tokens == 99 and call.temperature == 0.0 and call.response_format is None
    assert extraction.built == ["extract-model"]


async def test_the_main_model_is_used_without_an_extraction_model(extraction):
    extraction.settings.llm.extraction_model = ""
    extraction.script("{}")
    await GatewaySDKLLMClient()._generate_response(_messages())
    assert extraction.built == ["main-model"]


async def test_structured_completion_shows_an_example_and_repairs_the_reply(extraction):
    extraction.script(json.dumps({"name": {"name": "Ana"}}))
    messages = _messages()
    parsed = await GatewaySDKLLMClient()._generate_response(messages, response_model=Person)
    assert parsed == {"name": "Ana", "aliases": []}
    assert '{"name": "string", "aliases": ["string"]}' in messages[-1].content
    assert extraction.calls[0].response_format == {"type": "json_object"}


async def test_a_schema_echo_is_retried_with_a_correction(extraction):
    echo = json.dumps({"type": "object", "properties": {"name": {}}})
    extraction.script(echo, echo, json.dumps({"name": "Ana", "aliases": ["A"]}))
    parsed = await GatewaySDKLLMClient()._generate_response(_messages(), response_model=Person)
    assert parsed == {"name": "Ana", "aliases": ["A"]}
    assert len(extraction.calls) == 3
    assert "Your previous reply returned a JSON Schema" in extraction.calls[1].prompt
    assert extraction.calls[2].prompt.count("Your previous reply") == 2


async def test_three_schema_echoes_fail_loudly(extraction):
    extraction.script(json.dumps({"$defs": {}}))
    with pytest.raises(ValueError, match="invalid after retry"):
        await GatewaySDKLLMClient()._generate_response(_messages(), response_model=Person)
    assert len(extraction.calls) == 3


async def test_a_schema_shaped_reply_is_fine_without_a_response_model(extraction):
    extraction.script(json.dumps({"properties": 1}))
    assert await GatewaySDKLLMClient()._generate_response(_messages()) == {"properties": 1}


async def test_an_empty_reply_fails(extraction):
    extraction.script("")
    with pytest.raises(ValueError, match="empty response"):
        await GatewaySDKLLMClient()._generate_response(_messages())


async def test_non_json_fails(extraction):
    extraction.script("Sure! Here you go")
    with pytest.raises(json.JSONDecodeError):
        await GatewaySDKLLMClient()._generate_response(_messages())


# --- embedder -----------------------------------------------------------------------

@pytest.fixture
def embeddings(monkeypatch):
    calls = AsyncMock(side_effect=lambda texts, key, model, *, usage: ([[float(len(t))] for t in texts], {"tokens": 1}))
    monkeypatch.setattr(embedder_adapter, "get_embeddings", calls)
    monkeypatch.setattr(embedder_adapter, "get_settings", _llm_settings)
    return calls


async def test_embed_one_text(embeddings):
    assert await embedder_adapter.GatewaySDKEmbedder().create("abc") == [3.0]
    embeddings.assert_awaited_once_with(["abc"], "embed-key", "embed-model", usage=LLMUsage(Feature.UNATTRIBUTED))


async def test_embeddings_graphiti_makes_are_attributed_to_the_scoped_user(embeddings):
    """Graphiti calls the embedder itself; GraphService's scope says for whom."""
    user_id = uuid.uuid4()
    with usage_scope(LLMUsage(Feature.GRAPH_INGEST, user_id)):
        await embedder_adapter.GatewaySDKEmbedder().create_batch(["a", "b"])
    assert embeddings.await_args.kwargs["usage"] == LLMUsage(Feature.GRAPH_INGEST, user_id)


async def test_embed_non_text_input_as_its_string_form(embeddings):
    assert await embedder_adapter.GatewaySDKEmbedder().create([1, 2]) == [6.0]   # "[1, 2]"


async def test_embed_a_batch(embeddings):
    assert await embedder_adapter.GatewaySDKEmbedder().create_batch(["a", "bb"]) == [[1.0], [2.0]]


# --- reranker -----------------------------------------------------------------------

@pytest.fixture
def rerank(monkeypatch, fake_llm):
    monkeypatch.setattr(reranker, "build_client", lambda *args, **_kwargs: fake_llm)
    monkeypatch.setattr(reranker, "get_settings", _llm_settings)
    return fake_llm


async def test_no_passages_needs_no_call(rerank):
    assert await reranker.GatewayRerankerClient().rank("q", []) == []
    assert rerank.calls == []


async def test_passages_are_scored_in_batches_and_sorted(rerank):
    rerank.script("3\n9", "Score: 7.5")
    ranked = await reranker.GatewayRerankerClient().rank("uber", ["a", "b", "c"])
    assert ranked == [("b", 0.9), ("c", 0.75), ("a", 0.3)]
    first = rerank.calls[0]
    assert first.prompt == "Query: uber\n\nPassages:\n1. a\n\n2. b"
    assert first.max_tokens == 5 * 2 + 20


async def test_unreadable_missing_and_extra_scores(rerank):
    rerank.script("n/a\n\n", "1\n2\n3")
    ranked = dict(await reranker.GatewayRerankerClient().rank("q", ["a", "b", "c"]))
    assert ranked == {"a": 0.5, "b": 0.5, "c": 0.1}   # unreadable -> 0.5, missing -> 0.5, extra dropped


async def test_a_failed_batch_scores_neutral(rerank, caplog):
    rerank.script(RuntimeError("provider down"))
    assert await reranker.GatewayRerankerClient().rank("q", ["a"]) == [("a", 0.5)]
    assert "reranking failed" in caplog.text
