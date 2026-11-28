"""research_real_experiences (tools/research_tool.py), the Exa client
(helpers/_exa.py) and the WhatsApp formatting every reply goes through
(whatsapp_format.py)."""
import json
import uuid

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_rag.answer.helpers import general_knowledge_system_prompt
from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.config import get_settings
from wi_super_root.agent.helpers import _exa
from wi_super_root.agent.tools import research_tool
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
                                    usage=research_tool.LLMUsage(research_tool.Feature.AGENT_RESEARCH, USER),
                                    country="in", client=client)
    assert seen["key"] == "k"
    assert seen["body"]["query"] == "bachelor trip goa december" and seen["body"]["numResults"] == 5
    assert seen["body"]["userLocation"] == "IN"
    assert charged == [("exa-search", 0.012, research_tool.Feature.AGENT_RESEARCH)]
    assert [r.url for r in results] == ["https://blog.example/goa", "https://blog.example/text-only"]
    assert results[0].passages == "We stayed in Anjuna.\n...\nBook shacks early." and results[0].published == "2025-12-20"
    assert results[1].passages == "only the page start" and results[1].published is None


async def test_exa_without_a_key_or_on_an_error_is_unavailable(monkeypatch):
    usage = research_tool.LLMUsage(research_tool.Feature.AGENT_RESEARCH, USER)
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
                              usage=research_tool.LLMUsage(research_tool.Feature.AGENT_RESEARCH, USER), client=client)
    assert calls == []


# ------------------------------------------------------------ merge and cite

def test_results_are_merged_round_robin_without_repeats():
    a = [_result(1), _result(2), _result(3)]
    b = [_result(9, "https://example.com/1/"), _result(4)]     # the same page as a[0]
    merged = research_tool.merge_results([a, b], limit=10)
    assert [r.url for r in merged] == ["https://example.com/1", "https://example.com/2", "https://example.com/4", "https://example.com/3"]
    assert len(research_tool.merge_results([a, b], limit=2)) == 2


def test_cited_sources_are_listed_in_order_and_made_up_numbers_removed():
    results = [_result(1), _result(2), _result(3)]
    text = research_tool.with_source_links("Goa [2] or Gokarna [1][2]. Also Pondy [7].", results)
    assert text.startswith("Goa [2] or Gokarna [1][2]. Also Pondy.")
    assert text.endswith("*Sources*\n[2] https://example.com/2\n[1] https://example.com/1")


def test_an_answer_with_no_citations_still_lists_the_top_sources():
    text = research_tool.with_source_links("Goa is great.", [_result(1), _result(2), _result(3), _result(4)])
    assert text.endswith("*Sources*\n[1] https://example.com/1\n[2] https://example.com/2\n[3] https://example.com/3")


def test_the_plan_falls_back_to_the_question_when_the_model_returns_junk():
    assert research_tool._parse_plan("not json", "where to go?", 2) == (["where to go?"], None)
    queries, country = research_tool._parse_plan('{"queries": ["a", "b", "c"], "country": "in"}', "q", 2)
    assert queries == ["a", "b"] and country == "IN"
    assert research_tool._parse_plan('{"queries": [], "country": "India"}', "q", 2) == (["q"], None)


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

    monkeypatch.setattr(research_tool, "_timezone", tz)
    monkeypatch.setattr(research_tool, "_plan", plan)
    monkeypatch.setattr(research_tool._exa, "search", search)
    monkeypatch.setattr(research_tool, "build_client", lambda *a, **k: Writer())
    monkeypatch.setattr(research_tool, "answer_from_general_knowledge", fallback)
    return record


async def test_research_searches_exa_and_answers_from_the_sources(flow):
    text = await research_tool.research("bachelor party destination in December", "from Bangalore; 8 people", USER)
    assert flow["planned"] == ("bachelor party destination in December", "from Bangalore; 8 people", "Asia/Kolkata")
    assert flow["searched"] == [("q1", "IN"), ("q2", "IN")]
    system, prompt = flow["written"][0]
    assert "from Bangalore; 8 people" in system and "Today is" in system
    assert "[1] Post 1, 2025-12-01\nstory 1" in prompt and "[2] Post 2" in prompt
    assert text.endswith("*Sources*\n[1] https://example.com/1\n[2] https://example.com/2")
    assert flow["fallback"] == []


async def test_without_an_exa_key_research_uses_the_plain_answer_with_the_details(flow, monkeypatch):
    monkeypatch.setattr(get_settings().agent, "exa_api_key", "")
    assert await research_tool.research("where to go?", "from Pune", USER) == "plain answer"
    [(asked, today)] = flow["fallback"]
    assert asked == "where to go?\n(My details: from Pune)" and today
    assert flow["searched"] == []


async def test_when_exa_fails_research_falls_back(flow, monkeypatch):
    async def broken(*a, **k):
        raise _exa.ExaUnavailable("down")

    monkeypatch.setattr(research_tool._exa, "search", broken)
    assert await research_tool.research("where to go?", "", USER) == "plain answer"
    assert flow["written"] == []


async def test_no_results_falls_back(flow, monkeypatch):
    async def empty(*a, **k):
        return []

    monkeypatch.setattr(research_tool._exa, "search", empty)
    assert await research_tool.research("where to go?", "", USER) == "plain answer"


async def test_the_tool_reply_is_sent_verbatim(flow):
    tool_call = {"name": "research_real_experiences", "args": {"question": "where?", "known_details": "from Pune"},
                 "id": "c1", "type": "tool_call"}
    message = await research_tool.research_real_experiences.ainvoke(tool_call, config={"configurable": {"user_id": USER}})
    assert message.artifact["kind"] == research_tool.RESEARCH_ARTIFACT_KIND
    result = {"messages": [HumanMessage("where?"), AIMessage("", tool_calls=[tool_call]), message,
                           AIMessage("Here is a rewritten ### version")]}
    reply = graph_module.reply_from_result(result)
    assert [m.text for m in reply.messages] == [message.artifact["text"]]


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
