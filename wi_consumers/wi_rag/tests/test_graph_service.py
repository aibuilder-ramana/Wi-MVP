"""wi_rag/graph/service.py against a fake Graphiti and Neo4j driver: what
each method sends to Neo4j (always scoped to the user's group), the keyword /
date-range searches, the relevance filter, the Gmail purge loop, and the
rate-limit retry. No Neo4j or OpenAI needed."""
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import openai
import pytest
from graphiti_core.edges import EntityEdge
from graphiti_core.nodes import EntityNode, EpisodeType, EpisodicNode

from wi_rag.graph import service as svc_module
from wi_rag.graph.service import GraphService, _cosine_similarity, _retry_on_rate_limit, _truncate_for_embedding, group_id_for_user

USER = uuid.uuid4()
GROUP = f"user-{USER}"
NOW = datetime(2026, 11, 1, tzinfo=UTC)


def _episode(uid, name, content):
    return EpisodicNode(uuid=uid, group_id=GROUP, name=name, content=content, source=EpisodeType.text,
                        source_description="gmail message", created_at=NOW, valid_at=NOW)


def _edge(uid, fact):
    return EntityEdge(uuid=uid, group_id=GROUP, source_node_uuid="a", target_node_uuid="b", name="RELATES_TO", fact=fact, created_at=NOW)


def _node(uid, name, summary):
    return EntityNode(uuid=uid, group_id=GROUP, name=name, summary=summary, created_at=NOW)


class FakeDriver:
    """execute_query(query, **params) -> (records, summary, keys). Answers come
    from `rules`: the first (substring, records) whose substring is in the query."""

    def __init__(self):
        self.queries: list[tuple[str, dict]] = []
        self.rules: list[tuple[str, list]] = []

    async def execute_query(self, query, **params):
        self.queries.append((" ".join(query.split()), params))
        for needle, records in self.rules:
            if needle in query:
                return (records() if callable(records) else records), None, None
        return [], None, None


@pytest.fixture
def graph(monkeypatch):
    driver = FakeDriver()
    graphiti = SimpleNamespace(
        driver=driver,
        build_indices_and_constraints=AsyncMock(),
        add_episode=AsyncMock(return_value=SimpleNamespace(episode="ep", nodes=[SimpleNamespace(uuid="n1"), SimpleNamespace(uuid="n2")])),
        search_=AsyncMock(return_value="results"),
        close=AsyncMock(),
    )
    service = GraphService.__new__(GraphService)   # skip the real Neo4j driver setup
    service._graphiti, service._initialized = graphiti, False
    backfill = AsyncMock()
    monkeypatch.setattr(svc_module.topic_backfill, "ensure_topic_captured", backfill)
    return SimpleNamespace(service=service, graphiti=graphiti, driver=driver, backfill=backfill)


def test_the_placeholder_neo4j_password_is_refused_outside_development(monkeypatch):
    settings = SimpleNamespace(app=SimpleNamespace(env="production"), neo4j=SimpleNamespace(password="password"))
    monkeypatch.setattr(svc_module, "get_settings", lambda: settings)
    with pytest.raises(RuntimeError, match="NEO4J_PASSWORD"):
        GraphService()


# --- helpers ------------------------------------------------------------------------

def test_every_user_has_their_own_group():
    assert group_id_for_user(USER) == GROUP and group_id_for_user(str(USER)) == GROUP


@pytest.mark.parametrize(("a", "b", "expected"), [([1, 0], [1, 0], 1.0), ([1, 0], [0, 1], 0.0), ([0, 0], [1, 1], 0.0), ([1, 1], [-1, -1], -1.0)])
def test_cosine_similarity(a, b, expected):
    assert _cosine_similarity(a, b) == pytest.approx(expected)


def test_embedding_text_is_capped():
    assert len(_truncate_for_embedding("x" * 10_000)) == 6000


def _rate_limit():
    response = httpx.Response(429, request=httpx.Request("POST", "https://api.openai.test"))
    return openai.RateLimitError("slow down", response=response, body=None)


async def test_a_rate_limit_is_retried_after_a_minute(monkeypatch):
    sleeps = []
    monkeypatch.setattr(svc_module.asyncio, "sleep", AsyncMock(side_effect=lambda s: sleeps.append(s)))
    calls = AsyncMock(side_effect=[_rate_limit(), _rate_limit(), "done"])
    assert await _retry_on_rate_limit(calls) == "done"
    assert sleeps == [60, 60]


async def test_a_rate_limit_that_never_clears_is_raised(monkeypatch):
    monkeypatch.setattr(svc_module.asyncio, "sleep", AsyncMock())
    calls = AsyncMock(side_effect=_rate_limit())
    with pytest.raises(openai.RateLimitError):
        await _retry_on_rate_limit(calls, attempts=3)
    assert calls.await_count == 3


async def test_other_errors_are_not_retried(monkeypatch):
    calls = AsyncMock(side_effect=ValueError("bad"))
    with pytest.raises(ValueError):
        await _retry_on_rate_limit(calls)
    assert calls.await_count == 1


# --- setup and writes ---------------------------------------------------------------

async def test_indices_are_built_once(graph):
    await graph.service.initialize()
    await graph.service.initialize()
    graph.graphiti.build_indices_and_constraints.assert_awaited_once()


async def test_an_episode_goes_into_the_users_group_and_tags_its_source(graph):
    when = datetime(2026, 11, 1, tzinfo=UTC)
    result = await graph.service.add_episode(USER, "Invoice", "Pay by Friday", "gmail message", when, connector_type="gmail")

    kwargs = graph.graphiti.add_episode.await_args.kwargs
    assert kwargs["group_id"] == GROUP and kwargs["reference_time"] == when
    assert kwargs["update_communities"] is False   # graphiti 0.30 bug, see the service
    graph.backfill.assert_awaited_once_with(graph.graphiti, "ep", result.nodes, GROUP)
    query, params = graph.driver.queries[0]
    assert "SET n.source" in query and params == {"uuids": ["n1", "n2"], "group_id": GROUP, "connector_type": "gmail"}


async def test_no_source_tag_without_a_connector_type(graph):
    await graph.service.add_episode(USER, "n", "b", "d", datetime.now(UTC))
    assert graph.driver.queries == []


async def test_optional_steps_failing_never_lose_the_episode(graph, monkeypatch):
    graph.backfill.side_effect = RuntimeError("llm down")
    graph.driver.execute_query = AsyncMock(side_effect=RuntimeError("neo4j hiccup"))
    result = await graph.service.add_episode(USER, "n", "b", "d", datetime.now(UTC), connector_type="calendar")
    assert result.episode == "ep"


async def test_semantic_search_is_scoped_and_limited(graph):
    await graph.service.search(USER, "who knows k8s", num_results=7, node_labels=["Person"])
    kwargs = graph.graphiti.search_.await_args.kwargs
    assert kwargs["group_ids"] == [GROUP] and kwargs["config"].limit == 7
    assert kwargs["search_filter"].node_labels == ["Person"]


async def test_semantic_search_without_labels_has_no_filter(graph):
    await graph.service.search(USER, "q")
    assert graph.graphiti.search_.await_args.kwargs["search_filter"] is None


# --- keyword and date-range search ---------------------------------------------------

@pytest.fixture
def stored(graph, monkeypatch):
    """Two episodes, one fact and one entity linked to them, and embeddings that
    make only the "invoice" items relevant to the question."""
    graph.driver.rules = [
        ("RETURN ep.uuid AS uuid", [{"uuid": "ep1"}, {"uuid": "ep2"}]),
        ("RELATES_TO", [{"uuid": "edge1"}, {"uuid": "edge2"}]),
        ("MENTIONS", [{"uuid": "node1"}]),
    ]
    episodes = [_episode("ep1", "Invoice", "pay ₹1800"), _episode("ep2", "Lunch", "sushi")]
    edges = [_edge("edge1", "the invoice is due Friday"), _edge("edge2", "likes sushi")]
    nodes = [_node("node1", "BESCOM", "electricity invoice")]
    monkeypatch.setattr(svc_module.EpisodicNode, "get_by_uuids", AsyncMock(return_value=episodes))
    monkeypatch.setattr(svc_module.EntityEdge, "get_by_uuids", AsyncMock(return_value=edges))
    monkeypatch.setattr(svc_module.EntityNode, "get_by_uuids", AsyncMock(return_value=nodes))

    async def embeddings(texts, _key, _model, *, usage):
        return [[1.0, 0.0] if ("invoice" in t.lower() or t == "when is my bill due") else [0.0, 1.0] for t in texts], None

    monkeypatch.setattr(svc_module, "get_embeddings", embeddings)
    # Off (-1.0) by default; switched on here to prove the filter works.
    monkeypatch.setattr(svc_module.get_settings().graphiti, "keyword_search_min_cosine_similarity", 0.5)
    return SimpleNamespace(episodes=episodes, edges=edges, nodes=nodes)


async def test_keyword_search_keeps_only_what_is_relevant(graph, stored):
    since, until = datetime(2026, 10, 1, tzinfo=UTC), datetime(2026, 11, 1, tzinfo=UTC)
    result = await graph.service.search_by_keyword(USER, "Invoice", "when is my bill due", since=since, until=until)

    first, params = graph.driver.queries[0]
    assert "CONTAINS toLower($keyword)" in first and "ep.valid_at >= $since AND ep.valid_at < $until" in first
    assert params["group_id"] == GROUP and params["keyword"] == "Invoice" and (params["since"], params["until"]) == (since, until)
    assert all(p.get("group_id") == GROUP for _, p in graph.driver.queries)
    assert [e.fact for e in result.edges] == ["the invoice is due Friday"]
    assert [n.name for n in result.nodes] == ["BESCOM"]
    assert [e.uuid for e in result.episodes][0] == "ep1"   # most relevant first


async def test_keyword_search_with_no_matching_episode_stops_early(graph):
    result = await graph.service.search_by_keyword(USER, "nothing", "q")
    assert (result.edges, result.nodes) == ([], []) and len(graph.driver.queries) == 1
    assert "valid_at" not in graph.driver.queries[0][0]


async def test_date_range_search_needs_a_bound(graph):
    result = await graph.service.search_by_date_range(USER, "how much did I spend")
    assert (result.edges, result.nodes) == ([], []) and graph.driver.queries == []


async def test_date_range_search_is_scoped_by_date_first(graph, stored):
    since = datetime(2026, 7, 1, tzinfo=UTC)
    result = await graph.service.search_by_date_range(USER, "when is my bill due", since=since)
    first, params = graph.driver.queries[0]
    assert "WHERE ep.valid_at >= $since" in first and "CONTAINS" not in first and params["since"] == since
    assert [e.fact for e in result.edges] == ["the invoice is due Friday"]


async def test_date_range_search_with_no_episodes(graph):
    result = await graph.service.search_by_date_range(USER, "q", until=datetime(2026, 1, 1, tzinfo=UTC))
    assert (result.edges, result.nodes) == ([], []) and len(graph.driver.queries) == 1


async def test_relevance_filter_with_nothing_to_rank(graph, monkeypatch):
    embeddings = AsyncMock()
    monkeypatch.setattr(svc_module, "get_embeddings", embeddings)
    result = await graph.service._filter_by_relevance("q", [], [], [], user_id=uuid.uuid4())
    assert (result.edges, result.nodes, result.episodes) == ([], [], [])
    embeddings.assert_not_awaited()


# --- lookups ------------------------------------------------------------------------

async def test_episode_names(graph, monkeypatch):
    assert await graph.service.get_episode_names([]) == {}
    monkeypatch.setattr(svc_module.EpisodicNode, "get_by_uuids", AsyncMock(return_value=[SimpleNamespace(uuid="e1", name="Invoice")]))
    assert await graph.service.get_episode_names(["e1"]) == {"e1": "Invoice"}


async def test_entity_episode_names(graph, monkeypatch):
    assert await graph.service.get_entity_episode_names([]) == {}
    by_entity = {"n1": [SimpleNamespace(name="A"), SimpleNamespace(name="B")], "n2": []}
    monkeypatch.setattr(svc_module.EpisodicNode, "get_by_entity_node_uuid", AsyncMock(side_effect=lambda _d, uid: by_entity[uid]))
    assert await graph.service.get_entity_episode_names(["n1", "n2"]) == {"n1": ["A", "B"], "n2": []}


async def test_topic_categories_are_unique_and_sorted(graph):
    graph.driver.rules = [("'Topic' IN labels(t)", [{"category": "Health"}, {"category": None}, {"category": "Finance"}, {"category": "Health"}])]
    assert await graph.service.known_topic_categories(USER) == ["Finance", "Health"]
    assert graph.driver.queries[0][1] == {"group_id": GROUP}


# --- deletion and retention ----------------------------------------------------------

async def test_deleting_a_user_removes_only_their_group(graph):
    await graph.service.delete_user(USER)
    query, params = graph.driver.queries[0]
    assert query == "MATCH (n {group_id: $group_id}) DETACH DELETE n" and params == {"group_id": GROUP}


async def test_gmail_purge_runs_in_batches_until_done(graph):
    counts = iter([500, 500, 42])
    graph.driver.rules = [("SET ep.content = ''", lambda: [{"purged": next(counts)}])]
    cutoff = datetime(2026, 11, 18, tzinfo=UTC)

    assert await graph.service.purge_gmail_episode_content(cutoff, batch_size=500) == 1042
    assert len(graph.driver.queries) == 3
    query, params = graph.driver.queries[0]
    assert "STARTS WITH 'gmail'" in query and "content_purged_at IS NULL" in query
    assert params == {"cutoff": cutoff, "batch_size": 500}


async def test_gmail_purge_with_nothing_to_do(graph):
    assert await graph.service.purge_gmail_episode_content(datetime.now(UTC)) == 0


async def test_close(graph):
    await graph.service.close()
    graph.graphiti.close.assert_awaited_once()
