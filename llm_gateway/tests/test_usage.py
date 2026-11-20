"""LLM usage attribution: scopes for library-made calls, and the metric
labels that must stay bounded."""
import asyncio
import uuid

from llm_gateway.usage import Feature, LLMUsage, current_usage, usage_scope


def test_outside_any_scope_a_call_is_visibly_unattributed() -> None:
    assert current_usage() == LLMUsage(Feature.UNATTRIBUTED)
    assert current_usage(Feature.GRAPH_INGEST) == LLMUsage(Feature.GRAPH_INGEST)


def test_scopes_nest_and_restore() -> None:
    outer, inner = LLMUsage(Feature.GRAPH_INGEST, uuid.uuid4()), LLMUsage(Feature.GRAPH_SEARCH, uuid.uuid4())
    with usage_scope(outer):
        with usage_scope(inner):
            assert current_usage() == inner
        assert current_usage() == outer
    assert current_usage() == LLMUsage(Feature.UNATTRIBUTED)


async def test_concurrent_requests_never_see_each_others_user() -> None:
    """Two users' graph ingests running at once on one event loop."""
    seen: dict[uuid.UUID, uuid.UUID | None] = {}

    async def ingest(user_id: uuid.UUID) -> None:
        with usage_scope(LLMUsage(Feature.GRAPH_INGEST, user_id)):
            await asyncio.sleep(0.01)
            seen[user_id] = current_usage().user_id

    alice, bob = uuid.uuid4(), uuid.uuid4()
    await asyncio.gather(ingest(alice), ingest(bob))
    assert seen == {alice: alice, bob: bob}


async def test_a_worker_thread_keeps_the_scope() -> None:
    """LLM clients run in asyncio.to_thread, which copies the context."""
    user_id = uuid.uuid4()
    with usage_scope(LLMUsage(Feature.RAG_ANSWER, user_id)):
        assert await asyncio.to_thread(lambda: current_usage().user_id) == user_id


def test_feature_labels_are_short_dotted_names() -> None:
    """They become metric label values: a closed, readable set."""
    for feature in Feature:
        assert feature.value == feature.value.lower() and len(feature.value) <= 32
        assert " " not in feature.value
