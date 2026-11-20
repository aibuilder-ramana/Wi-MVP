"""wi_rag/answer/helpers.py: each LLM-backed helper against a scripted fake
client (what it sends, how it parses, what it falls back to when the model
or provider misbehaves), the pure answer-shaping functions, and the alias
expansion against a disposable Postgres."""
import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from graphiti_core.edges import EntityEdge
from graphiti_core.nodes import CommunityNode, EntityNode, EpisodeType, EpisodicNode
from graphiti_core.search.search_config import SearchResults

from llm_gateway.usage import Feature, LLMUsage
from wi_common.db.models import TopicAlias
from wi_rag.answer import helpers
from wi_rag.answer.config import LLMConfig, QueryConfig

TEST_USER = uuid.UUID("22222222-2222-2222-2222-222222222222")
TEST_USAGE = LLMUsage(Feature.RAG_ANSWER, TEST_USER)

NOW = datetime(2026, 11, 1, tzinfo=UTC)


@pytest.fixture
def llm(monkeypatch, fake_llm):
    """Every helper's build_client returns fake_llm; settings are explicit
    (never the developer's .env)."""
    built = []

    def build(provider, model, api_key, base_url, *, usage):
        built.append(model)
        return fake_llm

    settings = SimpleNamespace(
        llm=LLMConfig(
            _env_file=None, LLM_PROVIDER="openai", LLM_MODEL="main-model", LLM_FAST_MODEL="fast-model",
            LLM_SEARCH_MODEL="search-model", LLM_BASE_URL="", OPENAI_API_KEY="test-key", ANTHROPIC_API_KEY="",  # gitleaks:allow - fake key for a test config
        ),
        query=QueryConfig(
            _env_file=None, max_facts_in_reply=20, llm_temperature=0.0, classify_max_tokens=10,
            extract_topic_max_tokens=80, extract_date_range_max_tokens=20,
            extract_comparison_periods_max_tokens=60, synthesize_max_tokens=1200,
            general_knowledge_max_tokens=300, synthesize_max_attempts=3,
        ),
    )
    monkeypatch.setattr(helpers, "build_client", build)
    monkeypatch.setattr(helpers, "get_settings", lambda: settings)
    fake_llm.built = built
    fake_llm.settings = settings
    return fake_llm


# --- classify_message ---------------------------------------------------------------

@pytest.mark.parametrize("reply", ["WRITE_ACTION", "personal_question", " GENERAL_QUESTION\n", "UNCLEAR"])
async def test_classify_returns_a_known_label(llm, reply):
    llm.script(reply)
    assert await helpers.classify_message("hi", user_id=TEST_USER) == reply.strip().upper()
    assert llm.built == ["fast-model"]   # the cheap tier
    assert llm.calls[0].max_tokens == 10 and llm.calls[0].temperature == 0.0


async def test_classify_defaults_an_unknown_label_to_personal(llm):
    llm.script("MAYBE")
    assert await helpers.classify_message("hi", user_id=TEST_USER) == "PERSONAL_QUESTION"


async def test_classify_defaults_to_personal_when_the_provider_fails(llm, caplog):
    llm.script(RuntimeError("provider down"))
    assert await helpers.classify_message("hi", user_id=TEST_USER) == "PERSONAL_QUESTION"
    assert "classify_message failed" in caplog.text


async def test_fast_client_falls_back_to_the_main_model(llm):
    llm.settings.llm.fast_model = ""
    llm.script("UNCLEAR")
    await helpers.classify_message("hi", user_id=TEST_USER)
    assert llm.built == ["main-model"]


async def test_search_client_falls_back_to_the_main_model(llm):
    llm.settings.llm.search_model = ""
    helpers._search_client(TEST_USAGE)
    assert llm.built == ["main-model"]


# --- keyword extraction -------------------------------------------------------------

async def test_keywords_come_from_the_model_split_on_commas(llm):
    llm.script(" rent , landlord ,, ")
    assert await helpers.extract_topic_keywords("how much was the rent", user_id=TEST_USER) == ["rent", "landlord"]
    assert llm.built == ["main-model"]


async def test_none_means_no_model_keywords_but_capitalized_names_still_count(llm):
    llm.script("NONE")
    # "HDFC" and "Zomato" are names the model missed; "How" opens the question,
    # "July" is a calendar word - neither is a keyword.
    assert await helpers.extract_topic_keywords("How much did HDFC charge for Zomato in July", user_id=TEST_USER) == ["HDFC", "Zomato"]


async def test_capitalized_names_are_not_duplicated_case_insensitively(llm):
    llm.script("hdfc")
    assert await helpers.extract_topic_keywords("what did HDFC send me", user_id=TEST_USER) == ["hdfc"]


async def test_a_lone_capitalized_opening_word_is_not_a_keyword_but_a_two_word_name_is(llm):
    llm.script("NONE")
    assert await helpers.extract_topic_keywords("Compare my bills", user_id=TEST_USER) == []
    assert await helpers.extract_topic_keywords("Estate Planning emails?", user_id=TEST_USER) == ["Estate", "Planning"]


async def test_keyword_extraction_survives_a_provider_failure(llm, caplog):
    llm.script(TimeoutError("slow"))
    assert await helpers.extract_topic_keywords("what did Netflix charge", user_id=TEST_USER) == ["Netflix"]
    assert "topic keyword extraction failed" in caplog.text


# --- entity types -------------------------------------------------------------------

async def test_entity_types_keep_only_known_ontology_types(llm):
    llm.script("Transaction, Spaceship, Organization")
    assert await helpers.extract_relevant_entity_types("q", user_id=TEST_USER) == ["Transaction", "Organization"]
    assert "Transaction" in llm.calls[0].system   # the prompt lists the real ontology


@pytest.mark.parametrize("reply", ["", "none", RuntimeError("down")])
async def test_entity_types_are_empty_when_unsure_or_failing(llm, reply):
    llm.script(reply)
    assert await helpers.extract_relevant_entity_types("q", user_id=TEST_USER) == []


# --- date ranges --------------------------------------------------------------------

async def test_date_range_is_utc_and_end_inclusive(llm):
    llm.script("2026-07-01, 2026-08-03")
    assert await helpers.extract_date_range("between July 1 and August 3", user_id=TEST_USER) == (
        datetime(2026, 7, 1, tzinfo=UTC), datetime(2026, 8, 4, tzinfo=UTC),
    )
    assert "Today's date is" in llm.calls[0].system


@pytest.mark.parametrize("reply", ["NONE", "", "2026-07-01", "July, August", "a,b,c", ConnectionError()])
async def test_date_range_is_none_for_no_range_or_garbage(llm, reply):
    llm.script(reply)
    assert await helpers.extract_date_range("q", user_id=TEST_USER) is None


async def test_comparison_periods_are_parsed_in_question_order(llm):
    llm.script("this month,2026-11-01,2026-11-30,last month,2026-10-01,2026-10-31")
    assert await helpers.extract_comparison_periods("this month vs last month", user_id=TEST_USER) == (
        ("this month", datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC)),
        ("last month", datetime(2026, 10, 1, tzinfo=UTC), datetime(2026, 11, 1, tzinfo=UTC)),
    )
    assert llm.calls[0].max_tokens == 60


@pytest.mark.parametrize("reply", ["NONE", "", "a,2026-01-01,2026-01-02", "a,b,c,d,e,f", ValueError()])
async def test_comparison_periods_are_none_unless_two_valid_periods(llm, reply):
    llm.script(reply)
    assert await helpers.extract_comparison_periods("q", user_id=TEST_USER) is None


# --- general knowledge --------------------------------------------------------------

async def test_general_knowledge_uses_the_search_model_when_web_search_is_on(llm, monkeypatch):
    monkeypatch.setattr(helpers, "get_data_access_settings",
                        lambda: SimpleNamespace(feature_flags=SimpleNamespace(web_search_enabled=True)))
    llm.script("  Paris.  ")
    assert await helpers.answer_from_general_knowledge("capital of France?", user_id=TEST_USER) == "Paris."
    assert llm.built == ["search-model"]
    assert llm.calls[0].max_tokens == 300


async def test_general_knowledge_uses_the_fast_model_when_web_search_is_off(llm, monkeypatch):
    monkeypatch.setattr(helpers, "get_data_access_settings",
                        lambda: SimpleNamespace(feature_flags=SimpleNamespace(web_search_enabled=False)))
    llm.script("   ")
    assert await helpers.answer_from_general_knowledge("q", user_id=TEST_USER) == helpers.NOT_FOUND_MESSAGE
    assert llm.built == ["fast-model"]


# --- merge_search_results -----------------------------------------------------------

def _edge(uid, fact="f"):
    return EntityEdge(uuid=uid, group_id="g", source_node_uuid="a", target_node_uuid="b",
                      name="RELATES_TO", fact=fact, created_at=NOW)


def _node(uid):
    return EntityNode(uuid=uid, group_id="g", name=uid, created_at=NOW)


def _episode(uid):
    return EpisodicNode(uuid=uid, group_id="g", name=uid, content="c", source=EpisodeType.text,
                        source_description="d", created_at=NOW, valid_at=NOW)


def _community(uid):
    return CommunityNode(uuid=uid, group_id="g", name=uid, summary="s", created_at=NOW)


def test_merge_dedupes_by_uuid_and_keeps_every_kind():
    a = SearchResults(edges=[_edge("e1", "old")], nodes=[_node("n1")], episodes=[_episode("p1")])
    b = SearchResults(edges=[_edge("e1", "new"), _edge("e2")], nodes=[_node("n1"), _node("n2")],
                      episodes=[_episode("p2")], communities=[_community("c1")])
    merged = helpers.merge_search_results([a, b])
    assert [e.uuid for e in merged.edges] == ["e1", "e2"]
    assert merged.edges[0].fact == "new"   # later result wins
    assert [n.uuid for n in merged.nodes] == ["n1", "n2"]
    assert [p.uuid for p in merged.episodes] == ["p1", "p2"]
    # Regression: communities used to be dropped by the merge.
    assert [c.uuid for c in merged.communities] == ["c1"]


def test_merge_of_nothing_is_empty():
    merged = helpers.merge_search_results([])
    assert (merged.edges, merged.nodes, merged.episodes, merged.communities) == ([], [], [], [])


# --- answer shaping -----------------------------------------------------------------

def test_breakdown_sum_needs_every_bullet_to_end_in_a_count():
    assert helpers._bullet_breakdown_sum(["Automotive: 8", "Finance: 3 emails.", "Travel: 1 email"]) == 12
    assert helpers._bullet_breakdown_sum(["Automotive: 8", "From Sarah on August 7, 2026"]) is None
    assert helpers._bullet_breakdown_sum([]) is None


@pytest.mark.parametrize(("headline", "count", "expected"), [
    ("You had 4 HDFC transactions", 5, "You had 5 HDFC transactions"),
    ("You had 5 HDFC transactions", 5, "You had 5 HDFC transactions"),
    ("No count here", 3, "No count here"),
    ("You spent $40 on 12 May", 0, "You spent $40 on 12 May"),
])
def test_headline_count_trusts_the_bullets(headline, count, expected):
    assert helpers._reconcile_stated_count(headline, count) == expected


def test_structured_answer_renders_headline_bullets_and_caveat():
    raw = json.dumps({"headline": "You had 1 payment", "bullets": ["Paid Uber $12", "Paid Ola $3", " "],
                      "caveat": "Only October synced."})
    assert helpers._format_structured_answer(raw) == (
        "You had 2 payment\n• Paid Uber $12\n• Paid Ola $3\nOnly October synced."
    )


def test_structured_answer_uses_the_breakdown_sum_for_the_headline():
    raw = json.dumps({"headline": "You got 2 emails", "bullets": ["Automotive: 8", "Finance: 3"], "caveat": None})
    assert helpers._format_structured_answer(raw).splitlines()[0] == "You got 11 emails"


def test_structured_answer_accepts_a_markdown_fence():
    raw = '```json\n{"headline": "Yes", "bullets": [], "caveat": null}\n```'
    assert helpers._format_structured_answer(raw) == "Yes"


@pytest.mark.parametrize("raw", [
    "not json", "[1, 2]", '{"bullets": ["x"]}', '{"headline": "  "}', '{"headline": "NOT_FOUND", "bullets": []}',
])
def test_structured_answer_rejects_unusable_shapes(raw):
    assert helpers._format_structured_answer(raw) is None


def test_non_json_is_logged_by_length_only(caplog):
    helpers._format_structured_answer("Priya Shah owes you 400")
    assert "length=23" in caplog.text and "Priya" not in caplog.text


# --- grounding check ----------------------------------------------------------------

def test_an_invented_full_name_is_flagged():
    answer = "Your meetings:\n• Lunch with Priya Shah and Isabella Phillips"
    assert helpers._find_ungrounded_names(answer, ["Met Priya Shah on Monday"], [], [], []) == ["Isabella", "Phillips"]


def test_grounded_words_stopwords_plurals_and_lone_line_starters_pass():
    answer = (
        "Yes, Amara Chen emailed you.\n"
        "• Tentative to join\n"
        "There are two different Amara Chens on Monday\n"
        "You had OK news from Uber"
    )
    pool = (["Amara Chen wrote about the trip"], ["Uber: ride company"], ["msg"], ["community"])
    assert helpers._find_ungrounded_names(answer, *pool) == []


# --- synthesize_grounded_answer -----------------------------------------------------

def _answer(headline, bullets=(), caveat=None):
    return json.dumps({"headline": headline, "bullets": list(bullets), "caveat": caveat})


async def test_synthesis_with_no_context_returns_only_the_completeness_caveat(llm):
    assert await helpers.synthesize_grounded_answer("q", [], [], [], user_id=TEST_USER) is None
    assert await helpers.synthesize_grounded_answer("q", [], [], [], completeness_caveat="still importing", user_id=TEST_USER) == "still importing"
    assert llm.calls == []


async def test_synthesis_sends_numbered_sections_with_strict_json_schema(llm):
    llm.script(_answer("You paid Uber twice", ["Uber $12", "Uber $3"]))
    answer = await helpers.synthesize_grounded_answer(
        "uber spend?", ["Paid Uber $12", "Paid Uber $3"], ["Uber: ride company"], ["Receipt: thanks"],
        ["Rides: transport"], completeness_caveat="Only data from 2026-10-01 onward.",
        comparison_periods=[("this month", datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC))], user_id=TEST_USER
    )
    assert answer == "You paid Uber twice\n• Uber $12\n• Uber $3"
    call = llm.calls[0]
    assert call.prompt.startswith("Question: uber spend?\n\nFacts:\n1. Paid Uber $12\n2. Paid Uber $3")
    for section in ("Entities:\n1. Uber: ride company", "Messages:\n1. Receipt: thanks",
                    "Communities:\n1. Rides: transport", "Data completeness note:\nOnly data from 2026-10-01 onward."):
        assert section in call.prompt
    assert '"this month": 2026-11-01 to 2026-11-30' in call.system
    assert call.response_format["json_schema"]["strict"] is True
    assert call.max_tokens == 1200 and call.temperature == 0.0


async def test_synthesis_retries_empty_malformed_and_fabricated_answers(llm, caplog):
    llm.script("", "garbage", _answer("You met Isabella Phillips"), _answer("You met Priya Shah"))
    llm.settings.query.synthesize_max_attempts = 4
    answer = await helpers.synthesize_grounded_answer("who?", ["Met Priya Shah"], [], [], user_id=TEST_USER)
    assert answer == "You met Priya Shah"
    assert len(llm.calls) == 4
    assert "1 possible fabricated name" not in caplog.text   # two words were flagged, not one
    assert "2 possible fabricated name(s)" in caplog.text and "Isabella" not in caplog.text


async def test_synthesis_gives_up_after_the_attempt_budget(llm):
    llm.script(_answer("You met Isabella Phillips"))
    assert await helpers.synthesize_grounded_answer("who?", ["Met Priya Shah"], [], [], user_id=TEST_USER) is None
    assert len(llm.calls) == 3


async def test_synthesis_returns_none_when_the_provider_fails(llm, caplog):
    llm.script(RuntimeError("boom"))
    assert await helpers.synthesize_grounded_answer("q", ["fact"], [], [], user_id=TEST_USER) is None
    assert "synthesize_grounded_answer failed" in caplog.text


# --- alias expansion (Postgres) -----------------------------------------------------

async def test_no_keywords_never_touches_the_database(monkeypatch):
    monkeypatch.setattr(helpers, "db_manager", None)   # would crash if used
    assert await helpers.expand_keywords_with_aliases("u", []) == []


async def test_keywords_without_aliases_pass_through(pg, monkeypatch):
    monkeypatch.setattr(helpers, "db_manager", pg)
    user_id = await pg.user()
    assert await helpers.expand_keywords_with_aliases(user_id, ["Rent"]) == ["Rent"]


async def test_keywords_expand_to_their_whole_alias_cluster_for_this_user_only(pg, monkeypatch):
    monkeypatch.setattr(helpers, "db_manager", pg)
    me, other = await pg.user(), await pg.user()
    await pg.add(
        TopicAlias(user_id=me, canonical_topic="Team Offsite", alias="Team Offsite"),
        TopicAlias(user_id=me, canonical_topic="Team Offsite", alias="Lisbon offsite"),
        TopicAlias(user_id=me, canonical_topic="Car Loan", alias="Auto loan"),
        TopicAlias(user_id=other, canonical_topic="Lisbon Offsite", alias="Portugal trip"),
    )
    assert await helpers.expand_keywords_with_aliases(me, ["LISBON OFFSITE", "rent"]) == [
        "LISBON OFFSITE", "Lisbon offsite", "Team Offsite", "rent",
    ]
