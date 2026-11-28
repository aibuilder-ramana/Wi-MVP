"""Where the user lives (area + city + country only), what Wi knows about
them in every prompt, and the richer research answer (videos, titled
sources)."""
import json
import uuid
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage

from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.tools import location_tool
from wi_super_root.clarify import readiness
from wi_super_root.clarify import router as research_turn
from wi_super_root.research import answer as _research
from wi_super_root.research import exa as _exa
from wi_super_root.user import location as _location
from wi_super_root.user.location import Location
from wi_super_root.user.profile import UserProfile

USER = uuid.uuid4()


# ------------------------------------------------- never a street or house number

@pytest.mark.parametrize("raw,expected", [
    ("HSR Layout", "HSR Layout"),
    ("#42, 5th Cross, HSR Layout", "HSR Layout"),
    ("Flat 4B, Prestige Lakeside, Whitefield", "Prestige Lakeside, Whitefield"),
    ("No. 12, 100 Feet Road, Indiranagar 560038", "Indiranagar"),
    ("House 22, Sector 15", "Sector 15"),          # a Noida/Gurgaon area name stays
    ("B-12, Koramangala", "Koramangala"),
    ("  ", None),
])
def test_street_level_detail_is_removed(raw, expected):
    assert _location.clean(raw) == expected


def test_a_location_needs_a_city_and_drops_a_repeated_area():
    assert _location.build("HSR Layout", "", "India") is None
    assert _location.build("Bangalore", "Bangalore", "India") == Location(None, "Bangalore", "India")
    assert _location.build("HSR Layout", "Bangalore", "India").label == "HSR Layout, Bangalore, India"


async def test_set_location_saves_area_city_country(monkeypatch):
    saved = []

    async def save(user_id, location):
        saved.append((user_id, location))
        return True

    monkeypatch.setattr(location_tool, "save_location", save)
    config = {"configurable": {"user_id": USER}}
    reply = await location_tool.set_location.coroutine(city="Bangalore", config=config, area="#12, HSR Layout", country="India")
    assert saved == [(USER, Location("HSR Layout", "Bangalore", "India"))] and "HSR Layout, Bangalore, India" in reply
    assert "ask the user" in await location_tool.set_location.coroutine(city=" ", config=config)


class _Model:
    def __init__(self, reply):
        self.reply = reply

    def complete(self, *a, **k):
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


@pytest.mark.parametrize("model_reply,expected", [
    ('{"area": "HSR Layout", "city": "Bangalore", "country": "India", "quote": "HSR layout, blr"}',
     Location("HSR Layout", "Bangalore", "India")),
    ('{"area": "Koramangala", "city": "Bangalore", "country": "India", "quote": "Koramangala"}', None),  # not in the reply
    ('{"city": null}', None),
    ("not json", None),
    (RuntimeError("down"), None),
])
async def test_a_location_is_taken_from_a_reply_only_with_proof(monkeypatch, model_reply, expected):
    monkeypatch.setattr(_location, "fast_client", lambda usage: _Model(model_reply))
    assert await _location.extract("we're in HSR layout, blr. budget 20k", USER) == expected


# ------------------------------------------------------- the user in every prompt

def test_the_profile_lists_what_wi_knows():
    profile = UserProfile(Location("HSR Layout", "Bangalore", "India"), "Asia/Kolkata", "Backend engineer")
    assert profile.text() == "Lives in: HSR Layout, Bangalore, India\nTime zone: Asia/Kolkata\nWork: Backend engineer"
    assert UserProfile().text() == ""


def test_the_agent_prompt_has_the_user_or_asks_for_their_area_first():
    known = graph_module.about_the_user("Lives in: HSR Layout, Bangalore, India")
    assert "Lives in: HSR Layout, Bangalore, India" in known and "set_location" not in known
    unknown = graph_module.about_the_user("")
    assert "ask for their area and city" in unknown and "never a street or house number" in unknown
    assert "set_location" in unknown


async def test_the_profile_reaches_the_agent_state(monkeypatch):
    seen = {}

    class Graph:
        async def ainvoke(self, state, config):
            seen.update(state)
            return {"messages": [HumanMessage("x"), AIMessage("ok")]}

    async def none(*a):
        return None

    async def tz(*a):
        return "Asia/Kolkata", "phone"

    async def load(user_id, tz_name):
        return UserProfile(Location(None, "Pune", "India"), tz_name)

    async def passthrough(*a):
        return research_turn.PASS

    monkeypatch.setattr(graph_module, "get_agent_graph", lambda include_nudges=False: Graph())
    monkeypatch.setattr(graph_module, "describe_single_pending_action", none)
    monkeypatch.setattr(graph_module, "resolve_timezone", tz)
    monkeypatch.setattr(graph_module.user_profile, "load", load)
    monkeypatch.setattr(graph_module.research_turn, "handle", passthrough)
    await graph_module.ainvoke_agent(USER, "910000000000", "hi")
    assert seen["profile"] == "Lives in: Pune, India\nTime zone: Asia/Kolkata"


# -------------------------------------------- asking for location, then keeping it

def test_readiness_marks_a_question_about_where_the_user_is():
    raw = json.dumps({"kind": "request", "factors": [
        {"name": "your area", "blocking": True, "source": None, "quote": None,
         "question": "Which area and city are you in?", "user_location": True},
    ]})
    check = readiness.parse(raw, "find me a good dentist", "")
    assert check.asks_location and check.missing[0].user_location


def test_a_known_location_comes_from_the_profile():
    raw = json.dumps({"kind": "request", "factors": [
        {"name": "your area", "blocking": True, "source": "profile", "quote": "HSR Layout, Bangalore",
         "question": "Where?", "user_location": True},
    ]})
    assert readiness.parse(raw, "find me a good dentist", "Lives in: HSR Layout, Bangalore, India").ready


class FakeGraph:
    def __init__(self):
        self.messages = []

    async def aget_state(self, config):
        return SimpleNamespace(values={"messages": list(self.messages)})

    async def aupdate_state(self, config, values):
        self.messages.extend(values["messages"])


async def test_the_answer_to_where_are_you_is_saved_and_used(monkeypatch):
    saved, researched = [], []
    world = {"check": readiness.Readiness("request", (
        readiness.Factor("your area", True, "Which area and city are you in?", False, user_location=True),
    ))}

    async def check(message, earlier, profile, *, user_id):
        return world["check"]

    async def answers(question, message, user_id):
        return True

    async def extract(reply, user_id):
        return Location("HSR Layout", "Bangalore", "India")

    async def save(user_id, location):
        saved.append(location)
        return True

    async def critical(prompt, context):
        return research_turn.criticality_client.Verdict("r", "ok", "critical", 0.9)

    async def research(question, details, user_id):
        researched.append((question, details))
        return "answer"

    monkeypatch.setattr(research_turn.get_settings().agent, "clarify_first", "all")
    monkeypatch.setattr(research_turn.criticality_gate, "active", lambda: True)
    monkeypatch.setattr(research_turn.readiness, "check", check)
    monkeypatch.setattr(_research, "answers_clarification", answers)
    monkeypatch.setattr(_location, "extract", extract)
    monkeypatch.setattr(_location, "save_location", save)
    monkeypatch.setattr(research_turn.criticality_client, "classify", critical)
    monkeypatch.setattr(_research, "research", research)

    graph = FakeGraph()
    first = await research_turn.handle(graph, USER, "91", "find me a good dentist", UserProfile(timezone="Asia/Kolkata"))
    assert "Which area and city are you in?" in first.reply.messages[0].text
    assert _research.pending_mark(graph.messages)["needs_location"] is True

    await research_turn.handle(graph, USER, "91", "HSR layout, blr", UserProfile(timezone="Asia/Kolkata"))
    assert saved == [Location("HSR Layout", "Bangalore", "India")]
    assert researched[0][0] == "find me a good dentist"
    assert "about the user: Lives in: HSR Layout, Bangalore, India; Time zone: Asia/Kolkata" in researched[0][1]


# ------------------------------------------------------ videos and titled sources

def _r(n, url=None, title=None):
    return _exa.ExaResult(url or f"https://example.com/{n}", title or f"Post {n}", None, "text")


def test_the_answer_lists_videos_then_titled_sources():
    videos = [_r(1, "https://www.youtube.com/watch?v=abc", "Japan with kids: 7 days"), _r(2, "https://youtu.be/xyz", "x" * 90)]
    text = _research.with_source_links("Book flights [1].", [_r(1)], videos)
    assert text == (
        "Book flights [1].\n\n"
        "*Watch*\n▶ Japan with kids: 7 days\nhttps://www.youtube.com/watch?v=abc\n▶ " + "x" * 69 + "…\nhttps://youtu.be/xyz\n\n"
        "*Sources*\n[1] Post 1\nhttps://example.com/1"
    )


async def test_videos_come_from_youtube_only_and_never_break_the_answer(monkeypatch):
    calls = []

    async def search(query, **kwargs):
        calls.append(kwargs.get("include_domains"))
        return [_r(1, "https://www.youtube.com/channel/abc"), _r(2, "https://www.youtube.com/watch?v=1"),
                _r(3, "https://youtu.be/2"), _r(4, "https://www.youtube.com/watch?v=3")]

    monkeypatch.setattr(_research.get_settings().agent, "exa_api_key", "k")
    monkeypatch.setattr(_research._exa, "search", search)
    found = await _research._videos("japan with kids", "IN", USER)
    assert calls == [["youtube.com"]]
    assert [v.url for v in found] == [                      # candidates for the writer; a channel page isn't a video
        "https://www.youtube.com/watch?v=1", "https://youtu.be/2", "https://www.youtube.com/watch?v=3",
    ]
    assert await _research._videos(None, "IN", USER) == []

    async def broken(query, **kwargs):
        raise _exa.ExaUnavailable("down")

    monkeypatch.setattr(_research._exa, "search", broken)
    assert await _research._videos("x", "IN", USER) == []


async def test_exa_can_be_limited_to_one_site(monkeypatch):
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"results": []})

    monkeypatch.setattr(_exa, "ensure_within_budget", lambda: None)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await _exa.search("q", api_key="k", num_results=2, usage=_research.LLMUsage(_research.Feature.AGENT_RESEARCH, USER),
                          client=client, include_domains=["youtube.com"])
    assert seen["includeDomains"] == ["youtube.com"]


def test_the_writer_has_the_safety_and_fit_rules():
    prompt = _research._WRITE_PROMPT
    for rule in ("warning signs that need urgent care", "only source is its own website", "never copy a phone number",
                 "fits THEIR constraints", "*Cost*", "Bold only the first few words"):
        assert rule in prompt


# -------------------------------------------------- fixes from the live review

def test_the_writer_picks_videos_and_its_choice_line_is_removed():
    videos = [_r(1, "https://youtu.be/a", "Ad: best spine surgeons"), _r(2, "https://youtu.be/b", "Desk workers: fix back pain")]
    answer, chosen = _research.choose_videos("*Steps*\n1. Do it.\n\nVIDEOS: V2", videos)
    assert answer == "*Steps*\n1. Do it." and [v.url for v in chosen] == ["https://youtu.be/b"]
    assert _research.choose_videos("text\nVIDEOS: none", videos) == ("text", [])
    assert _research.choose_videos("no line at all", videos) == ("no line at all", [])
    assert _research.choose_videos("x\nVIDEOS: V1, V9, V1, V2", videos)[1] == videos   # unknown and repeated ignored


def test_a_video_without_a_title_is_labelled():
    text = _research.with_source_links("A [1].", [_r(1)], [_r(2, "https://youtu.be/z", "https://youtu.be/z")])
    assert "▶ YouTube video\nhttps://youtu.be/z" in text


def test_exas_own_pages_are_never_sources():
    payload = {"results": [
        {"url": "https://exa.ai/library/places?ids=1", "title": "places", "text": "Dr X, 5.0"},
        {"url": "https://real.example/post", "title": "real", "text": "story"},
    ]}
    assert [r.url for r in _exa.parse_results(payload)] == ["https://real.example/post"]


def test_cost_lines_use_only_cited_source_figures():
    prompt = _research._WRITE_PROMPT
    assert "ONLY figures stated in the sources" in prompt and "₹2.4L" not in prompt
    assert "_This is general information, not a diagnosis._" in prompt


# ------------------------------------------------------------- the review step

class _Reviewer:
    def __init__(self, reply):
        self.reply, self.seen = reply, {}

    def complete(self, system, prompt, max_tokens, response_format, temperature):
        self.seen.update(system=system, prompt=prompt, temperature=temperature)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


async def test_the_review_replaces_a_draft_that_breaks_a_rule(monkeypatch):
    reviewer = _Reviewer("*Choose CBSE (fits ₹3L).* " + "x" * 80)
    monkeypatch.setattr(_research, "build_client", lambda *a, **k: reviewer)
    draft = "*Choose IB.* " + "x" * 80
    out = await _research._review(draft, "which board?", "budget ₹3L", "Asia/Kolkata",
                                  [_r(1, "https://drsomeone.com/back", "Dr Someone clinic")], [_r(2, "https://youtu.be/a", "Ad")], USER)
    assert out.startswith("*Choose CBSE")
    assert "[1] Dr Someone clinic - drsomeone.com" in reviewer.seen["system"] and "V1. Ad" in reviewer.seen["system"]
    assert reviewer.seen["prompt"].endswith(draft) and reviewer.seen["temperature"] == 0.0


@pytest.mark.parametrize("reply", [RuntimeError("down"), "too short"])
async def test_a_failed_or_truncated_review_sends_the_draft(monkeypatch, reply):
    monkeypatch.setattr(_research, "build_client", lambda *a, **k: _Reviewer(reply))
    draft = "*Steps*\n1. " + "do it " * 30
    assert await _research._review(draft, "q", "", None, [_r(1)], [], USER) == draft


def test_the_review_checks_fit_self_promotion_costs_health_and_videos():
    for rule in ("1. FIT", "2. NO SELF-PROMOTION", "3. COSTS", "4. HEALTH", "5. VIDEOS"):
        assert rule in _research._REVIEW_PROMPT
