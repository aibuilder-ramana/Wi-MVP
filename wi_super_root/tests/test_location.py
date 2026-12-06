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
from wi_super_root.agent.memory import user_attributes as _location
from wi_super_root.agent.memory import user_attributes as user_identity
from wi_super_root.agent.memory.user_attributes import Identity, Location
from wi_super_root.agent.tools.answers import exa as _exa
from wi_super_root.agent.tools.answers import research as _research
from wi_super_root.agent.tools.user import profile_tool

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


async def test_update_profile_saves_area_city_country(monkeypatch):
    saved = []

    async def save(user_id, location):
        saved.append((user_id, location))
        return True

    monkeypatch.setattr(profile_tool.user_attributes, "save_location", save)
    config = {"configurable": {"user_id": USER}}
    reply = await profile_tool.update_profile.coroutine(city="Bangalore", config=config, area="#12, HSR Layout", country="India")
    assert saved == [(USER, Location("HSR Layout", "Bangalore", "India"))] and "HSR Layout, Bangalore, India" in reply
    assert "ask the user" in await profile_tool.update_profile.coroutine(area="HSR Layout", config=config)
    assert await profile_tool.update_profile.coroutine(city=" ", config=config) == profile_tool.NOTHING


async def test_update_profile_saves_only_what_was_given_in_one_call(monkeypatch):
    calls = []

    async def save_name(user_id, name):
        calls.append(("name", name))
        return name

    async def save_location(user_id, location):
        calls.append(("location", location.label))
        return True

    async def save_timezone(user_id, zone, source="user"):
        calls.append(("timezone", zone, source))
        return True

    for name, fn in (("save_name", save_name), ("save_location", save_location), ("save_timezone", save_timezone)):
        monkeypatch.setattr(profile_tool.user_attributes, name, fn)
    config = {"configurable": {"user_id": USER}}
    reply = await profile_tool.update_profile.coroutine(config=config, name="Rajesh Kumar", city="Pune", country="India",
                                                       timezone="Asia/Kolkata")
    assert calls == [("name", "Rajesh Kumar"), ("location", "Pune, India"), ("timezone", "Asia/Kolkata", "user")]
    assert reply.startswith("Saved: name Rajesh Kumar; lives in Pune, India; time zone Asia/Kolkata")


# ------------------------------------------------------- the user in every prompt

def test_the_profile_lists_what_wi_knows():
    profile = Identity(Location("HSR Layout", "Bangalore", "India"), "Asia/Kolkata", "Backend engineer")
    assert profile.text() == "Lives in: HSR Layout, Bangalore, India\nTime zone: Asia/Kolkata\nWork: Backend engineer"
    assert Identity().text() == ""


def test_the_agent_prompt_has_the_user_and_leaves_asking_to_clarification():
    known = user_identity.prompt_section("Lives in: HSR Layout, Bangalore, India")
    assert "Lives in: HSR Layout, Bangalore, India" in known and "update_profile" not in known
    unknown = user_identity.prompt_section("")
    assert "don't guess it" in unknown and "update_profile" in unknown
    assert "ask" not in unknown                     # asking happens in clarification (clarify/question.py)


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
        return Identity(Location(None, "Pune", "India"), tz_name)

    monkeypatch.setattr(graph_module, "get_agent_graph", lambda include_reminders=False: Graph())
    async def nothing_waiting(*a):
        return graph_module.router.NEW, []

    async def no_preferences(*a):
        return ()

    async def no_memories(*a):
        return graph_module.user_memory.Recall()

    monkeypatch.setattr(graph_module, "_route", nothing_waiting)
    monkeypatch.setattr(graph_module.user_preferences, "load", no_preferences)
    monkeypatch.setattr(graph_module.user_memory, "recall", no_memories)
    monkeypatch.setattr(graph_module, "resolve_timezone", tz)
    monkeypatch.setattr(graph_module.user_identity, "load", load)
    await graph_module.ainvoke_agent(USER, "910000000000", "hi")
    assert seen["profile"] == "Lives in: Pune, India\nTime zone: Asia/Kolkata"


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
