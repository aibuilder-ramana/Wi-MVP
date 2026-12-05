"""The demo Circle people-recommendation pipeline (recommendations/circle/),
step by step and end to end against a real Postgres, with the LLM scripted:
relevance gate, topic resolution (including junk the model sends back),
scored retrieval, reranking and same-name dedupe, the synthetic gap-fill that
writes people/topics/claims/evidence into the expertise tables, the external
fallback, evidence fetch, and the final structured write-up. Plus the
fail-safe wrapper in recommendations/__init__.py."""
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from llm_gateway.usage import Feature, LLMUsage
from wi_common.db.models import (
    ExpertiseClaim,
    ExpertiseClaimEvidence,
    ExpertisePerson,
    ExpertisePersonTopicScore,
    ExpertiseSourceObject,
    ExpertiseTopic,
)
from wi_super_root import demo as recommendations
from wi_super_root.demo import circle
from wi_super_root.demo.circle import llm as circle_llm
from wi_super_root.demo.circle import prompts
from wi_super_root.demo.circle.context import ExpertiseContext
from wi_super_root.demo.circle.steps import step01_classify_relevance as s01
from wi_super_root.demo.circle.steps import step02_resolve_topics as s02
from wi_super_root.demo.circle.steps import step04_rerank_candidates as s04
from wi_super_root.demo.circle.steps import step04b_suggest_external_fallback as s04b
from wi_super_root.demo.circle.steps import step04c_generate_synthetic_match as s04c
from wi_super_root.demo.circle.steps import step07_write_recommendation as s07
from wi_super_root.demo.result import RecommendationResult
from wi_super_root.tests._pg import add_user, bound_database, needs_db

EXPERTISE_TABLES = (ExpertiseTopic, ExpertisePerson, ExpertiseSourceObject, ExpertiseClaim,
                    ExpertiseClaimEvidence, ExpertisePersonTopicScore)
_LLM_MODULES = (s01, s02, s04b, s04c, s07)


class ScriptedLLM:
    """Answers by system prompt; an Exception value is raised instead."""

    def __init__(self, monkeypatch, template_user_id=""):
        self.answers: dict = {}
        self.calls: list = []
        for module in _LLM_MODULES:
            monkeypatch.setattr(module, "complete", self.complete)
        monkeypatch.setattr(s01, "get_settings", lambda: SimpleNamespace(
            demo=SimpleNamespace(expertise_template_user_id=template_user_id)))
        self.relevant(True)

    async def complete(self, system_prompt, user_prompt, max_tokens, response_format=None, *, usage):
        self.calls.append((system_prompt, user_prompt))
        answer = self.answers.get(system_prompt)
        if answer is None:
            raise AssertionError(f"unexpected LLM call: {system_prompt[:60]!r}")
        if isinstance(answer, Exception):
            raise answer
        return answer

    def relevant(self, yes):
        self.answers[prompts.CLASSIFY_RECOMMENDATION_SYSTEM_PROMPT] = json.dumps(
            {"decision": "YES" if yes else "NO", "reason": "test"})

    def asked(self, system_prompt):
        return [user for system, user in self.calls if system == system_prompt]


@pytest.fixture
def llm(monkeypatch):
    return ScriptedLLM(monkeypatch)


@pytest_asyncio.fixture
async def db():
    async with bound_database(*EXPERTISE_TABLES) as manager:
        yield manager


async def _seed_person(db, user_id, person_id, name, topic_id, expertise=0.9, confidence=0.9,
                       evidence_text=None, relationship=None, evidence_count=1):
    now = datetime.now(UTC)
    async with db.session() as session:
        if await session.get(ExpertiseTopic, topic_id) is None:
            session.add(ExpertiseTopic(id=topic_id, user_id=user_id, label=topic_id.replace("topic_", "").title(),
                                       aliases=[]))
        if await session.get(ExpertisePerson, person_id) is None:
            session.add(ExpertisePerson(id=person_id, user_id=user_id, name=name,
                                        relationship=relationship or {"type": "friend", "relationship_strength": 0.8},
                                        location={"city": "Pune"}))
        await session.flush()
        claim_ids = []
        if evidence_text:
            claim_id, source_id = f"c_{person_id}_{topic_id}", f"s_{person_id}_{topic_id}"
            session.add(ExpertiseClaim(id=claim_id, user_id=user_id, subject_type="person", subject_id=person_id,
                                       predicate="has_expertise", object_type="topic", object_id=topic_id,
                                       claim_role="direct", contribution_weight=1.0, confidence=0.9, status="active"))
            session.add(ExpertiseSourceObject(id=source_id, user_id=user_id, source_type="email", object_type="message",
                                              content=evidence_text, occurred_at=now - timedelta(days=3)))
            await session.flush()
            session.add(ExpertiseClaimEvidence(id=f"e_{person_id}_{topic_id}", user_id=user_id, claim_id=claim_id,
                                               source_object_id=source_id, evidence_type="first_person_experience",
                                               evidence_strength=0.8, evidence_span={"text": evidence_text}))
            claim_ids = [claim_id]
        session.add(ExpertisePersonTopicScore(
            id=f"pts_{person_id}_{topic_id}", user_id=user_id, person_id=person_id, topic_id=topic_id,
            expertise_kind="durable", claim_ids=claim_ids, expertise_score=expertise, confidence=confidence,
            direct_evidence_score=0.8, peer_evidence_score=0.0, public_evidence_score=0.0,
            source_diversity_score=0.3, recency_score=0.9, evidence_count=evidence_count,
        ))


async def _count(db, model):
    async with db.session() as session:
        return (await session.execute(select(func.count()).select_from(model))).scalar_one()


# --- end to end -------------------------------------------------------------------------

@needs_db
async def test_people_with_scored_expertise_are_recommended_with_their_reasons(db, llm):
    user_id = await add_user(db)
    await _seed_person(db, user_id, "p1", "Asha Rao", "topic_visa", evidence_text="Got my H1B last year")
    await _seed_person(db, user_id, "p2", "Ravi K", "topic_visa", expertise=0.7)
    await _seed_person(db, user_id, "p3", "Low Conf", "topic_visa", confidence=0.3)     # below the floor
    await _seed_person(db, user_id, "p4", "No Evidence", "topic_visa", evidence_count=0)
    llm.answers[prompts.TOPIC_RESOLUTION_SYSTEM_PROMPT] = " topic_visa=0.9, topic_nope=1, topic_visa=abc, junk "
    llm.answers[prompts.WRITE_RECOMMENDATION_SYSTEM_PROMPT] = json.dumps({"people": [
        {"name": "Asha Rao", "reason": "Went through an H1B recently."},
        {"name": "Ravi K", "reason": "Knows the process."},
    ]})

    result = await circle.get_recommendation_result(user_id, "who can help with my visa?")

    assert result.kind == "circle_people"
    assert result.addendum == "1. *Asha Rao* - Went through an H1B recently.\n2. *Ravi K* - Knows the process."
    assert [(f["person"].name, f["reason"]) for f in result.finalists] == [
        ("Asha Rao", "Went through an H1B recently."), ("Ravi K", "Knows the process.")]
    pack = json.loads(llm.asked(prompts.WRITE_RECOMMENDATION_SYSTEM_PROMPT)[0])
    assert pack["resolved_topics"] == ["topic_visa"]
    asha = pack["recommendations"][0]
    assert asha["location"] == "Pune" and asha["relationship"] == "friend"
    assert asha["evidence"][0]["text"] == "Got my H1B last year"
    assert "Topic catalog:\ntopic_visa | Visa |" in llm.asked(prompts.TOPIC_RESOLUTION_SYSTEM_PROMPT)[0]


@needs_db
async def test_an_irrelevant_question_never_touches_the_database(llm, monkeypatch):
    llm.relevant(False)

    def no_db():
        raise AssertionError("the database must not be queried")

    monkeypatch.setattr(s02.db_manager, "session", no_db)
    assert await circle.get_recommendation_result(uuid.uuid4(), "what's 2+2?") == RecommendationResult()


async def test_a_failed_relevance_check_counts_as_not_relevant(llm):
    llm.answers[prompts.CLASSIFY_RECOMMENDATION_SYSTEM_PROMPT] = "not json"
    ctx = ExpertiseContext(user_id=uuid.uuid4(), question="q")
    await s01.ClassifyRelevance().run(ctx)
    assert ctx.is_relevant is False and ctx.addendum == ""


async def test_the_template_account_replaces_the_asking_user(monkeypatch):
    template = uuid.uuid4()
    llm = ScriptedLLM(monkeypatch, template_user_id=str(template))
    ctx = ExpertiseContext(user_id=uuid.uuid4(), question="q")
    await s01.ClassifyRelevance().run(ctx)
    assert ctx.user_id == template and ctx.is_relevant is True and ctx.addendum is None
    assert llm.calls[0][1] == "q"


@needs_db
async def test_nobody_in_the_network_grows_it_with_synthetic_people(db, llm):
    user_id = await add_user(db)
    await _seed_person(db, user_id, "per_existing", "Meera", "topic_cooking")
    llm.answers[prompts.TOPIC_RESOLUTION_SYSTEM_PROMPT] = "NONE"
    llm.answers[prompts.SYNTHESIZE_PERSON_MATCH_SYSTEM_PROMPT] = json.dumps({
        "topic_label": "Visa Help", "topic_aliases": ["immigration", " "],
        "people": [
            {"mode": "NEW", "person": "Priya Sharma", "kind": "DURABLE", "reason": "Immigration lawyer."},
            {"mode": "EXISTING", "person": "per_existing", "kind": "SITUATIONAL", "reason": "Just moved abroad."},
            {"mode": "NEW", "person": "priya sharma", "kind": "DURABLE", "reason": "duplicate name"},
        ],
    })
    llm.answers[prompts.WRITE_RECOMMENDATION_SYSTEM_PROMPT] = json.dumps({"people": [
        {"name": "Priya Sharma", "reason": "Immigration lawyer."}, {"name": "Meera", "reason": "Moved abroad."}]})

    result = await circle.get_recommendation_result(user_id, "who can help with my visa?")

    assert result.kind == "circle_people" and [f["person"].name for f in result.finalists] == ["Priya Sharma", "Meera"]
    async with db.session() as session:
        topic = await session.get(ExpertiseTopic, "topic_visa_help")
        claims = (await session.execute(select(ExpertiseClaim).order_by(ExpertiseClaim.predicate))).scalars().all()
        priya = (await session.execute(select(ExpertisePerson).where(ExpertisePerson.name == "Priya Sharma"))).scalars().one()
    assert topic.label == "Visa Help" and topic.aliases == ["immigration"]
    assert [(c.predicate, c.object_id) for c in claims] == [
        ("has_experience", "topic_visa_help"), ("has_expertise", "topic_visa_help")]
    assert priya.relationship["type"] == "community_contact"
    # The evidence written for the new claims is what the write-up is given.
    pack = json.loads(llm.asked(prompts.WRITE_RECOMMENDATION_SYSTEM_PROMPT)[0])
    assert pack["recommendations"][0]["evidence"][0]["text"] == "Immigration lawyer."
    assert pack["resolved_topics"] == ["topic_visa_help"]


@needs_db
async def test_a_synthetic_match_reuses_an_existing_topic_and_person_by_name(db, llm):
    user_id = await add_user(db)
    await _seed_person(db, user_id, "per_old", "Priya Sharma", "topic_travel_planning")
    async with db.session() as session:
        (await session.get(ExpertiseTopic, "topic_travel_planning")).label = "Travel Planning"
    ctx = ExpertiseContext(user_id=user_id, question="planning a trip to Bali")
    llm.answers[prompts.SYNTHESIZE_PERSON_MATCH_SYSTEM_PROMPT] = json.dumps({
        "topic_label": "travel planning", "topic_aliases": [],
        "people": [{"mode": "NEW", "person": "PRIYA SHARMA", "kind": "SITUATIONAL", "reason": "Went to Bali."}],
    })
    await s04c.GenerateSyntheticMatch().run(ctx)
    assert ctx.resolved_topics == [{"topic_id": "topic_travel_planning", "weight": 1.0}]
    assert [f["person"].id for f in ctx.finalists] == ["per_old"]
    assert await _count(db, ExpertisePerson) == 1 and await _count(db, ExpertiseTopic) == 1


@needs_db
async def test_a_topic_id_collision_reuses_the_existing_row(db, llm):
    """The label lookup misses (different label) but the slugged id already
    exists - the unique violation is recovered from, not fatal."""
    user_id = await add_user(db)
    async with db.session() as session:
        session.add(ExpertiseTopic(id="topic_travel_planning", user_id=user_id, label="Trips", aliases=[]))
    ctx = ExpertiseContext(user_id=user_id, question="vietnam trip")
    llm.answers[prompts.SYNTHESIZE_PERSON_MATCH_SYSTEM_PROMPT] = json.dumps({
        "topic_label": "Travel Planning", "topic_aliases": [],
        "people": [{"mode": "NEW", "person": "Tran", "kind": "DURABLE", "reason": "Lives in Hanoi."}],
    })
    await s04c.GenerateSyntheticMatch().run(ctx)
    assert ctx.resolved_topics[0]["topic_id"] == "topic_travel_planning"
    assert [f["person"].name for f in ctx.finalists] == ["Tran"]


@needs_db
async def test_an_already_resolved_topic_is_used_for_synthetic_people(db, llm):
    user_id = await add_user(db)
    async with db.session() as session:
        session.add(ExpertiseTopic(id="topic_tax", user_id=user_id, label="Tax", aliases=[]))
    ctx = ExpertiseContext(user_id=user_id, question="tax help", resolved_topics=[{"topic_id": "topic_tax", "weight": 0.8}])
    llm.answers[prompts.SYNTHESIZE_PERSON_MATCH_SYSTEM_PROMPT] = json.dumps({
        "topic_label": "", "topic_aliases": [],
        "people": [{"mode": "EXISTING", "person": "per_ghost", "kind": "DURABLE", "reason": "x"},   # not in roster
                   {"mode": "NEW", "person": "Kiran", "kind": "DURABLE", "reason": "CA by profession."}],
    })
    await s04c.GenerateSyntheticMatch().run(ctx)
    assert [f["person"].name for f in ctx.finalists] == ["Kiran"]
    async with db.session() as session:
        claim = (await session.execute(select(ExpertiseClaim))).scalars().one()
    assert claim.object_id == "topic_tax" and claim.object_value == "topic_tax"


@needs_db
@pytest.mark.parametrize("people", [
    [],
    [{"mode": "NEW", "person": "", "kind": "DURABLE", "reason": "x"}],
    [{"mode": "NEW", "person": "A", "kind": "LEGENDARY", "reason": "x"}],
    [{"mode": "NEW", "person": "A", "kind": "DURABLE", "reason": ""}],
    [{"mode": "NEW", "person": "per_1 | Someone", "kind": "DURABLE", "reason": "echoed roster line"}],
])
async def test_unusable_synthetic_people_fall_back_to_an_outside_suggestion(db, llm, people):
    user_id = await add_user(db)
    llm.answers[prompts.TOPIC_RESOLUTION_SYSTEM_PROMPT] = "NONE"
    llm.answers[prompts.SYNTHESIZE_PERSON_MATCH_SYSTEM_PROMPT] = json.dumps(
        {"topic_label": "Plumbing", "topic_aliases": [], "people": people})
    llm.answers[prompts.SUGGEST_EXTERNAL_FALLBACK_SYSTEM_PROMPT] = "  Try UrbanCompany for a plumber.  "
    result = await circle.get_recommendation_result(user_id, "need a plumber")
    assert result == RecommendationResult(addendum="Try UrbanCompany for a plumber.", kind="circle_external")
    assert await _count(db, ExpertisePerson) == 0


@needs_db
async def test_no_topic_label_and_nothing_resolved_writes_nothing(db, llm):
    user_id = await add_user(db)
    ctx = ExpertiseContext(user_id=user_id, question="q")
    llm.answers[prompts.SYNTHESIZE_PERSON_MATCH_SYSTEM_PROMPT] = json.dumps({
        "topic_label": " ", "topic_aliases": [],
        "people": [{"mode": "NEW", "person": "A", "kind": "DURABLE", "reason": "r"}]})
    await s04c.GenerateSyntheticMatch().run(ctx)
    assert ctx.finalists == [] and await _count(db, ExpertisePerson) == 0


@needs_db
async def test_a_broken_synthetic_reply_is_logged_and_leaves_no_finalists(db, llm):
    user_id = await add_user(db)
    ctx = ExpertiseContext(user_id=user_id, question="q")
    llm.answers[prompts.SYNTHESIZE_PERSON_MATCH_SYSTEM_PROMPT] = "{not json"
    await s04c.GenerateSyntheticMatch().run(ctx)
    assert ctx.finalists == []


async def test_synthetic_match_is_skipped_when_finalists_exist():
    ctx = ExpertiseContext(user_id=uuid.uuid4(), question="q", finalists=[{"person": "x"}])
    await s04c.GenerateSyntheticMatch().run(ctx)          # no LLM / DB configured: would fail if it ran
    await s04b.SuggestExternalFallback().run(ctx)
    assert ctx.addendum is None


def test_topic_ids_from_labels():
    assert s04c._slugify_topic_id("  Travel & Visa Planning! ") == "topic_travel_visa_planning"
    # A label with no ASCII letters must still get a distinct id, not a shared "topic_".
    hindi = s04c._slugify_topic_id("यात्रा")
    assert hindi.startswith("topic_") and len(hindi) == len("topic_") + 8
    assert hindi != s04c._slugify_topic_id("यात्रा")


async def test_a_failed_external_fallback_adds_nothing(llm):
    llm.answers[prompts.SUGGEST_EXTERNAL_FALLBACK_SYSTEM_PROMPT] = RuntimeError("llm down")
    ctx = ExpertiseContext(user_id=uuid.uuid4(), question="q")
    await s04b.SuggestExternalFallback().run(ctx)
    assert ctx.addendum == "" and ctx.addendum_kind is None


# --- topic resolution edge cases ------------------------------------------------------------

@needs_db
async def test_topic_resolution_clamps_weights_and_survives_llm_failure(db, llm):
    user_id = await add_user(db)
    async with db.session() as session:
        session.add(ExpertiseTopic(id="topic_a", user_id=user_id, label="A", aliases=["alpha"]))
        session.add(ExpertiseTopic(id="topic_b", user_id=user_id, label="B", aliases=[]))
    ctx = ExpertiseContext(user_id=user_id, question="q")
    llm.answers[prompts.TOPIC_RESOLUTION_SYSTEM_PROMPT] = "topic_a=1.7, topic_b=-2"
    await s02.ResolveTopics().run(ctx)
    assert ctx.resolved_topics == [{"topic_id": "topic_a", "weight": 1.0}, {"topic_id": "topic_b", "weight": 0.0}]

    ctx = ExpertiseContext(user_id=user_id, question="q")
    llm.answers[prompts.TOPIC_RESOLUTION_SYSTEM_PROMPT] = RuntimeError("timeout")
    await s02.ResolveTopics().run(ctx)
    assert ctx.resolved_topics == []

    ctx = ExpertiseContext(user_id=user_id, question="q")
    llm.answers[prompts.TOPIC_RESOLUTION_SYSTEM_PROMPT] = "   "
    await s02.ResolveTopics().run(ctx)
    assert ctx.resolved_topics == []


# --- reranking (pure) -------------------------------------------------------------------------

def _score(expertise, confidence=0.9, topic="t"):
    return SimpleNamespace(expertise_score=expertise, confidence=confidence, recency_score=0.5,
                           source_diversity_score=0.5, topic_id=topic, expertise_kind="durable")


def _candidate(name, *scores, relationship=None):
    return {"person": SimpleNamespace(name=name, relationship=relationship), "matched_scores": list(scores)}


async def test_rerank_keeps_the_best_of_same_named_people_and_caps_at_three():
    ctx = ExpertiseContext(user_id=uuid.uuid4(), question="q", candidates=[
        _candidate("Asha", (_score(0.5), 1.0)),
        _candidate(" asha ", (_score(0.9), 1.0), relationship={"relationship_strength": 1.0, "reachability": 1.0}),
        _candidate("Ravi", (_score(0.6), 1.0)),
        _candidate("Multi", (_score(0.6, topic="a"), 1.0), (_score(0.6, topic="b"), 1.0), (_score(0.6, topic="c"), 1.0)),
        _candidate("Low", (_score(0.1), 0.2)),
    ])
    await s04.RerankCandidates().run(ctx)
    names = [f["person"].name for f in ctx.finalists]
    assert names == [" asha ", "Multi", "Ravi"]
    multi = ctx.finalists[1]
    ravi = ctx.finalists[2]
    assert multi["overall_score"] - ravi["overall_score"] == pytest.approx(0.10)   # 2 extra topics x 0.05


# --- write-up ------------------------------------------------------------------------------------

@pytest.mark.parametrize("answer", [RuntimeError("llm down"), "not json", json.dumps({"people": []})])
async def test_a_failed_or_empty_write_up_adds_nothing(llm, answer):
    llm.answers[prompts.WRITE_RECOMMENDATION_SYSTEM_PROMPT] = answer
    ctx = ExpertiseContext(user_id=uuid.uuid4(), question="q", context_pack={})
    await s07.WriteRecommendation().run(ctx)
    assert ctx.addendum == "" and ctx.addendum_kind is None


# --- the fail-safe wrapper and the LLM helper ---------------------------------------------------------

@pytest.fixture
def sources(monkeypatch):
    flags = SimpleNamespace(circle_recommendations_enabled=True, expert_recommendations_enabled=True)
    state = SimpleNamespace(flags=flags,
                            circle=RecommendationResult(addendum="c", kind="circle_people"),
                            expert=RecommendationResult(addendum="e", kind="expert"))

    async def circle_result(user_id, body, **_):
        if isinstance(state.circle, Exception):
            raise state.circle
        return state.circle

    async def expert_result(user_id, body, **_):
        if isinstance(state.expert, Exception):
            raise state.expert
        return state.expert

    monkeypatch.setattr(recommendations, "get_data_access_settings", lambda: SimpleNamespace(feature_flags=flags))
    monkeypatch.setattr(recommendations, "get_recommendation_result", circle_result)
    monkeypatch.setattr(recommendations, "get_expert_result", expert_result)
    return state


async def test_both_sources_are_returned_in_order(sources):
    assert [r.kind for r in await recommendations.compute_recommendation(uuid.uuid4(), "q")] == ["circle_people", "expert"]


async def test_a_disabled_or_failing_source_is_dropped(sources):
    sources.flags.circle_recommendations_enabled = False
    sources.expert = RuntimeError("expert backend down")
    assert await recommendations.compute_recommendation(uuid.uuid4(), "q") == []
    sources.flags.circle_recommendations_enabled = True
    sources.circle = RuntimeError("db down")
    sources.flags.expert_recommendations_enabled = False
    assert await recommendations.compute_recommendation(uuid.uuid4(), "q") == []


async def test_a_source_with_nothing_to_say_is_dropped(sources):
    sources.circle = RecommendationResult()
    assert [r.kind for r in await recommendations.compute_recommendation(uuid.uuid4(), "q")] == ["expert"]


async def test_the_circle_llm_helper_uses_the_fast_model_and_configured_temperature(monkeypatch):
    built, completed = [], []

    class Client:
        def complete(self, *args):
            completed.append(args)
            return "YES"

    settings = SimpleNamespace(
        llm=SimpleNamespace(provider="openai", model="big", fast_model="", api_key="k", base_url="u"),
        query=SimpleNamespace(llm_temperature=0.3))
    monkeypatch.setattr(circle_llm, "get_settings", lambda: settings)
    monkeypatch.setattr(circle_llm, "build_client", lambda *a, **_kwargs: built.append(a) or Client())
    assert await circle_llm.complete(
        "sys", "user", 50, {"type": "json_object"}, usage=LLMUsage(Feature.CIRCLE_SEARCH, uuid.uuid4()),
    ) == "YES"
    assert built == [("openai", "big", "k", "u")]
    assert completed == [("sys", "user", 50, {"type": "json_object"}, 0.3)]


async def test_already_decided_circle_skips_its_relevance_call(llm, monkeypatch):
    """The criticality gate already decided: no YES/NO model call here."""
    llm.relevant(False)                       # would say NO if it were asked
    monkeypatch.setattr(s01.get_settings().demo, "expertise_template_user_id", "")
    ctx = ExpertiseContext(user_id=uuid.uuid4(), question="who can help with my visa?", is_relevant=True)
    await s01.ClassifyRelevance().run(ctx)
    assert llm.asked(prompts.CLASSIFY_RECOMMENDATION_SYSTEM_PROMPT) == [] and ctx.addendum is None
