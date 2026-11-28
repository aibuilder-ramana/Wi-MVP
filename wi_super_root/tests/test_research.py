"""Critical web questions (tools/search_tool.py routing, tools/_research.py), the Exa client
(helpers/_exa.py) and the WhatsApp formatting every reply goes through
(whatsapp_format.py)."""
import asyncio
import json
import uuid
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_rag.answer.helpers import general_knowledge_system_prompt
from wi_super_root.agent import criticality_gate, research_turn
from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.config import get_settings
from wi_super_root.agent.criticality_client import Verdict
from wi_super_root.agent.helpers import _exa, _research
from wi_super_root.agent.whatsapp_format import to_whatsapp

USER = uuid.uuid4()


def _result(n: int, url: str | None = None) -> _exa.ExaResult:
    return _exa.ExaResult(url=url or f"https://example.com/{n}", title=f"Post {n}", published="2025-12-01", passages=f"story {n}")


# ------------------------------------------------------------------ Exa client

def _exa_payload() -> dict:
    return {
        "results": [
            {"url": "https://blog.example/goa", "title": "Our Goa bachelor trip", "publishedDate": "2025-12-20T00:00:00.000Z",
             "text": "full text", "highlights": ["We stayed in Anjuna.", "Book shacks early."]},
            {"url": "https://blog.example/text-only", "title": "No highlights", "text": "only the page start"},
            {"url": "ftp://bad", "title": "bad url", "text": "x"},
            {"url": "https://blog.example/empty", "title": "empty"},
        ],
        "costDollars": {"total": 0.012},
    }


async def test_exa_search_sends_the_query_and_country_and_charges_the_budget(monkeypatch):
    seen: dict = {}
    charged: list = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen["key"] = request.headers["x-api-key"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=_exa_payload())

    monkeypatch.setattr(_exa, "ensure_within_budget", lambda: None)
    monkeypatch.setattr(_exa, "record_service_cost", lambda service, cost, usage: charged.append((service, cost, usage.feature)))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        results = await _exa.search("bachelor trip goa december", api_key="k", num_results=5,
                                    usage=_research.LLMUsage(_research.Feature.AGENT_RESEARCH, USER),
                                    country="in", client=client)
    assert seen["key"] == "k"
    assert seen["body"]["query"] == "bachelor trip goa december" and seen["body"]["numResults"] == 5
    assert seen["body"]["userLocation"] == "IN"
    assert charged == [("exa-search", 0.012, _research.Feature.AGENT_RESEARCH)]
    assert [r.url for r in results] == ["https://blog.example/goa", "https://blog.example/text-only"]
    assert results[0].passages == "We stayed in Anjuna.\n...\nBook shacks early." and results[0].published == "2025-12-20"
    assert results[1].passages == "only the page start" and results[1].published is None


async def test_exa_without_a_key_or_on_an_error_is_unavailable(monkeypatch):
    usage = _research.LLMUsage(_research.Feature.AGENT_RESEARCH, USER)
    with pytest.raises(_exa.ExaUnavailable):
        await _exa.search("q", api_key="", num_results=3, usage=usage)
    monkeypatch.setattr(_exa, "ensure_within_budget", lambda: None)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(401, json={}))) as client:
        with pytest.raises(_exa.ExaUnavailable):
            await _exa.search("q", api_key="k", num_results=3, usage=usage, client=client)


async def test_exa_is_not_called_once_the_budget_is_spent(monkeypatch):
    def spent():
        raise RuntimeError("budget spent")

    calls = []
    monkeypatch.setattr(_exa, "ensure_within_budget", spent)
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200, json={}))) as client:
        with pytest.raises(RuntimeError):
            await _exa.search("q", api_key="k", num_results=3,
                              usage=_research.LLMUsage(_research.Feature.AGENT_RESEARCH, USER), client=client)
    assert calls == []


# ------------------------------------------------------------ merge and cite

def test_results_are_merged_round_robin_without_repeats():
    a = [_result(1), _result(2), _result(3)]
    b = [_result(9, "https://example.com/1/"), _result(4)]     # the same page as a[0]
    merged = _research.merge_results([a, b], limit=10)
    assert [r.url for r in merged] == ["https://example.com/1", "https://example.com/2", "https://example.com/4", "https://example.com/3"]
    assert len(_research.merge_results([a, b], limit=2)) == 2


def test_cited_sources_are_listed_in_order_and_made_up_numbers_removed():
    results = [_result(1), _result(2), _result(3)]
    text = _research.with_source_links("Goa [2] or Gokarna [1][2]. Also Pondy [7].", results)
    assert text.startswith("Goa [2] or Gokarna [1][2]. Also Pondy.")
    assert text.endswith("*Sources*\n[2] https://example.com/2\n[1] https://example.com/1")


def test_an_answer_with_no_citations_still_lists_the_top_sources():
    text = _research.with_source_links("Goa is great.", [_result(1), _result(2), _result(3), _result(4)])
    assert text.endswith("*Sources*\n[1] https://example.com/1\n[2] https://example.com/2\n[3] https://example.com/3")


def test_the_plan_falls_back_to_the_question_when_the_model_returns_junk():
    assert _research._parse_plan("not json", "where to go?", 2) == (["where to go?"], None)
    queries, country = _research._parse_plan('{"queries": ["a", "b", "c"], "country": "in"}', "q", 2)
    assert queries == ["a", "b"] and country == "IN"
    assert _research._parse_plan('{"queries": [], "country": "India"}', "q", 2) == (["q"], None)


# ---------------------------------------------------------------- the flow

@pytest.fixture
def flow(monkeypatch):
    cfg = get_settings().agent
    monkeypatch.setattr(cfg, "exa_api_key", "k")
    record: dict = {"searched": [], "fallback": [], "written": []}

    async def tz(_user_id):
        return "Asia/Kolkata"

    async def plan(question, details, tz_name, user_id):
        record["planned"] = (question, details, tz_name)
        return ["q1", "q2"], "IN"

    async def search(query, *, api_key, num_results, usage, country=None, **_):
        record["searched"].append((query, country))
        return [_result(len(record["searched"]))]

    class Writer:
        def complete(self, system, prompt, max_tokens, response_format, temperature):
            record["written"].append((system, prompt))
            return "*Goa* fits your budget [1]. **Gokarna** is quieter [2]."

    async def fallback(question, *, user_id, today=None):
        record["fallback"].append((question, today))
        return "plain answer"

    monkeypatch.setattr(_research, "_timezone", tz)
    monkeypatch.setattr(_research, "_plan", plan)
    monkeypatch.setattr(_research._exa, "search", search)
    monkeypatch.setattr(_research, "build_client", lambda *a, **k: Writer())
    monkeypatch.setattr(_research, "answer_from_general_knowledge", fallback)
    return record


async def test_research_searches_exa_and_answers_from_the_sources(flow):
    text = await _research.research("bachelor party destination in December", "from Bangalore; 8 people", USER)
    assert flow["planned"] == ("bachelor party destination in December", "from Bangalore; 8 people", "Asia/Kolkata")
    assert flow["searched"] == [("q1", "IN"), ("q2", "IN")]
    system, prompt = flow["written"][0]
    assert "from Bangalore; 8 people" in system and "Today is" in system
    assert "[1] Post 1, 2025-12-01\nstory 1" in prompt and "[2] Post 2" in prompt
    assert text.endswith("*Sources*\n[1] https://example.com/1\n[2] https://example.com/2")
    assert flow["fallback"] == []


async def test_without_an_exa_key_research_uses_the_plain_answer_with_the_details(flow, monkeypatch):
    monkeypatch.setattr(get_settings().agent, "exa_api_key", "")
    assert await _research.research("where to go?", "from Pune", USER) == "plain answer"
    [(asked, today)] = flow["fallback"]
    assert asked == "where to go?\n(My details: from Pune)" and today
    assert flow["searched"] == []


async def test_when_exa_fails_research_falls_back(flow, monkeypatch):
    async def broken(*a, **k):
        raise _exa.ExaUnavailable("down")

    monkeypatch.setattr(_research._exa, "search", broken)
    assert await _research.research("where to go?", "", USER) == "plain answer"
    assert flow["written"] == []


async def test_no_results_falls_back(flow, monkeypatch):
    async def empty(*a, **k):
        return []

    monkeypatch.setattr(_research._exa, "search", empty)
    assert await _research.research("where to go?", "", USER) == "plain answer"


# ------------------------------------------- routing by the criticality score

def _verdict(band: str, status: str = "ok") -> Verdict:
    return Verdict("r1", status, band, 0.9 if band == "critical" else 0.1)


class FakeGraph:
    """The agent's thread: what aget_state returns and what was recorded."""

    def __init__(self, messages=None):
        self.messages = list(messages or [])

    async def aget_state(self, config):
        assert config == {"configurable": {"thread_id": str(USER)}}
        return SimpleNamespace(values={"messages": list(self.messages)})

    async def aupdate_state(self, config, values):
        self.messages.extend(values["messages"])


@pytest.fixture
def turn(flow, monkeypatch):
    """research_turn with a settable verdict and classifier answers."""
    world = {"verdict": _verdict("critical"), "advice": True, "answers": True, "clarified": []}

    async def turn_verdict():
        return world["verdict"]

    async def wants_advice(message, user_id):
        return world["advice"]

    async def answers(question, message, user_id):
        return world["answers"]

    async def clarify(question, details, user_id):
        world["clarified"].append((question, details))
        return "1. From where?\n2. Budget?"

    monkeypatch.setattr(criticality_gate, "active", lambda: True)
    monkeypatch.setattr(criticality_gate, "turn_verdict", turn_verdict)
    monkeypatch.setattr(_research, "wants_advice", wants_advice)
    monkeypatch.setattr(_research, "answers_clarification", answers)
    monkeypatch.setattr(_research, "clarifying_questions", clarify)
    return world


Q = "Suggest a bachelor party destination in Dec"


async def test_a_critical_request_for_advice_gets_clarifying_questions_every_time(turn, flow):
    graph = FakeGraph([HumanMessage("hi"), AIMessage("Hello!")])
    reply = await research_turn.handle(graph, USER, Q)
    assert [m.text for m in reply.messages] == ["1. From where?\n2. Budget?"]
    assert turn["clarified"] == [(Q, "earlier messages: hi")] and flow["searched"] == []
    asked, answered = graph.messages[-2:]
    assert asked.content == Q and answered.content == "1. From where?\n2. Budget?"
    assert _research.pending_clarification(graph.messages) == Q          # the next turn will know


async def test_the_reply_to_clarifying_questions_is_researched_with_exa(turn, flow):
    graph = FakeGraph()
    await research_turn.handle(graph, USER, Q)
    turn["verdict"] = _verdict("non_critical")           # a short answer alone needn't look critical
    reply = await research_turn.handle(graph, USER, "from Hyderabad, 6 of us, 20k each")
    assert "*Sources*" in reply.messages[0].text
    assert flow["planned"][0] == Q
    assert flow["planned"][1] == f"what they've said: {Q} | from Hyderabad, 6 of us, 20k each"
    assert graph.messages[-1].content == reply.messages[0].text
    assert _research.pending_clarification(graph.messages) is None       # answered: nothing pending


async def test_a_different_request_after_clarifying_goes_to_the_agent(turn, flow):
    graph = FakeGraph()
    await research_turn.handle(graph, USER, Q)
    turn.update(answers=False, verdict=_verdict("non_critical"))
    assert await research_turn.handle(graph, USER, "what's on my calendar?") is None
    assert flow["searched"] == []


@pytest.mark.parametrize("verdict", [None, _verdict("non_critical"), _verdict("uncertain"), _verdict("unknown", "timeout")])
async def test_anything_not_critical_goes_to_the_agent(turn, flow, verdict):
    turn["verdict"] = verdict
    graph = FakeGraph()
    assert await research_turn.handle(graph, USER, "capital of Australia?") is None
    assert turn["clarified"] == [] and graph.messages == []


async def test_a_critical_message_that_is_not_advice_goes_to_the_agent(turn):
    turn["advice"] = False
    assert await research_turn.handle(FakeGraph(), USER, "email my boss that I resign") is None
    assert turn["clarified"] == []


async def test_nothing_happens_outside_gate_mode(turn, monkeypatch):
    monkeypatch.setattr(criticality_gate, "active", lambda: False)
    assert await research_turn.handle(FakeGraph(), USER, Q) is None


async def test_a_failure_leaves_the_turn_to_the_agent(turn, monkeypatch):
    class Broken(FakeGraph):
        async def aget_state(self, config):
            raise RuntimeError("db down")

    assert await research_turn.handle(Broken(), USER, Q) is None


async def test_only_gate_mode_routes_and_the_verdict_comes_from_the_turn():
    async def done():
        return _verdict("critical")

    for mode, expected in (("gate", "critical"), ("shadow", None)):
        classification = criticality_gate.Classification(
            mode, asyncio.get_running_loop().create_future(), asyncio.create_task(done()),
        )
        with criticality_gate.routing(classification):
            assert criticality_gate.active() is (mode == "gate")
            verdict = await criticality_gate.turn_verdict()
        assert (verdict.band if verdict else None) == expected
    assert criticality_gate.active() is False and await criticality_gate.turn_verdict() is None


@pytest.mark.parametrize("reply,labels,default,expected", [
    ("ADVICE", ("ADVICE", "OTHER"), "OTHER", "ADVICE"),
    (" other\n", ("ADVICE", "OTHER"), "OTHER", "OTHER"),
    ("maybe", ("ANSWER", "OTHER"), "ANSWER", "ANSWER"),
    (RuntimeError("down"), ("ADVICE", "OTHER"), "OTHER", "OTHER"),
])
async def test_the_one_word_classifiers_default_safely(monkeypatch, reply, labels, default, expected):
    class Model:
        def complete(self, *a, **k):
            if isinstance(reply, Exception):
                raise reply
            return reply

    monkeypatch.setattr(_research, "fast_client", lambda usage: Model())
    assert await _research._one_word("s", "p", labels, default, USER) == expected


async def test_clarifying_questions_fall_back_to_standard_ones(monkeypatch):
    class Broken:
        def complete(self, *a, **k):
            raise RuntimeError("model down")

    async def tz(_):
        return None

    monkeypatch.setattr(_research, "_timezone", tz)
    monkeypatch.setattr(_research, "fast_client", lambda usage: Broken())
    text = await _research.clarifying_questions("where to go?", "", USER)
    assert text.startswith("Happy to look into this properly.") and "just suggest" in text


# ------------------------------------------------------- dates and formatting

def test_the_quick_web_answer_knows_today_and_whatsapp_formatting():
    prompt = general_knowledge_system_prompt("Friday, November 27, 2026")
    assert "Today is Friday, November 27, 2026" in prompt and "no # headings" in prompt
    assert "Today is" in general_knowledge_system_prompt()


def test_markdown_from_the_reported_reply_becomes_whatsapp_formatting():
    raw = (
        "Here are some great bachelor party destinations:\n\n"
        "### Warm & Beachy Escapes\n"
        "- **Miami, FL:** Offers nightlife.\n"
        "* __Key West__: laid-back.\n\n\n"
        "---\n"
        "Read more: [Goa guide](https://example.com/goa) or [https://x.com](https://x.com)"
    )
    assert to_whatsapp(raw) == (
        "Here are some great bachelor party destinations:\n\n"
        "*Warm & Beachy Escapes*\n"
        "- *Miami, FL:* Offers nightlife.\n"
        "* _Key West_: laid-back.\n\n"
        "Read more: Goa guide (https://example.com/goa) or https://x.com"
    )


@pytest.mark.parametrize("text", ["*already bold*", "2 * 3 = 6", "Reply 1, 2 or 3", "#1 pick is Goa", ""])
def test_whatsapp_text_is_left_alone(text):
    assert to_whatsapp(text) == text


def test_a_bold_heading_is_not_double_bolded():
    assert to_whatsapp("## **Snow & Winter**") == "*Snow & Winter*"
