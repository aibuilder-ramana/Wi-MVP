"""wi_rag/graph's graphiti_core patches and graph maintenance: identity-
corroborated node dedup (reject / force-merge / confidence flags), the
status-history writer, repeatable-edge invalidation, the email-aware dedup
prompt, the topic backfill and the duplicate-node backfill. Graphiti's own
internals and Neo4j are replaced by fakes; nodes/edges are real graphiti
models."""
import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from graphiti_core.edges import EntityEdge
from graphiti_core.nodes import EntityNode
from graphiti_core.prompts import prompt_library
from graphiti_core.utils.maintenance import edge_operations, node_operations
from graphiti_core.utils.maintenance.dedup_helpers import DedupResolutionState

from wi_rag.graph import (
    dedup_patch,
    dedup_patches,
    edge_invalidation_patches,
    resolution_backfill,
    status_history_patches,
    topic_backfill,
)

NOW = datetime(2026, 11, 1, tzinfo=UTC)
USER = uuid.uuid4()


class FakeDriver:
    """execute_query(query, **params) -> (records, None, None); the first
    rule whose substring is in the query answers (a callable rule may raise)."""

    def __init__(self, rules=()):
        self.rules = list(rules)
        self.queries: list[tuple[str, dict]] = []

    async def execute_query(self, query, **params):
        self.queries.append((" ".join(query.split()), params))
        for needle, records in self.rules:
            if needle in query:
                return (records(params) if callable(records) else records), None, None
        return [], None, None


def _node(name, label="Person", **attributes):
    return EntityNode(uuid=f"{name}-{uuid.uuid4().hex[:6]}", group_id="g", name=name,
                      labels=["Entity", label], attributes=attributes, created_at=NOW)


# --- dedup_patches: similarity fast path --------------------------------------------

@pytest.fixture
def similarity(monkeypatch):
    original = []
    monkeypatch.setattr(dedup_patches, "_original_resolve_with_similarity",
                        lambda nodes, indexes, state, **kw: original.append((nodes, kw)))
    return original


@pytest.mark.parametrize("label", ["Person", "Event"])
def test_a_lone_person_or_event_skips_the_exact_name_fast_path(similarity, label):
    dedup_patches._name_unreliable_safe_resolve_with_similarity([_node("Priya", label)], None, None)
    assert similarity == []


def test_other_types_and_batches_keep_the_fast_path(similarity):
    dedup_patches._name_unreliable_safe_resolve_with_similarity([_node("Uber", "Organization")], None, None, x=1)
    dedup_patches._name_unreliable_safe_resolve_with_similarity([_node("A"), _node("B")], None, None)
    assert [len(nodes) for nodes, _ in similarity] == [1, 2]
    assert similarity[0][1] == {"x": 1}


def test_the_patches_are_installed_on_graphiti():
    assert node_operations._resolve_with_similarity is dedup_patches._name_unreliable_safe_resolve_with_similarity
    assert node_operations._resolve_with_llm is dedup_patches._corroboration_gated_resolve_with_llm
    assert edge_operations.resolve_extracted_edge is edge_invalidation_patches._target_safe_resolve_extracted_edge


# --- dedup_patches: corroboration values --------------------------------------------

def test_corroboration_values_per_label():
    values = dedup_patches._CORROBORATION_BY_LABEL
    assert values["Person"]({"email": "a@x.test"}) == "a@x.test"
    assert values["Event"]({"start_time": "2026-10-05T09:00:00Z"}) == "2026-10-05"
    assert values["Event"]({"start_time": "2026"}) is None
    assert values["Event"]({"start_time": 20261005}) is None
    assert values["Organization"]({"domain": "uber.com"}) == "uber.com"
    assert values["Transaction"]({"reference_number": "R1"}) == "R1"
    assert values["Shipment"]({"tracking_number": "T1"}) == "T1"
    assert all(get(None) is None for get in values.values())


def test_candidates_are_indexed_by_lowercased_value_first_one_wins():
    first, second = _node("Ana", email="ANA@x.test"), _node("Ana2", email="ana@x.test")
    org = _node("Uber", "Organization", domain="uber.com")
    by_label = dedup_patches._candidates_by_corroboration_value(
        SimpleNamespace(existing_nodes=[first, second, _node("NoEmail"), org]))
    assert by_label["Person"] == {"ana@x.test": first}
    assert by_label["Organization"] == {"uber.com": org}
    assert by_label["Shipment"] == {}
    assert dedup_patches._candidates_by_corroboration_value(object())["Person"] == {}


# --- dedup_patches: LLM resolution gate ---------------------------------------------

@pytest.fixture
def flags(monkeypatch):
    monkeypatch.setattr(dedup_patches, "_pending_resolution_flags", [])
    return dedup_patches._pending_resolution_flags


def _llm_resolves(monkeypatch, decide):
    """The 'original' _resolve_with_llm: decide(state) fills state the way
    graphiti_core does (a candidate, or the node itself for 'no duplicate')."""
    seen = {}

    async def original(llm_client, nodes, indexes, state, episode, previous, entity_types, **kwargs):
        seen["kwargs"] = kwargs
        decide(state, nodes)

    monkeypatch.setattr(dedup_patches, "_original_resolve_with_llm", original)
    return seen


def _merge(state, node, candidate):
    state.resolved_nodes[0] = candidate
    state.uuid_map[node.uuid] = candidate.uuid
    state.duplicate_pairs.append((node, candidate))


async def _resolve(node, candidates, episode_text, episode=True):
    state = DedupResolutionState(resolved_nodes=[None], uuid_map={}, unresolved_indices=[0])
    episode_obj = SimpleNamespace(content=episode_text, uuid="ep-1") if episode else None
    await dedup_patches._corroboration_gated_resolve_with_llm(
        "llm", [node], SimpleNamespace(existing_nodes=candidates), state, episode_obj, [], {}, clients="c")
    return state


async def test_an_uncorroborated_merge_is_rejected(monkeypatch, flags):
    node, other = _node("Priya Shah"), _node("Priya Shah", email="priya@other.test")
    seen = _llm_resolves(monkeypatch, lambda state, nodes: _merge(state, node, other))
    state = await _resolve(node, [other], "From: Priya Shah <priya@mine.test>")
    assert state.resolved_nodes == [None] and state.uuid_map == {} and state.duplicate_pairs == []
    assert flags == []
    assert seen["kwargs"] == {"clients": "c"}   # unknown graphiti kwargs pass straight through


async def test_a_rejected_merge_can_still_force_merge_the_right_candidate(monkeypatch, flags):
    node = _node("Priya Shah")
    wrong, right = _node("Priya Shah", email="priya@other.test"), _node("P. Shah", email="priya@mine.test")
    _llm_resolves(monkeypatch, lambda state, nodes: _merge(state, node, wrong))
    state = await _resolve(node, [wrong, right], "From: Priya Shah <PRIYA@mine.test>")
    assert state.resolved_nodes == [right]
    assert state.uuid_map == {node.uuid: right.uuid}
    assert state.duplicate_pairs == [(node, right)]
    assert flags == [(right.uuid, "corroborated", "ep-1")]


async def test_a_corroborated_merge_is_kept_and_flagged(monkeypatch, flags):
    node, same = _node("Bo"), _node("Bo", email="bo@x.test")
    _llm_resolves(monkeypatch, lambda state, nodes: _merge(state, node, same))
    state = await _resolve(node, [same], "cc: bo@x.test")
    assert state.resolved_nodes == [same]
    assert flags == [(same.uuid, "corroborated", "ep-1")]


async def test_a_merge_with_nothing_to_check_is_kept_but_flagged_name_only(monkeypatch, flags):
    node, same = _node("Bo"), _node("Bo")
    _llm_resolves(monkeypatch, lambda state, nodes: _merge(state, node, same))
    state = await _resolve(node, [same], "Bo said hi")
    assert state.resolved_nodes == [same]
    assert flags == [(same.uuid, "name_only", "ep-1")]


async def test_a_missed_duplicate_is_force_merged_on_a_literal_identifier(monkeypatch, flags):
    """graphiti_core marks 'not a duplicate' by resolving a node to itself."""
    node = _node("Jordan Blake")
    known = _node("Jordan Blake", email="jordan@x.test")

    def no_duplicate(state, nodes):
        state.resolved_nodes[0] = node

    _llm_resolves(monkeypatch, no_duplicate)
    state = await _resolve(node, [known], "Attendee: jordan@x.test")
    assert state.resolved_nodes == [known] and state.uuid_map == {node.uuid: known.uuid}
    assert flags == [(known.uuid, "corroborated", "ep-1")]


async def test_an_ambiguous_force_merge_is_left_alone(monkeypatch, flags, caplog):
    node = _node("Sam")
    a, b = _node("Sam A", email="a@x.test"), _node("Sam B", email="b@x.test")
    _llm_resolves(monkeypatch, lambda state, nodes: None)
    state = await _resolve(node, [a, b], "fwd: a@x.test wrote to b@x.test")
    assert state.resolved_nodes == [None] and flags == []
    assert "Ambiguous force-merge" in caplog.text


async def test_types_without_an_identifier_are_untouched(monkeypatch, flags):
    node = _node("Cooking", "Topic")
    _llm_resolves(monkeypatch, lambda state, nodes: None)
    state = await _resolve(node, [_node("x", email="x@x.test")], "x@x.test")
    assert state.resolved_nodes == [None]


async def test_no_episode_means_nothing_can_be_corroborated(monkeypatch, flags):
    node = _node("Sam")
    _llm_resolves(monkeypatch, lambda state, nodes: None)
    state = await _resolve(node, [_node("Sam", email="s@x.test")], None, episode=False)
    assert state.resolved_nodes == [None] and flags == []


# --- dedup_patches: flag flush ------------------------------------------------------

async def test_flags_are_written_after_add_episode_returns(monkeypatch, flags):
    monkeypatch.setattr(dedup_patches, "_original_add_episode", AsyncMock(return_value="result"))
    await dedup_patches._flag_resolution_confidence("n1", "name_only", "ep-1")
    graphiti = SimpleNamespace(driver=FakeDriver())
    assert await dedup_patches._flushed_add_episode(graphiti, "arg", k=1) == "result"
    dedup_patches._original_add_episode.assert_awaited_once_with(graphiti, "arg", k=1)
    (query, params), = graphiti.driver.queries
    assert "SET n.resolution_confidence = $confidence" in query
    assert params["uuid"] == "n1" and params["confidence"] == "name_only" and params["episode_uuid"] == "ep-1"
    assert isinstance(params["flagged_at"], str)   # never a native datetime (see module docstring)
    assert flags == []


async def test_no_flags_means_no_writes(monkeypatch, flags):
    monkeypatch.setattr(dedup_patches, "_original_add_episode", AsyncMock(return_value="result"))
    graphiti = SimpleNamespace(driver=FakeDriver())
    await dedup_patches._flushed_add_episode(graphiti)
    assert graphiti.driver.queries == []


# --- status_history_patches ---------------------------------------------------------

def _status_rows(label_rows):
    def answer(params):
        return label_rows.pop(0) if label_rows else []
    return answer


async def test_a_later_status_word_advances_the_status_with_history():
    rows = [
        [{"uuid": "s1", "status": "shipped", "content": "Your parcel is Out for Delivery (it shipped Monday)"},
         {"uuid": "s2", "status": "delivered", "content": "Delivered!"},     # already current
         {"uuid": "s3", "status": None, "content": None}],                    # nothing mentioned
        [{"uuid": "c1", "status": "open", "content": "Marked as done"}],
    ]
    driver = FakeDriver([("RETURN n.uuid", _status_rows(rows))])
    await status_history_patches._record_status_changes(SimpleNamespace(driver=driver), "ep-9")
    writes = [params for query, params in driver.queries if query.startswith("MATCH (n:Entity")]
    assert [(w["uuid"], w["new_status"]) for w in writes] == [("s1", "out_for_delivery"), ("c1", "done")]
    entry = json.loads(writes[0]["entry"])
    assert entry["status"] == "out_for_delivery" and entry["episode_uuid"] == "ep-9"
    reads = [params for query, params in driver.queries if "RETURN n.uuid" in query]
    assert reads == [{"episode_uuid": "ep-9"}] * 2


async def test_a_failed_status_write_is_logged_and_the_rest_continue(caplog):
    rows = [[{"uuid": "s1", "status": "", "content": "ordered"}, {"uuid": "s2", "status": "", "content": "shipped"}], []]

    def write(params):
        if params["uuid"] == "s1":
            raise RuntimeError("neo4j down")
        return []

    driver = FakeDriver([("RETURN n.uuid", _status_rows(rows)), ("SET n.status", write)])
    await status_history_patches._record_status_changes(SimpleNamespace(driver=driver), "ep")
    assert "failed to record status change for s1" in caplog.text
    assert [p["uuid"] for q, p in driver.queries if "SET n.status" in q] == ["s1", "s2"]


async def test_add_episode_still_returns_when_the_status_check_fails(monkeypatch, caplog):
    result = SimpleNamespace(episode=SimpleNamespace(uuid="ep"))
    monkeypatch.setattr(status_history_patches, "_original_add_episode", AsyncMock(return_value=result))
    monkeypatch.setattr(status_history_patches, "_record_status_changes", AsyncMock(side_effect=RuntimeError("x")))
    assert await status_history_patches._add_episode_with_status_history(SimpleNamespace()) is result
    assert "post-episode status check failed" in caplog.text


async def test_add_episode_checks_the_new_episode(monkeypatch):
    result = SimpleNamespace(episode=SimpleNamespace(uuid="ep-new"))
    graphiti = SimpleNamespace()
    monkeypatch.setattr(status_history_patches, "_original_add_episode", AsyncMock(return_value=result))
    record = AsyncMock()
    monkeypatch.setattr(status_history_patches, "_record_status_changes", record)
    await status_history_patches._add_episode_with_status_history(graphiti, name="x")
    record.assert_awaited_once_with(graphiti, "ep-new")


# --- edge_invalidation_patches ------------------------------------------------------

def _entity_edge(name):
    return EntityEdge(group_id="g", source_node_uuid="a", target_node_uuid="b", name=name, fact="f", created_at=NOW)


@pytest.mark.parametrize(("name", "kept"), [("PAID", False), ("LOCATED_AT", True), ("SOMETHING_NEW", True)])
async def test_repeatable_edges_never_invalidate_others(monkeypatch, name, kept):
    resolved, invalidated, duplicate = _entity_edge(name), [_entity_edge(name)], [_entity_edge(name)]
    original = AsyncMock(return_value=(resolved, invalidated, duplicate))
    monkeypatch.setattr(edge_invalidation_patches, "_original_resolve_extracted_edge", original)
    out = await edge_invalidation_patches._target_safe_resolve_extracted_edge("llm", resolved, [], [], "ep")
    assert out == (resolved, invalidated if kept else [], duplicate)
    original.assert_awaited_once_with("llm", resolved, [], [], "ep", None)


# --- dedup_patch (email-aware dedup prompt) -----------------------------------------

def test_the_dedup_prompt_shows_both_sides_and_the_email_rule():
    messages = dedup_patch._nodes_with_email_check({
        "previous_episodes": ["earlier"], "episode_content": "From: a@x.test",
        "extracted_nodes": [{"id": 0, "name": "Ana"}, {"id": 1, "name": "Bo"}],
        "existing_nodes": [{"candidate_id": 0, "name": "Ana"}],
    })
    assert [m.role for m in messages] == ["system", "user"]
    user = messages[1].content
    assert "From: a@x.test" in user and "IDs 0 through 1" in user and "EXACTLY 2 resolutions" in user
    assert 'non-empty "email" attribute' in user


def test_apply_warns_when_upstream_drifted(monkeypatch, caplog):
    def drifted(context):
        return []

    monkeypatch.setattr(prompt_library.dedupe_nodes, "nodes", drifted)
    dedup_patch.apply()
    assert "no longer matches" in caplog.text
    assert prompt_library.dedupe_nodes.nodes is dedup_patch._nodes_with_email_check


def test_apply_tolerates_source_that_cannot_be_read(monkeypatch, caplog):
    monkeypatch.setattr(prompt_library.dedupe_nodes, "nodes", lambda context: [])
    monkeypatch.setattr(dedup_patch.inspect, "getsource", lambda obj: (_ for _ in ()).throw(OSError()))
    dedup_patch.apply()
    assert "no longer matches" not in caplog.text
    assert prompt_library.dedupe_nodes.nodes is dedup_patch._nodes_with_email_check


# --- topic_backfill -----------------------------------------------------------------

@pytest.mark.parametrize(("reply", "topic"), [({"topic": " cooking "}, "cooking"), ({"topic": "  "}, None), ({}, None)])
async def test_topic_detection(reply, topic):
    llm = SimpleNamespace(generate_response=AsyncMock(return_value=reply))
    assert await topic_backfill._detect_topic(llm, "Thai cooking class confirmed") == topic
    kwargs = llm.generate_response.await_args.kwargs
    assert kwargs["response_model"] is topic_backfill.DetectedTopic


def test_the_about_anchor_is_the_first_node_that_can_carry_an_about_edge():
    org, event, person = _node("Uber", "Organization"), _node("Class", "Event"), _node("Ana")
    assert topic_backfill._find_about_anchor([org, event, person]) is event
    assert topic_backfill._find_about_anchor([org]) is None


@pytest.fixture
def backfill_graph(monkeypatch):
    saved = []

    async def save(self, driver):
        saved.append(self)

    async def embed(self, embedder):
        return None

    for cls, embed_name in ((EntityNode, "generate_name_embedding"), (EntityEdge, "generate_embedding")):
        monkeypatch.setattr(cls, "save", save)
        monkeypatch.setattr(cls, embed_name, embed)
    resolve = AsyncMock(side_effect=lambda clients, nodes, episode, previous, entity_types: (nodes, {}, []))
    monkeypatch.setattr(node_operations, "resolve_extracted_nodes", resolve)
    graphiti = SimpleNamespace(llm_client=SimpleNamespace(generate_response=AsyncMock(return_value={"topic": "cooking"})),
                               clients="clients", embedder="embedder", driver="driver")
    episode = SimpleNamespace(content="Thai cooking class confirmed", uuid="ep-1", valid_at=NOW)
    return SimpleNamespace(graphiti=graphiti, episode=episode, saved=saved, resolve=resolve)


async def test_a_missing_topic_is_added_with_an_about_edge(backfill_graph):
    anchor = _node("Thai cooking class", "Event")
    await topic_backfill.ensure_topic_captured(backfill_graph.graphiti, backfill_graph.episode, [anchor], "g")
    topic, edge = backfill_graph.saved
    assert (topic.name, topic.labels, topic.group_id) == ("cooking", ["Entity", "Topic"], "g")
    assert (edge.name, edge.source_node_uuid, edge.target_node_uuid) == ("ABOUT", anchor.uuid, topic.uuid)
    assert edge.fact == "Thai cooking class is about cooking." and edge.episodes == ["ep-1"] and edge.valid_at == NOW
    assert backfill_graph.resolve.await_args.args[0] == "clients"


async def test_nothing_is_added_when_a_topic_exists_none_is_found_or_nothing_can_anchor(backfill_graph):
    g = backfill_graph
    await topic_backfill.ensure_topic_captured(g.graphiti, g.episode, [_node("Cooking", "Topic")], "g")
    g.graphiti.llm_client.generate_response.assert_not_awaited()
    await topic_backfill.ensure_topic_captured(g.graphiti, g.episode, [_node("Uber", "Organization")], "g")
    g.graphiti.llm_client.generate_response.return_value = {"topic": None}
    await topic_backfill.ensure_topic_captured(g.graphiti, g.episode, [_node("Class", "Event")], "g")
    assert g.saved == [] and g.resolve.await_count == 0


# --- resolution_backfill ------------------------------------------------------------

@pytest.fixture
def backfill_driver(monkeypatch):
    driver = FakeDriver()
    service = SimpleNamespace(initialize=AsyncMock(), _graphiti=SimpleNamespace(driver=driver))
    monkeypatch.setattr(resolution_backfill, "get_graph_service", lambda: service)
    return driver


async def test_unknown_labels_are_refused(backfill_driver):
    with pytest.raises(ValueError, match="Event"):
        await resolution_backfill.find_duplicate_groups(USER, "Event")


async def test_duplicate_groups_pick_the_earliest_node_as_canonical(backfill_driver):
    backfill_driver.rules.append(("WHERE size(nodes) > 1", [
        {"value": "ana@x.test", "uuids": ["late", "early", "mid"], "names": ["Ana", "Ana S", "A"],
         "created_at": None, "created_ats": ["2026-03-01", "2026-01-01", "2026-02-01"]},
    ]))
    groups = await resolution_backfill.find_duplicate_groups(USER, "Person")
    assert groups == [{"value": "ana@x.test", "names": ["Ana", "Ana S", "A"],
                       "canonical_uuid": "early", "duplicate_uuids": ["mid", "late"]}]
    query, params = backfill_driver.queries[0]
    assert params == {"group_id": f"user-{USER}"}
    assert "n.email IS NOT NULL" in query and "'Person' IN labels(n)" in query


async def test_backfill_merges_each_group_and_reports_failures(backfill_driver, caplog):
    backfill_driver.rules.append(("WHERE size(nodes) > 1", [
        {"value": "ok", "uuids": ["a", "b", "c"], "names": [], "created_ats": [1, 2, 3]},
        {"value": "bad", "uuids": ["d", "e"], "names": [], "created_ats": [1, 2]},
    ]))

    def merge(params):
        if params["canonical_uuid"] == "d":
            raise RuntimeError("apoc missing")
        return []

    backfill_driver.rules.append(("apoc.refactor.mergeNodes", merge))
    result = await resolution_backfill.run_backfill(USER, "Organization")
    assert result == {"label": "Organization", "groups_merged": 1, "nodes_merged": 2,
                      "failed": [{"value": "bad", "error": "apoc missing"}]}
    merges = [p for q, p in backfill_driver.queries if "mergeNodes" in q]
    assert merges[0] == {"canonical_uuid": "a", "dup_uuids": ["b", "c"], "group_id": f"user-{USER}"}
    assert "Backfill merge failed" in caplog.text


async def test_backfilling_every_label_never_raises(monkeypatch, caplog):
    async def run(user_id, label):
        if label == "Shipment":
            raise RuntimeError("neo4j down")
        return {"label": label, "groups_merged": 0, "nodes_merged": 0, "failed": []}

    monkeypatch.setattr(resolution_backfill, "run_backfill", run)
    results = await resolution_backfill.run_backfill_all_labels(USER)
    assert set(results) == {"Person", "Organization", "Transaction", "Shipment"}
    assert results["Shipment"]["failed"] == [{"error": "crashed"}]
    assert results["Person"]["failed"] == []
    assert "backfill crashed for label=Shipment" in caplog.text
