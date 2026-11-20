"""wi_rag/answer's pipeline: each step's gate and what it writes to the
QueryContext (helpers and the graph faked at the step's own import site),
answer_query end to end over the real PIPELINE, the user-facing messages,
and the data-completeness check against a disposable Postgres."""
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from graphiti_core.edges import EntityEdge
from graphiti_core.nodes import CommunityNode, EntityNode, EpisodeType, EpisodicNode
from graphiti_core.search.search_config import SearchResults

import wi_rag.answer as answer_pkg
from wi_common.db.models import SyncJob
from wi_rag.answer import config as answer_config
from wi_rag.answer.context import QueryContext
from wi_rag.answer.helpers import NOT_FOUND_MESSAGE, UNCLEAR_MESSAGE, WRITE_ACTION_MESSAGE
from wi_rag.answer.steps import (
    PIPELINE,
    step01_classify_intent,
    step02_extract_keywords_and_dates,
    step02c_check_data_completeness,
    step03_retrieve_by_keyword,
    step03c_retrieve_by_date_range,
    step04_retrieve_fallback_ranked_search,
    step05_build_context_sections,
    step06_synthesize_answer,
    step07_general_knowledge_fallback,
)

USER = uuid.uuid4()
NOW = datetime(2026, 11, 1, tzinfo=UTC)


def _ctx(**fields):
    return QueryContext(user_id=USER, question=fields.pop("question", "what did I spend?"), **fields)


def _edge(uid, fact, **fields):
    return EntityEdge(uuid=uid, group_id="g", source_node_uuid="a", target_node_uuid="b",
                      name="RELATES_TO", fact=fact, created_at=NOW, **fields)


def _node(uid, name, summary=""):
    return EntityNode(uuid=uid, group_id="g", name=name, summary=summary, created_at=NOW)


def _episode(uid, name, content):
    return EpisodicNode(uuid=uid, group_id="g", name=name, content=content, source=EpisodeType.text,
                        source_description="d", created_at=NOW, valid_at=NOW)


def _graph(monkeypatch, module, **methods):
    graph = SimpleNamespace(**{name: AsyncMock(return_value=value) for name, value in methods.items()})
    monkeypatch.setattr(module, "get_graph_service", lambda: graph)
    return graph


# --- ClassifyIntent -----------------------------------------------------------------

async def test_classify_is_skipped_when_the_caller_already_decided(monkeypatch):
    classify = AsyncMock()
    monkeypatch.setattr(step01_classify_intent, "classify_message", classify)
    ctx = _ctx(skip_intent_classification=True)
    await step01_classify_intent.ClassifyIntent().run(ctx)
    assert ctx.intent == "PERSONAL_QUESTION" and ctx.answer is None
    classify.assert_not_awaited()


@pytest.mark.parametrize(("intent", "answer"), [
    ("WRITE_ACTION", WRITE_ACTION_MESSAGE), ("UNCLEAR", UNCLEAR_MESSAGE),
    ("PERSONAL_QUESTION", None), ("GENERAL_QUESTION", None),
])
async def test_classify_answers_only_write_actions_and_unclear_messages(monkeypatch, intent, answer):
    monkeypatch.setattr(step01_classify_intent, "classify_message", AsyncMock(return_value=intent))
    ctx = _ctx()
    await step01_classify_intent.ClassifyIntent().run(ctx)
    assert (ctx.intent, ctx.answer) == (intent, answer)


# --- ExtractKeywordsAndDates --------------------------------------------------------

def _extractors(monkeypatch, keywords=(), date_range=None, comparison=None, entity_types=()):
    module = step02_extract_keywords_and_dates
    monkeypatch.setattr(module, "extract_topic_keywords", AsyncMock(return_value=list(keywords)))
    monkeypatch.setattr(module, "extract_date_range", AsyncMock(return_value=date_range))
    monkeypatch.setattr(module, "extract_comparison_periods", AsyncMock(return_value=comparison))
    monkeypatch.setattr(module, "extract_relevant_entity_types", AsyncMock(return_value=list(entity_types)))
    return module


async def test_extraction_only_runs_for_personal_questions(monkeypatch):
    module = _extractors(monkeypatch, keywords=["x"])
    ctx = _ctx(intent="GENERAL_QUESTION")
    await module.ExtractKeywordsAndDates().run(ctx)
    assert ctx.keywords == [] and ctx.since is None
    module.extract_topic_keywords.assert_not_awaited()


async def test_extraction_fills_keywords_types_and_the_date_range(monkeypatch):
    module = _extractors(monkeypatch, keywords=["Uber"], date_range=(NOW, NOW + timedelta(days=7)),
                         entity_types=["Transaction"])
    ctx = _ctx(intent="PERSONAL_QUESTION")
    await module.ExtractKeywordsAndDates().run(ctx)
    assert (ctx.keywords, ctx.entity_types) == (["Uber"], ["Transaction"])
    assert (ctx.since, ctx.until, ctx.comparison_periods) == (NOW, NOW + timedelta(days=7), None)


async def test_no_date_range_leaves_since_and_until_open(monkeypatch):
    module = _extractors(monkeypatch)
    ctx = _ctx(intent="PERSONAL_QUESTION")
    await module.ExtractKeywordsAndDates().run(ctx)
    assert (ctx.since, ctx.until) == (None, None)


async def test_a_comparison_spans_the_union_of_both_periods(monkeypatch):
    this_month = ("this month", datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC))
    last_month = ("last month", datetime(2026, 10, 1, tzinfo=UTC), datetime(2026, 11, 1, tzinfo=UTC))
    module = _extractors(monkeypatch, date_range=(NOW, NOW), comparison=(this_month, last_month))
    ctx = _ctx(intent="PERSONAL_QUESTION")
    await module.ExtractKeywordsAndDates().run(ctx)
    assert ctx.comparison_periods == [this_month, last_month]
    assert (ctx.since, ctx.until) == (datetime(2026, 10, 1, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC))


# --- CheckDataCompleteness (Postgres) -----------------------------------------------

async def test_completeness_is_not_checked_without_a_date_range(monkeypatch):
    monkeypatch.setattr(step02c_check_data_completeness, "db_manager", None)   # would crash if used
    for ctx in (_ctx(intent="PERSONAL_QUESTION"), _ctx(intent="GENERAL_QUESTION", since=NOW)):
        await step02c_check_data_completeness.CheckDataCompleteness().run(ctx)
        assert ctx.completeness_caveat is None


async def _completeness(pg, monkeypatch, since, *, earliest_gmail=None, earliest_calendar=None, sync_started=None,
                        sync_status="RUNNING"):
    monkeypatch.setattr(step02c_check_data_completeness, "db_manager", pg)
    user_id = await pg.user()
    connection_id = await pg.connection(user_id, earliest_gmail_at=earliest_gmail, earliest_calendar_at=earliest_calendar)
    if sync_started is not None:
        await pg.add(SyncJob(user_id=user_id, connection_id=connection_id, resource_type="gmail",
                             status=sync_status, started_at=sync_started))
    ctx = QueryContext(user_id=user_id, question="q", intent="PERSONAL_QUESTION", since=since)
    await step02c_check_data_completeness.CheckDataCompleteness().run(ctx)
    return ctx.completeness_caveat


async def test_a_gap_with_a_live_sync_gets_a_caveat(pg, monkeypatch):
    now = datetime.now(UTC)
    caveat = await _completeness(pg, monkeypatch, since=now - timedelta(days=90),
                                 earliest_gmail=now - timedelta(days=30), earliest_calendar=now - timedelta(days=10),
                                 sync_started=now - timedelta(minutes=5))
    assert caveat == (
        f"Only data from {(now - timedelta(days=30)).date().isoformat()} onward has been fully imported so far"
        " - the rest of the requested range is still being processed."
    )


async def test_no_caveat_when_the_range_is_fully_covered(pg, monkeypatch):
    now = datetime.now(UTC)
    assert await _completeness(pg, monkeypatch, since=now - timedelta(days=7), earliest_gmail=now - timedelta(days=30),
                               sync_started=now) is None


async def test_no_caveat_when_nothing_is_ingested_yet(pg, monkeypatch):
    assert await _completeness(pg, monkeypatch, since=datetime.now(UTC), sync_started=datetime.now(UTC)) is None


@pytest.mark.parametrize(("started_minutes_ago", "status"), [(None, "RUNNING"), (45, "RUNNING"), (1, "COMPLETED")])
async def test_no_caveat_when_nothing_is_actively_syncing(pg, monkeypatch, started_minutes_ago, status):
    now = datetime.now(UTC)
    started = None if started_minutes_ago is None else now - timedelta(minutes=started_minutes_ago)
    assert await _completeness(pg, monkeypatch, since=now - timedelta(days=90), earliest_calendar=now - timedelta(days=3),
                               sync_started=started, sync_status=status) is None


# --- RetrieveByKeyword --------------------------------------------------------------

async def test_keyword_retrieval_needs_keywords(monkeypatch):
    graph = _graph(monkeypatch, step03_retrieve_by_keyword, search_by_keyword=SearchResults())
    ctx = _ctx()
    await step03_retrieve_by_keyword.RetrieveByKeyword().run(ctx)
    assert ctx.results is None
    graph.search_by_keyword.assert_not_awaited()


async def test_keyword_retrieval_searches_every_alias_and_merges(monkeypatch):
    graph = _graph(monkeypatch, step03_retrieve_by_keyword)
    graph.search_by_keyword = AsyncMock(side_effect=lambda **kw: SearchResults(edges=[_edge(kw["keyword"], kw["keyword"])]))
    monkeypatch.setattr(step03_retrieve_by_keyword, "expand_keywords_with_aliases",
                        AsyncMock(return_value=["Lisbon offsite", "Team Offsite"]))
    ctx = _ctx(keywords=["Lisbon offsite"], since=NOW, until=NOW + timedelta(days=1))
    await step03_retrieve_by_keyword.RetrieveByKeyword().run(ctx)
    assert sorted(e.fact for e in ctx.results.edges) == ["Lisbon offsite", "Team Offsite"]
    call = graph.search_by_keyword.await_args_list[0].kwargs
    assert (call["user_id"], call["since"], call["until"], call["question"]) == (USER, NOW, NOW + timedelta(days=1), ctx.question)


# --- RetrieveByDateRange ------------------------------------------------------------

async def test_date_retrieval_needs_a_range(monkeypatch):
    graph = _graph(monkeypatch, step03c_retrieve_by_date_range, search_by_date_range=SearchResults())
    await step03c_retrieve_by_date_range.RetrieveByDateRange().run(_ctx())
    graph.search_by_date_range.assert_not_awaited()


async def test_date_retrieval_is_skipped_when_keywords_already_found_something(monkeypatch):
    graph = _graph(monkeypatch, step03c_retrieve_by_date_range, search_by_date_range=SearchResults())
    found = SearchResults(nodes=[_node("n", "Uber")])
    ctx = _ctx(since=NOW, results=found)
    await step03c_retrieve_by_date_range.RetrieveByDateRange().run(ctx)
    assert ctx.results is found
    graph.search_by_date_range.assert_not_awaited()


async def test_date_retrieval_replaces_an_empty_keyword_result(monkeypatch):
    dated = SearchResults(edges=[_edge("e", "paid")])
    graph = _graph(monkeypatch, step03c_retrieve_by_date_range, search_by_date_range=dated)
    ctx = _ctx(until=NOW, results=SearchResults())
    await step03c_retrieve_by_date_range.RetrieveByDateRange().run(ctx)
    assert ctx.results is dated
    graph.search_by_date_range.assert_awaited_once_with(user_id=USER, question=ctx.question, since=None, until=NOW)


# --- RetrieveFallbackRankedSearch ---------------------------------------------------

@pytest.fixture
def settings(monkeypatch):
    settings = SimpleNamespace(query=SimpleNamespace(max_facts_in_reply=7))
    monkeypatch.setattr(step04_retrieve_fallback_ranked_search, "get_settings", lambda: settings)
    return settings


async def test_fallback_never_overrides_a_date_window(monkeypatch, settings):
    graph = _graph(monkeypatch, step04_retrieve_fallback_ranked_search, search=SearchResults())
    await step04_retrieve_fallback_ranked_search.RetrieveFallbackRankedSearch().run(_ctx(since=NOW))
    graph.search.assert_not_awaited()


async def test_fallback_prefers_a_type_filtered_search_that_finds_something(monkeypatch, settings):
    filtered = SearchResults(nodes=[_node("n", "Uber")])
    graph = _graph(monkeypatch, step04_retrieve_fallback_ranked_search, search=filtered)
    ctx = _ctx(entity_types=["Organization"])
    await step04_retrieve_fallback_ranked_search.RetrieveFallbackRankedSearch().run(ctx)
    assert ctx.results is filtered
    graph.search.assert_awaited_once_with(user_id=USER, query=ctx.question, num_results=7, node_labels=["Organization"])


async def test_fallback_widens_when_the_filtered_search_is_empty_and_merges(monkeypatch, settings):
    broad = SearchResults(edges=[_edge("e2", "broad")])
    graph = _graph(monkeypatch, step04_retrieve_fallback_ranked_search)
    graph.search = AsyncMock(side_effect=[SearchResults(), broad])
    ctx = _ctx(entity_types=["Shipment"], results=SearchResults(edges=[_edge("e1", "keyword")]))
    await step04_retrieve_fallback_ranked_search.RetrieveFallbackRankedSearch().run(ctx)
    assert [e.fact for e in ctx.results.edges] == ["keyword", "broad"]
    assert graph.search.await_args_list[1].kwargs == {"user_id": USER, "query": ctx.question, "num_results": 7}


# --- BuildContextSections -----------------------------------------------------------

async def test_context_sections_are_empty_without_results(monkeypatch):
    _graph(monkeypatch, step05_build_context_sections)
    ctx = _ctx()
    await step05_build_context_sections.BuildContextSections().run(ctx)
    assert ctx.facts == [] and ctx.entities == []


async def test_context_sections_annotate_facts_and_entities(monkeypatch):
    graph = _graph(
        monkeypatch, step05_build_context_sections,
        get_episode_names={"ep1": "Email: Uber receipt", "ep2": "Email: Card alert"},
        get_entity_episode_names={"n1": ["Email: Uber receipt"], "n2": []},
    )
    results = SearchResults(
        edges=[
            _edge("e1", "Paid Uber", episodes=["ep1", "ep2", "unknown"], valid_at=datetime(2026, 10, 5, tzinfo=UTC),
                  attributes={"amount": 12, "currency": "USD", "note": "", "missing": None}),
            _edge("e2", "Paid Uber", episodes=["ep1"]),                                   # duplicate fact text
            _edge("e3", "Lived in Pune", invalid_at=datetime(2025, 1, 1, tzinfo=UTC)),    # no longer true
            _edge("e4", "Plain fact"),
        ],
        nodes=[_node("n1", "Uber", "Ride company"), _node("n2", "Ola", "Rides"), _node("n3", "Uber", "dup"),
               _node("n4", "Blank")],
        episodes=[_episode("p1", "Email: Hi", "Hello there")],
        communities=[CommunityNode(uuid="c1", group_id="g", name="Rides", summary="Transport", created_at=NOW),
                     CommunityNode(uuid="c2", group_id="g", name="Empty", summary="", created_at=NOW)],
    )
    ctx = _ctx(results=results)
    await step05_build_context_sections.BuildContextSections().run(ctx)
    assert ctx.facts == [
        "Paid Uber (source: Email: Card alert; Email: Uber receipt; date: 2026-10-05; amount: 12; currency: USD)",
        "Plain fact",
    ]
    assert ctx.entities == ["Uber: Ride company (source: Email: Uber receipt)", "Ola: Rides"]
    assert ctx.messages == ["Email: Hi: Hello there"]
    assert ctx.communities == ["Rides: Transport"]
    assert set(graph.get_episode_names.await_args.args[0]) == {"ep1", "ep2", "unknown"}


async def test_context_sections_skip_graph_lookups_when_there_is_nothing_to_look_up(monkeypatch):
    graph = _graph(monkeypatch, step05_build_context_sections, get_episode_names={}, get_entity_episode_names={})
    ctx = _ctx(results=SearchResults(edges=[_edge("e", "fact")]))
    await step05_build_context_sections.BuildContextSections().run(ctx)
    assert ctx.facts == ["fact"]
    graph.get_episode_names.assert_not_awaited()
    graph.get_entity_episode_names.assert_not_awaited()


# --- synthesis and fallbacks --------------------------------------------------------

async def test_synthesis_passes_the_whole_context(monkeypatch):
    synthesize = AsyncMock(return_value="answer")
    monkeypatch.setattr(step06_synthesize_answer, "synthesize_grounded_answer", synthesize)
    ctx = _ctx(facts=["f"], entities=["e"], messages=["m"], communities=["c"], completeness_caveat="partial",
               comparison_periods=[("a", NOW, NOW)])
    await step06_synthesize_answer.SynthesizeAnswer().run(ctx)
    assert ctx.answer == "answer"
    synthesize.assert_awaited_once_with(ctx.question, ["f"], ["e"], ["m"], ["c"],
                                        comparison_periods=[("a", NOW, NOW)], completeness_caveat="partial",
                                        user_id=ctx.user_id)


@pytest.mark.parametrize(("intent", "answered"), [("GENERAL_QUESTION", True), ("PERSONAL_QUESTION", False)])
async def test_general_knowledge_only_answers_general_questions(monkeypatch, intent, answered):
    monkeypatch.setattr(step07_general_knowledge_fallback, "answer_from_general_knowledge", AsyncMock(return_value="Paris"))
    ctx = _ctx(intent=intent)
    await step07_general_knowledge_fallback.GeneralKnowledgeFallback().run(ctx)
    assert ctx.answer == ("Paris" if answered else None)


# --- answer_query end to end --------------------------------------------------------

def test_not_found_fallback_is_always_last():
    assert type(PIPELINE[-1]).__name__ == "NotFoundFallback"


async def test_answer_query_stops_at_the_first_answer(monkeypatch):
    monkeypatch.setattr(step01_classify_intent, "classify_message", AsyncMock(return_value="WRITE_ACTION"))
    later = AsyncMock()
    monkeypatch.setattr(step02_extract_keywords_and_dates, "extract_topic_keywords", later)
    assert await answer_pkg.answer_query(USER, "send an email to Bob") == WRITE_ACTION_MESSAGE
    later.assert_not_awaited()


async def test_answer_query_falls_through_to_not_found(monkeypatch):
    """A personal question whose retrieval finds nothing ends on the honest
    not-found message, after the fallback search has been tried."""
    _extractors(monkeypatch)
    for module in (step04_retrieve_fallback_ranked_search, step05_build_context_sections):
        _graph(monkeypatch, module, search=SearchResults(), get_episode_names={}, get_entity_episode_names={})
    monkeypatch.setattr(step04_retrieve_fallback_ranked_search, "get_settings",
                        lambda: SimpleNamespace(query=SimpleNamespace(max_facts_in_reply=5)))
    answer = await answer_pkg.answer_query(USER, "what's up with my bills", skip_intent_classification=True)
    assert answer == NOT_FOUND_MESSAGE


async def test_answer_query_refuses_to_return_nothing(monkeypatch):
    monkeypatch.setattr(answer_pkg, "PIPELINE", [])
    with pytest.raises(RuntimeError, match="without an answer"):
        await answer_pkg.answer_query(USER, "q")


# --- user-facing messages and config ------------------------------------------------

@pytest.mark.parametrize("url", ["", "https://wi.example.test"])
def test_onboarding_messages_name_the_web_app_only_when_configured(monkeypatch, url):
    monkeypatch.setattr(answer_pkg, "get_settings", lambda: SimpleNamespace(app=SimpleNamespace(web_service_url=url)))
    for message in (answer_pkg.not_linked_message(), answer_pkg.google_not_connected_message()):
        if url:
            assert f"at {url}" in message
        else:
            assert "on the Wi web app" in message and "http" not in message


def test_the_api_key_follows_the_provider():
    def cfg(provider):
        return answer_config.LLMConfig(_env_file=None, LLM_PROVIDER=provider, OPENAI_API_KEY="openai-test",
                                       ANTHROPIC_API_KEY="anthropic-test")

    assert cfg("anthropic").api_key == "anthropic-test"
    assert cfg("openai").api_key == "openai-test"


def test_env_file_lookup_falls_back_to_a_path_that_does_not_exist(monkeypatch, tmp_path):
    monkeypatch.setattr(answer_config, "__file__", str(tmp_path / "a" / "config.py"))
    monkeypatch.setattr(answer_config.Path, "exists", lambda self: False)
    found = answer_config._find_env_file()
    assert found.name == ".env" and found.parent == found.parent.parent   # the filesystem root


def test_settings_are_cached():
    assert answer_config.get_settings() is answer_config.get_settings()


async def test_get_user_by_phone_matches_regardless_of_formatting(pg, monkeypatch):
    monkeypatch.setattr(answer_pkg, "db_manager", pg)
    user_id = await pg.user(phone_number="+91 98765 43210")
    user = await answer_pkg.get_user_by_phone("9876543210")
    assert user is not None and user.id == user_id
    assert await answer_pkg.get_user_by_phone("1111111111") is None
