"""Critical web questions (tools/search_tool.py routing, tools/_research.py), the Exa client
(research/exa.py) and the WhatsApp formatting every reply goes through
(whatsapp/formatting.py)."""
import asyncio
import json
import uuid
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_common.utils.whatsapp_style import WHATSAPP_STYLE
from wi_rag.answer.helpers import general_knowledge_system_prompt
from wi_super_root.agent import graph as graph_module
from wi_super_root.clarify import readiness
from wi_super_root.clarify import router as research_turn
from wi_super_root.config import get_settings
from wi_super_root.criticality import gate as criticality_gate
from wi_super_root.criticality.client import Verdict
from wi_super_root.research import answer as _research
from wi_super_root.research import exa as _exa
from wi_super_root.whatsapp.formatting import (
    TARGET_CHARS,
    WHATSAPP_MAX_CHARS,
    split_for_whatsapp,
    to_whatsapp,
    without_emoji,
)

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
    assert text.endswith("*Sources*\n[2] Post 2\nhttps://example.com/2\n[1] Post 1\nhttps://example.com/1")


def test_an_answer_with_no_citations_still_lists_the_top_sources():
    text = _research.with_source_links("Goa is great.", [_result(1), _result(2), _result(3), _result(4)])
    assert text.endswith("*Sources*\n[1] Post 1\nhttps://example.com/1\n[2] Post 2\nhttps://example.com/2\n"
                         "[3] Post 3\nhttps://example.com/3")


def test_the_plan_falls_back_to_the_question_when_the_model_returns_junk():
    assert _research._parse_plan("not json", "where to go?", 2) == _research.Plan(["where to go?"])
    plan = _research._parse_plan('{"queries": ["a", "b", "c"], "country": "in", "video_query": " goa vlog "}', "q", 2)
    queries, country = plan.queries, plan.country
    assert plan.video_query == "goa vlog"
    assert queries == ["a", "b"] and country == "IN"
    assert _research._parse_plan('{"queries": [], "country": "India"}', "q", 2) == _research.Plan(["q"])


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
        return _research.Plan(["q1", "q2"], "IN")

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
    assert text.endswith("*Sources*\n[1] Post 1\nhttps://example.com/1\n[2] Post 2\nhttps://example.com/2")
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


# ----------------------------------------- clarify first, then criticality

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


def _check(kind="request", missing=(), known=(("budget", "20k each"),)):
    factors = [readiness.Factor(n, True, f"{n}?", True, v) for n, v in known]
    factors += [readiness.Factor(n, True, f"What's your {n}?", False) for n in missing]
    return readiness.Readiness(kind, tuple(factors))


@pytest.fixture
def turn(flow, monkeypatch):
    world = {"verdict": _verdict("critical"), "check": _check(), "answers": True, "rescored": [], "checked": [],
             "scored": []}

    async def turn_verdict():
        return world["verdict"]

    async def classify_turn(question):
        if not criticality_gate.active():           # like the real one: no score outside gate mode
            return None
        world["scored"].append(question)
        return world["verdict"]

    async def check(message, earlier, profile, *, user_id):
        world["checked"].append((message, list(earlier), profile))
        return world["check"]

    async def answers(question, message, user_id):
        return world["answers"]

    async def classify(prompt, context):
        world["rescored"].append(prompt)
        return world["verdict"]

    monkeypatch.setattr(get_settings().agent, "clarify_first", "all")
    monkeypatch.setattr(criticality_gate, "active", lambda: True)
    monkeypatch.setattr(criticality_gate, "turn_verdict", turn_verdict)
    monkeypatch.setattr(criticality_gate, "classify_turn", classify_turn)
    monkeypatch.setattr(research_turn.readiness, "check", check)
    monkeypatch.setattr(_research, "answers_clarification", answers)
    monkeypatch.setattr(research_turn.criticality_client, "classify", classify)
    return world


Q = "Suggest a bachelor party destination in Dec"


async def _say(graph, message, profile_text="Time zone: Asia/Kolkata"):
    return await research_turn.handle(graph, USER, "910000000000", message, profile_text)


async def test_missing_details_are_asked_first_whatever_the_score(turn, flow):
    turn.update(check=_check(missing=["starting city", "budget"]), verdict=_verdict("non_critical"))
    graph = FakeGraph([HumanMessage("hi"), AIMessage("Hello!")])
    decision = await _say(graph, Q)
    assert decision.reply.messages[0].text == (
        "To get this right for you:\n1. What's your starting city?\n2. What's your budget?\n\n"
        "Reply with your answers, or \"just suggest\" and I'll go ahead."
    )
    assert turn["checked"] == [(Q, ["hi"], "Time zone: Asia/Kolkata")] and flow["searched"] == []
    assert turn["scored"] == []                          # nothing is scored on a turn where Wi only asks
    assert [m.content for m in graph.messages[-2:]] == [Q, decision.reply.messages[0].text]
    assert _research.pending_clarification(graph.messages) == Q


async def test_a_vague_action_is_asked_about_too(turn, flow):
    turn["check"] = _check(kind="action", missing=["reminder time"])
    decision = await _say(FakeGraph(), "remind me to call mom")
    assert "What's your reminder time?" in decision.reply.messages[0].text and flow["searched"] == []


async def test_a_clear_critical_request_goes_to_the_agent_with_its_score_and_details(turn, flow):
    """The agent decides (research_with_sources); the router never researches itself."""
    turn["check"] = _check(known=[("starting city", "from Hyderabad"), ("budget", "20k each")])
    turn["check"] = readiness.Readiness("request", (*turn["check"].factors, readiness.Factor("vibe", False, "Vibe?", False)))
    graph = FakeGraph()
    decision = await _say(graph, Q)
    assert decision.reply is None and flow["searched"] == [] and graph.messages == []
    assert decision.note == ("[Criticality: critical, 0.90] [details they gave: starting city: from Hyderabad; "
                             "budget: 20k each; not given (assume and say so): vibe]")


@pytest.mark.parametrize("verdict,note", [
    (None, None), (_verdict("non_critical"), "[Criticality: non critical, 0.10]"),
    (_verdict("uncertain"), "[Criticality: uncertain, 0.10]"), (_verdict("unknown", "timeout"), None),
])
async def test_a_request_that_is_not_critical_gets_only_its_score(turn, flow, verdict, note):
    turn["verdict"] = verdict
    graph = FakeGraph()
    decision = await _say(graph, "suggest a pasta recipe for tonight")
    assert decision.reply is None and decision.note == note and graph.messages == [] and flow["searched"] == []


@pytest.mark.parametrize("kind", ["action", "fact", "chat"])
async def test_a_ready_critical_action_fact_or_chat_gets_the_score_without_details(turn, flow, kind):
    turn["check"] = _check(kind=kind)
    decision = await _say(FakeGraph(), "email my boss that I resign")
    assert decision.note == "[Criticality: critical, 0.90]" and flow["searched"] == []


async def test_the_answer_is_rescored_as_a_whole_and_the_agent_told_what_was_asked(turn, flow):
    graph = FakeGraph()
    turn["check"] = _check(missing=["starting city"])
    await _say(graph, Q)
    turn["checked"].clear()
    decision = await _say(graph, "from Hyderabad, 6 of us")
    assert turn["scored"] == [f"{Q}\nfrom Hyderabad, 6 of us"]            # only the complete question
    assert turn["checked"] == []                                             # never a second round
    assert decision.reply is None and flow["searched"] == []
    assert decision.note == research_turn.answered_note(Q, score="[Criticality: critical, 0.90]")
    assert 'about "Suggest a bachelor party destination in Dec"' in decision.note


async def test_an_answer_to_where_are_you_tells_the_agent_to_save_it(turn):
    graph = FakeGraph()
    turn["check"] = readiness.Readiness("request", (readiness.Factor("your area", True, "Which area?", False, user_location=True),))
    await _say(graph, "find me a good dentist")
    turn["verdict"] = _verdict("non_critical")
    decision = await _say(graph, "HSR Layout, Bangalore")
    assert "save it with set_location first" in decision.note


async def test_a_different_request_after_questions_is_checked_on_its_own(turn, flow):
    graph = FakeGraph()
    turn["check"] = _check(missing=["starting city"])
    await _say(graph, Q)
    turn.update(answers=False, check=_check(kind="action"))
    decision = await _say(graph, "what's on my calendar?")
    assert decision.reply is None and turn["checked"][-1][0] == "what's on my calendar?"
    assert turn["scored"] == ["what's on my calendar?"]


async def test_without_the_criticality_check_there_is_no_note(turn, monkeypatch, flow):
    monkeypatch.setattr(criticality_gate, "active", lambda: False)
    assert await _say(FakeGraph(), Q) == research_turn.PASS
    assert flow["searched"] == []


def test_clarify_first_is_on_for_everyone_by_default():
    assert research_turn.get_settings().agent.__class__().clarify_first == "all"


async def test_ainvoke_agent_sends_a_reply_made_before_the_agent_and_skips_it(monkeypatch):
    ran = []

    class Graph:
        async def ainvoke(self, *a, **k):
            ran.append(a)

    async def decide(graph, user_id, from_number, message, tz_name):
        return research_turn.Decision(reply=research_turn.AgentReply.from_text("1. Where from?"))

    async def none(*a):
        return None

    async def tz(*a):
        return "Asia/Kolkata", "phone"

    monkeypatch.setattr(graph_module, "get_agent_graph", lambda include_nudges=False: Graph())
    monkeypatch.setattr(graph_module, "describe_single_pending_action", none)
    monkeypatch.setattr(graph_module, "resolve_timezone", tz)
    monkeypatch.setattr(graph_module.research_turn, "handle", decide)
    reply = await graph_module.ainvoke_agent(USER, "910000000000", "suggest a destination")
    assert [m.text for m in reply.messages] == ["1. Where from?"] and ran == []


async def test_ainvoke_agent_puts_the_note_in_front_of_the_message(monkeypatch):
    seen = {}

    class Graph:
        async def ainvoke(self, state, config):
            seen["content"] = state["messages"][0].content
            return {"messages": [HumanMessage("x"), AIMessage("answer")]}

    async def decide(*a):
        return research_turn.Decision(note="[note]")

    async def none(*a):
        return None

    async def tz(*a):
        return None, "unknown"

    monkeypatch.setattr(graph_module, "get_agent_graph", lambda include_nudges=False: Graph())
    monkeypatch.setattr(graph_module, "describe_single_pending_action", none)
    monkeypatch.setattr(graph_module, "resolve_timezone", tz)
    monkeypatch.setattr(graph_module.research_turn, "handle", decide)
    await graph_module.ainvoke_agent(USER, "910000000000", "italian, under 2k")
    assert seen["content"] == "[note] italian, under 2k"


@pytest.mark.parametrize("mode,demo,expected", [("off", True, False), ("demo", False, False), ("demo", True, True), ("all", False, True)])
def test_who_gets_it(monkeypatch, mode, demo, expected):
    monkeypatch.setattr(get_settings().agent, "clarify_first", mode)
    flags = research_turn.get_data_access_settings().feature_flags
    monkeypatch.setattr(type(flags), "is_demo_phone", lambda self, n: demo)
    assert research_turn.enabled_for("910000000000") is expected


async def test_a_scheduled_task_is_never_checked(turn):
    assert await _say(FakeGraph(), "[Scheduled task the user set up earlier] summarise my day") == research_turn.PASS
    assert turn["checked"] == []


async def test_a_failure_leaves_the_turn_to_the_agent(turn):
    class Broken(FakeGraph):
        async def aget_state(self, config):
            raise RuntimeError("db down")

    assert await _say(Broken(), Q) == research_turn.PASS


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


@pytest.mark.parametrize("reply,expected", [("ANSWER", "ANSWER"), (" other\n", "OTHER"), ("maybe", "ANSWER"),
                                            (RuntimeError("down"), "ANSWER")])
async def test_the_answer_classifier_defaults_to_answer(monkeypatch, reply, expected):
    class Model:
        def complete(self, *a, **k):
            if isinstance(reply, Exception):
                raise reply
            return reply

    monkeypatch.setattr(_research, "fast_client", lambda usage: Model())
    assert await _research._one_word("s", "p", ("ANSWER", "OTHER"), "ANSWER", USER) == expected


# ------------------------------------------------------- dates and formatting

def test_the_quick_web_answer_knows_today_the_users_place_and_the_style():
    prompt = general_knowledge_system_prompt("Friday, November 27, 2026")
    assert "Today is Friday, November 27, 2026" in prompt
    assert "Asia/Kolkata: India, rupees, km" in prompt and "say so plainly instead of guessing" in prompt
    assert WHATSAPP_STYLE in prompt
    assert "Today is" in general_knowledge_system_prompt()


def test_every_answer_writer_uses_the_same_style():
    assert WHATSAPP_STYLE in graph_module.build_system_prompt(False)
    assert WHATSAPP_STYLE in graph_module.build_system_prompt(True)
    assert "{style}" in _research._WRITE_PROMPT


def test_markdown_from_the_reported_reply_becomes_whatsapp_formatting():
    raw = (
        "Here are some great bachelor party destinations:\n\n"
        "### Warm & Beachy Escapes\n"
        "- **Miami, FL:** Offers nightlife.\n"
        "* __Key West__: laid-back.\n"
        "  - nested detail\n\n\n"
        "---\n"
        "Read more: [Goa guide](https://example.com/goa) or [https://x.com](https://x.com)"
    )
    assert to_whatsapp(raw) == (
        "Here are some great bachelor party destinations:\n\n"
        "*Warm & Beachy Escapes*\n"
        "• *Miami, FL:* Offers nightlife.\n"
        "• _Key West_: laid-back.\n"
        "    ◦ nested detail\n\n"
        "Read more: Goa guide [1] or [2]\n\n"
        "*Sources*\n[1] https://example.com/goa\n[2] https://x.com"
    )


def test_a_table_becomes_one_bullet_per_row():
    raw = "*Options*\n| Place | Cost | Vibe |\n|---|---|---|\n| **Goa** | ₹15k | party |\n| Gokarna | ₹6k | calm |"
    assert to_whatsapp(raw) == "*Options*\n• *Goa*: Cost: ₹15k · Vibe: party\n• *Gokarna*: Cost: ₹6k · Vibe: calm"


def test_bold_heading_lines_and_leftover_symbols_are_cleaned():
    assert to_whatsapp("**Best options:**\nGoa ***really*** fits **") == "*Best options*\nGoa *really* fits"


def test_code_blocks_are_left_exactly_as_written():
    raw = "Run this:\n```\n**not bold** | a | b |\n- x\n```"
    assert to_whatsapp(raw) == raw


@pytest.mark.parametrize("text", ["*already bold*", "2 * 3 = 6 * 2", "Reply 1, 2 or 3", "#1 pick is Goa", "",
                                  "1. Book flights\n2. Book the villa"])
def test_whatsapp_text_is_left_alone(text):
    assert to_whatsapp(text) == text


def test_a_bold_heading_is_not_double_bolded():
    assert to_whatsapp("## **Snow & Winter**") == "*Snow & Winter*"


# ------------------------------------------------------------- splitting

def test_an_answer_that_fits_stays_one_message():
    text = "*Goa fits best.*\n\n*Why*\n• beaches\n\n*Book early*\n1. flights"
    assert split_for_whatsapp(text) == [text]


def test_a_long_answer_splits_between_sections_never_inside_a_list():
    sections = ["*Intro*\n" + "a " * 1500, "*List*\n" + "\n".join(f"• item {i} " + "b " * 80 for i in range(10)), "*End*\nbye"]
    parts = split_for_whatsapp("\n\n".join(sections))
    assert all(len(p) <= TARGET_CHARS for p in parts)
    assert any(p.startswith("*List*") and p.count("• item") == 10 for p in parts)     # the list stayed whole


def test_never_more_than_three_messages_or_over_the_limit():
    huge = "\n\n".join(f"*S{i}*\n" + "word " * 250 for i in range(20))      # ~25k characters
    parts = split_for_whatsapp(huge)
    assert len(parts) == 3 and all(len(p) <= WHATSAPP_MAX_CHARS for p in parts)
    assert parts[-1].endswith("_(Answer shortened - ask me for the rest.)_")


def test_one_giant_paragraph_is_split_at_sentences():
    text = " ".join(f"Sentence number {i} is here." for i in range(300))       # ~8k, no blank lines
    parts = split_for_whatsapp(text)
    assert len(parts) <= 3 and all(len(p) <= WHATSAPP_MAX_CHARS for p in parts)
    assert all(p.rstrip().endswith(".") for p in parts[:-1])


def test_inline_search_citations_become_numbered_sources_without_tracking():
    raw = ("Goa is busiest in December ([happyfares.in](https://happyfares.in/goa?utm_source=openai)). "
           "Gokarna is calmer ([safaar.in](https://safaar.in/dec?utm_source=openai&page=2)). "
           "Goa again ([happyfares.in](https://happyfares.in/goa?utm_source=openai)).")
    assert to_whatsapp(raw) == (
        "Goa is busiest in December [1]. Gokarna is calmer [2]. Goa again [1].\n\n"
        "*Sources*\n[1] https://happyfares.in/goa\n[2] https://safaar.in/dec?page=2"
    )


def test_an_answer_with_its_own_sources_keeps_them():
    raw = "Goa fits [1]. See [the guide](https://g.com/x).\n\n*Sources*\n[1] https://a.com/?utm_medium=x"
    assert to_whatsapp(raw) == "Goa fits [1]. See the guide (https://g.com/x).\n\n*Sources*\n[1] https://a.com/"


def test_emojis_go_from_model_answers_only():
    assert without_emoji("*🎯 Great Destinations*\n💡 Tip: book early 🎉") == "*Great Destinations*\nTip: book early "
    assert without_emoji("₹20,000 · 27°C — fine") == "₹20,000 · 27°C — fine"
    assert to_whatsapp("You're connected! ✅") == "You're connected! ✅"                   # Wi's own messages keep theirs


def test_a_heading_never_ends_a_message():
    text = "*Intro*\n" + "a " * 1900 + "\n\n*Tips*\n\n• " + "b " * 300
    parts = split_for_whatsapp(text)
    assert not any(p.rstrip().endswith("*Tips*") for p in parts)
    assert any(p.startswith("*Tips*\n\n• ") for p in parts)


def test_sources_stay_in_the_same_message_as_the_answer():
    answer = "*Goa is the best fit.*\n\n*Steps*\n" + "\n".join(f"{i}. Book thing {i} " + "x " * 110 for i in range(1, 7))
    sources = "*Sources*\n" + "\n".join(f"[{i}] https://example.com/page-{i}" for i in range(1, 6))
    text = f"{answer}\n\n{sources}"
    assert split_for_whatsapp(text) == [text]


def test_sources_go_separately_only_when_they_cannot_fit():
    answer = "\n\n".join(f"*S{i}*\n" + "word " * 250 for i in range(3))
    sources = "*Sources*\n" + "\n".join(f"[{i}] https://example.com/" + "p" * 300 for i in range(1, 6))
    parts = split_for_whatsapp(f"{answer}\n\n{sources}")
    assert all(len(p) <= WHATSAPP_MAX_CHARS for p in parts)
    assert parts[-1].startswith("*Sources*") or "*Sources*" in parts[-1]


def test_a_whole_research_sized_answer_is_one_message():
    """Live 2026-11-28: a 1,879-character laptop answer came as two messages."""
    text = "*Pick the ASUS TUF A15.*\n\n*Steps*\n" + "\n".join(f"{i}. Do thing {i} " + "x " * 170 for i in range(1, 6))
    text += "\n\n*Next step:* check the price today.\n\n*Sources*\n[1] https://example.com/a"
    assert 1800 < len(text) < 4000 and split_for_whatsapp(text) == [text]


# ------------------------------------------------- research_with_sources tool

async def test_the_research_tool_adds_the_profile_and_is_sent_verbatim(monkeypatch):
    from wi_super_root.agent.tools import research_tool

    seen = {}

    async def research(question, details, user_id):
        seen.update(question=question, details=details, user_id=user_id)
        return "*Steps*\n1. Reply to your landlord [1].\n\n*Sources*\n[1] Rent law\nhttps://example.com/rent"

    monkeypatch.setattr(research_tool._research, "research", research)
    call = {"name": "research_with_sources", "id": "c1", "type": "tool_call",
            "args": {"question": "is a 15% rent increase allowed?", "details": "landlord's email: 15% from 1 Jan"}}
    state = {"messages": [], "profile": "Lives in: HSR Layout, Bangalore, India\nTime zone: Asia/Kolkata"}
    message = await research_tool.research_with_sources.coroutine(
        question=call["args"]["question"], details=call["args"]["details"],
        config={"configurable": {"user_id": USER}}, state=state,
    )
    text, artifact = message
    assert seen == {"question": "is a 15% rent increase allowed?", "user_id": USER,
                    "details": "landlord's email: 15% from 1 Jan | about the user: Lives in: HSR Layout, Bangalore, India; "
                               "Time zone: Asia/Kolkata"}
    assert artifact == {"kind": research_tool.RESEARCH_ARTIFACT_KIND, "text": text}

    from langchain_core.messages import ToolMessage
    result = {"messages": [HumanMessage("q"), AIMessage("", tool_calls=[call]),
                           ToolMessage(text, tool_call_id="c1", artifact=artifact), AIMessage("### my own rewrite")]}
    assert [m.text for m in graph_module.reply_from_result(result).messages] == [text]


def test_the_profile_is_optional_for_the_research_tool():
    from wi_super_root.agent.tools.research_tool import with_profile

    assert with_profile("budget 20k", None) == "budget 20k"
    assert with_profile("", "Lives in: Pune, India") == "about the user: Lives in: Pune, India"


def test_the_agent_is_told_how_to_use_the_score():
    prompt = graph_module.build_system_prompt(False)
    assert "research_with_sources when the message is marked [Criticality: critical]" in prompt
    assert "look that up first with the right tool" in prompt


async def test_the_turn_is_scored_once_and_a_deferred_message_is_sent_when_needed():
    calls = []

    async def history():
        return []

    from wi_super_root.criticality import client as criticality_client
    original = criticality_client.classify

    async def classify(prompt, context):
        calls.append(prompt)
        return _verdict("critical")

    criticality_client.classify = classify
    try:
        scored = criticality_gate.start("gate", "vague first message", history(), deferred=True)
        assert calls == [] and not scored.launched
        with criticality_gate.routing(scored):
            assert (await criticality_gate.classify_turn("vague first message\nfull details")).band == "critical"
            await criticality_gate.classify_turn("again")                # a second ask reuses the verdict
        assert calls == ["vague first message\nfull details"]

        later = criticality_gate.start("gate", "a draft reply", history(), deferred=True)
        assert (await later.verdict()).band == "critical" and calls[-1] == "a draft reply"   # sent when needed
    finally:
        criticality_client.classify = original
