"""/api/circle/* end to end through the real FastAPI app and real expertise_*
rows in a disposable Postgres: browsing, search-as-you-type suggestions, the
natural-language ask (LLM topic resolution faked, ranking real), moving a
person between circles and disputing a topic. Every route needs a session and
never shows another user's network."""
import asyncio
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from llm_gateway.usage import Feature, LLMUsage
from wi_common.tests.test_circle_serialize import _world
from wi_common.tests.test_web_live_db import client, live_db, requires_db, sign_in  # noqa: F401 - fixtures
from wi_web_service.circle import llm, ranking
from wi_web_service.config import get_settings

pytestmark = requires_db


@pytest.fixture
def world(live_db):  # noqa: F811
    """The serialize tests' world (five people, two topics, one disputed
    claim) for one owner, plus a second user with an empty network."""
    async def _build():
        async with live_db.factory() as s:
            uid = await _world(s)
            await s.commit()
            return uid
    owner = asyncio.run(_build())
    stranger = live_db.user(name="Stranger", phone_number="+918000000099")
    return SimpleNamespace(owner=owner, stranger=stranger.id, db=live_db)


@pytest.fixture
def owner(client, world):  # noqa: F811
    return sign_in(client, world.owner)


@pytest.fixture
def stranger(client, world):  # noqa: F811
    return sign_in(client, world.stranger)


@pytest.fixture
def llm_says(monkeypatch):
    """Fakes only the LLM topic-resolution call; returns the AsyncMock."""
    fake = AsyncMock(return_value="NONE")
    monkeypatch.setattr(ranking, "complete", fake)
    return fake


# --- signed out ---------------------------------------------------------------------

@pytest.mark.parametrize(("method", "path", "body"), [
    ("GET", "/api/circle/overview", None),
    ("GET", "/api/circle/topic/t-k8s/best", None),
    ("GET", "/api/circle/people", None),
    ("GET", "/api/circle/search?q=maya", None),
    ("POST", "/api/circle/ask", {"question": "who knows kubernetes"}),
    ("GET", "/api/circle/person/p-maya", None),
    ("POST", "/api/circle/person/p-maya/circle", {"circle": "family"}),
    ("POST", "/api/circle/person/p-maya/topic/t-k8s/dispute", {"disputed": True}),
])
def test_every_circle_route_needs_a_session(client, world, method, path, body):  # noqa: F811
    response = client.request(method, path, json=body)
    assert response.status_code == 401
    assert "Maya" not in response.text


# --- browsing -----------------------------------------------------------------------

def test_overview_is_the_signed_in_users_own_network(owner):
    overview = owner.get("/api/circle/overview").json()
    assert overview["total_people"] == 5 and overview["on_wi_count"] == 1


def test_another_user_sees_none_of_it(stranger):
    assert stranger.get("/api/circle/overview").json()["total_people"] == 0
    assert stranger.get("/api/circle/people").json() == {"people": [], "total": 0}
    assert stranger.get("/api/circle/person/p-maya").status_code == 404
    assert stranger.get("/api/circle/search", params={"q": "maya"}).json() == {"groups": []}


def test_people_are_filtered_by_circle_and_a_bad_circle_is_a_400(owner):
    work = owner.get("/api/circle/people", params={"circle": "work"}).json()
    assert [p["name"] for p in work["people"]] == ["Maya Rao", "Ravi Iyer"]

    response = owner.get("/api/circle/people", params={"circle": "enemies"})
    assert response.status_code == 400 and "circle must be one of" in response.json()["detail"]


def test_paging_and_choices_out_of_range_are_refused(owner):
    """Every query field is typed with a range or allowed values (CASA 5.1.1)."""
    page = owner.get("/api/circle/people", params={"limit": 100, "offset": 0}).json()
    assert page["total"] == 5 and len(page["people"]) == 5
    for params in ({"limit": 1000}, {"offset": -5}, {"sort": "name; drop"}, {"filter": "everyone"},
                   {"q": "x" * 101}, {"limit": "ten"}):
        assert owner.get("/api/circle/people", params=params).status_code == 422, params
    assert owner.get("/api/circle/search", params={"q": "x" * 101}).status_code == 422


def test_person_detail_and_a_missing_person(owner):
    assert owner.get("/api/circle/person/p-maya").json()["name"] == "Maya Rao"
    assert owner.get("/api/circle/person/p-nobody").status_code == 404


# --- best people for a topic ----------------------------------------------------------

def test_best_people_for_a_topic_ranks_and_hides_disputed_matches(owner):
    best = owner.get("/api/circle/topic/t-k8s/best").json()
    assert best["topic_label"] == "Kubernetes"
    # Ravi's only Kubernetes claim is disputed, so he is not offered
    assert [r["name"] for r in best["results"]] == ["Maya Rao"]


def test_an_unknown_topic_is_a_404(owner):
    assert owner.get("/api/circle/topic/t-nope/best").status_code == 404


def test_another_users_topic_is_a_404_not_its_label(stranger):
    response = stranger.get("/api/circle/topic/t-k8s/best")
    assert response.status_code == 404
    assert "Kubernetes" not in response.text


# --- search suggestions ---------------------------------------------------------------

def _groups(client, q):
    return {g["title"]: g["items"] for g in client.get("/api/circle/search", params={"q": q}).json()["groups"]}


def test_an_empty_search_offers_starting_points(owner):
    items = _groups(owner, "")["TRY"]
    assert items[0] == {"type": "filter", "value": "dormant", "label": "People I haven't talked to in 6 months", "sub": "2 people"}
    assert {"type": "group", "value": "unsorted", "label": "Not sorted yet", "sub": "1 people"} in items


def test_an_empty_search_with_everyone_sorted_has_no_unsorted_entry(owner, world):
    world.db.sql("UPDATE expertise_persons SET circle_override = 'community' WHERE id = 'p-ghost'")
    assert [i["value"] for i in _groups(owner, "  ")["TRY"]] == ["dormant", "community"]


def test_a_topic_word_suggests_the_topic(owner):
    assert _groups(owner, "kuber")["WHO KNOWS ABOUT"] == [
        {"type": "topic", "value": "t-k8s", "label": "Kubernetes", "sub": "ranked by expertise and closeness"},
    ]


def test_question_phrasing_is_stripped_before_topic_matching(owner):
    assert [i["value"] for i in _groups(owner, "Who knows about IVF?")["WHO KNOWS ABOUT"]] == ["t-ivf"]


def test_an_alias_matches_its_topic(owner, world):
    world.db.sql("""UPDATE expertise_topics SET aliases = '["k8s"]' WHERE id = 't-k8s'""")
    assert [i["value"] for i in _groups(owner, "k8s")["WHO KNOWS ABOUT"]] == ["t-k8s"]


def test_group_words_and_prefixes_suggest_circles(owner):
    assert _groups(owner, "colleague")["GROUPS"] == [{"type": "group", "value": "work", "label": "Work", "sub": "2 people"}]
    assert [i["value"] for i in _groups(owner, "fam")["GROUPS"]] == ["family"]


def test_filter_phrases_suggest_filters_with_counts(owner):
    assert _groups(owner, "lost touch")["FILTERS"] == [
        {"type": "filter", "value": "dormant", "label": "No contact in 6+ months", "sub": "2 people"},
    ]
    assert _groups(owner, "recent")["FILTERS"] == [
        {"type": "filter", "value": "active", "label": "Talked in the last 30 days", "sub": "3 people"},
    ]


def test_names_and_roles_suggest_people(owner):
    people = _groups(owner, "rao")["PEOPLE"]
    assert sorted(p["label"] for p in people) == ["Anu Rao", "Maya Rao"]
    maya = next(p for p in people if p["value"] == "p-maya")
    assert maya["sub"] == "Colleague · Work"
    ghost = _groups(owner, "ghost")["PEOPLE"][0]
    assert ghost["sub"] == "Contact · Not sorted yet"


def test_a_person_with_a_bad_last_contact_date_counts_as_dormant(owner, world):
    world.db.sql("""UPDATE expertise_persons SET relationship = '{"type": "friend", "last_interaction_at": "garbage"}' WHERE id = 'p-ghost'""")
    assert _groups(owner, "")["TRY"][0]["sub"] == "3 people"


# --- ask (natural language) -----------------------------------------------------------

def test_an_empty_question_is_a_400(owner, llm_says):
    assert owner.post("/api/circle/ask", json={"question": "   "}).status_code == 400
    llm_says.assert_not_awaited()


def test_ask_uses_the_resolved_topics_and_the_real_ranking(owner, llm_says):
    llm_says.return_value = "t-k8s=0.9, t-ivf=0.4"
    answer = owner.post("/api/circle/ask", json={"question": "who can help me run clusters"}).json()

    assert answer["matched"] is True and sorted(answer["topics"]) == ["IVF", "Kubernetes"]
    assert [r["name"] for r in answer["results"]] == ["Maya Rao", "Anu Rao"]
    assert answer["results"][0]["topic"] == "Kubernetes"
    # The model only ever sees this user's own catalog
    _system, prompt, _tokens = llm_says.await_args.args
    assert "t-k8s | Kubernetes" in prompt and "Question: who can help me run clusters" in prompt


def test_ask_ignores_made_up_ids_and_bad_weights_and_clamps_the_rest(owner, llm_says):
    llm_says.return_value = "t-made-up=0.9, t-k8s=lots, junk, t-ivf=7"
    answer = owner.post("/api/circle/ask", json={"question": "anything"}).json()
    assert answer["topics"] == ["IVF"]
    # t-ivf's weight of 7 is clamped to 1.0: Anu (0.65) outranks Maya (0.3)
    assert [r["name"] for r in answer["results"]] == ["Anu Rao", "Maya Rao"]


def test_ask_falls_back_to_label_matching_when_the_llm_fails(owner, llm_says):
    llm_says.side_effect = RuntimeError("provider down")
    answer = owner.post("/api/circle/ask", json={"question": "Anyone good with Kubernetes?"}).json()
    assert answer["matched"] is True and answer["topics"] == ["Kubernetes"]
    assert [r["name"] for r in answer["results"]] == ["Maya Rao"]


def test_ask_falls_back_to_aliases_too(owner, world, llm_says):
    world.db.sql("""UPDATE expertise_topics SET aliases = '["fertility"]' WHERE id = 't-ivf'""")
    answer = owner.post("/api/circle/ask", json={"question": "fertility advice"}).json()
    assert answer["topics"] == ["IVF"]


def test_ask_with_no_match_says_so(owner, llm_says):
    assert owner.post("/api/circle/ask", json={"question": "gardening"}).json() == {"matched": False, "topics": [], "results": []}


def test_ask_for_a_user_with_no_topics_never_calls_the_llm(stranger, llm_says):
    assert stranger.post("/api/circle/ask", json={"question": "kubernetes"}).json()["matched"] is False
    llm_says.assert_not_awaited()


def test_the_llm_never_sees_another_users_catalog(stranger, world, llm_says):
    from wi_common.db.models import ExpertiseTopic

    world.db.add(ExpertiseTopic(id="t-own", user_id=world.stranger, label="Sailing"))
    llm_says.return_value = "t-k8s=1.0"   # someone else's topic id
    answer = stranger.post("/api/circle/ask", json={"question": "kubernetes"}).json()
    assert answer == {"matched": False, "topics": [], "results": []}
    assert "Kubernetes" not in llm_says.await_args.args[1]


# --- changing circles and disputing ---------------------------------------------------

def test_moving_a_person_to_another_circle(owner, world):
    from wi_common.db.models import ExpertisePerson

    detail = owner.post("/api/circle/person/p-maya/circle", json={"circle": "friends"}).json()
    assert detail["circle"] == "friends" and detail["circle_source"] == "Set by you"
    assert world.db.get(ExpertisePerson, "p-maya").circle_override == "friends"


def test_an_unknown_circle_is_a_400(owner):
    assert owner.post("/api/circle/person/p-maya/circle", json={"circle": "enemies"}).status_code == 400


def test_nobody_can_move_someone_elses_contact(stranger, world):
    from wi_common.db.models import ExpertisePerson

    assert stranger.post("/api/circle/person/p-maya/circle", json={"circle": "family"}).status_code == 404
    assert stranger.post("/api/circle/person/p-nobody/circle", json={"circle": "family"}).status_code == 404
    assert world.db.get(ExpertisePerson, "p-maya").circle_override is None


def test_disputing_a_topic_marks_its_claims_and_undisputing_restores_them(owner, world):
    from wi_common.db.models import ExpertiseClaim

    detail = owner.post("/api/circle/person/p-maya/topic/t-k8s/dispute", json={"disputed": True}).json()
    k8s = next(t for t in detail["topics"] if t["topic"] == "Kubernetes")
    assert k8s["disputed"] is True and k8s["score"] is None
    assert {world.db.get(ExpertiseClaim, c).status for c in ("c-maya", "c-maya-weak")} == {"disputed"}
    assert owner.get("/api/circle/topic/t-k8s/best").json()["results"] == []

    owner.post("/api/circle/person/p-maya/topic/t-k8s/dispute", json={"disputed": False})
    assert world.db.get(ExpertiseClaim, "c-maya").status == "active"
    assert [r["name"] for r in owner.get("/api/circle/topic/t-k8s/best").json()["results"]] == ["Maya Rao"]


def test_disputing_needs_a_real_person_and_score(owner, stranger):
    assert owner.post("/api/circle/person/p-maya/topic/t-nope/dispute", json={"disputed": True}).status_code == 404
    assert owner.post("/api/circle/person/p-nobody/topic/t-k8s/dispute", json={"disputed": True}).status_code == 404


def test_nobody_can_dispute_someone_elses_contact(world, client):  # noqa: F811
    from wi_common.db.models import ExpertiseClaim

    sign_in(client, world.stranger)
    assert client.post("/api/circle/person/p-maya/topic/t-k8s/dispute", json={"disputed": True}).status_code == 404
    assert world.db.get(ExpertiseClaim, "c-maya").status == "active"


# --- demo accounts --------------------------------------------------------------------

@pytest.fixture
def demo_template(monkeypatch, world):
    monkeypatch.setattr(get_settings().app, "circle_demo_template_user_id", str(world.owner))
    monkeypatch.setattr(get_settings().app, "demo_phone_allowlist", "8000000077")


def test_a_demo_phone_shares_the_template_network(client, world, demo_template):  # noqa: F811
    demo = world.db.user(phone_number="+918000000077")
    assert sign_in(client, demo.id).get("/api/circle/overview").json()["total_people"] == 5


def test_a_demo_google_connection_shares_the_template_network(client, world, demo_template):  # noqa: F811
    from wi_common.db.models import GoogleConnection

    demo = world.db.user(phone_number="+918000000078")
    world.db.add(GoogleConnection(user_id=demo.id, google_subject_id="demo-sub", google_email="demo@example.test",
                                  encrypted_refresh_token="x", is_demo=True))
    assert sign_in(client, demo.id).get("/api/circle/overview").json()["total_people"] == 5


def test_an_ordinary_account_keeps_its_own_network_even_with_a_template(stranger, demo_template):
    assert stranger.get("/api/circle/overview").json()["total_people"] == 0


# --- the LLM call itself --------------------------------------------------------------

async def test_complete_uses_the_configured_fast_client_at_temperature_zero(monkeypatch):
    calls = []

    class FakeClient:
        def complete(self, *args):
            calls.append(args)
            return "t-k8s=1.0"

    built = []
    monkeypatch.setattr(llm, "build_client", lambda *a, **kwargs: built.append((a, kwargs)) or FakeClient())
    usage = LLMUsage(Feature.CIRCLE_SEARCH, uuid.uuid4())
    assert await llm.complete("system", "user", 300, usage=usage) == "t-k8s=1.0"
    assert calls == [("system", "user", 300, None, 0.0)]
    assert len(built) == 1 and built[0][1] == {"usage": usage}

