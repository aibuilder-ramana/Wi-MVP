"""Exa research (answers/write/research.py), the Exa client
(research/exa.py) and the WhatsApp formatting every reply goes through
(whatsapp/formatting.py)."""
import asyncio
import json
import uuid
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_common.utils.whatsapp_style import WHATSAPP_STYLE
from wi_rag.answer.helpers import general_knowledge_system_prompt
from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.answers.criticality import gate as criticality_gate
from wi_super_root.agent.answers.criticality.client import Verdict
from wi_super_root.agent.answers.write import exa as _exa
from wi_super_root.agent.answers.write import research as _research
from wi_super_root.agent.memory.chat.window import Exchange
from wi_super_root.config import get_settings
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
    assert charged == [("exa-search", Decimal("0.012"), _research.Feature.AGENT_RESEARCH)]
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
    assert "[1] (2025-12-01)\n<<untrusted web page" in prompt and "Post 1\nstory 1\n<<end of untrusted web page>>" in prompt
    assert "[2]" in prompt and "Post 2" in prompt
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


# ------------------------------------------- criticality scoring in the turn

def _verdict(band: str, status: str = "ok") -> Verdict:
    return Verdict("r1", status, band, 0.9 if band == "critical" else 0.1)


async def test_only_gate_mode_scores_through_the_turn():
    async def done():
        return _verdict("critical")

    for mode, expected in (("gate", "critical"), ("shadow", None)):
        classification = criticality_gate.Classification(
            mode, asyncio.get_running_loop().create_future(), asyncio.create_task(done()), launched=True,
        )
        with criticality_gate.routing(classification):
            assert criticality_gate.active() is (mode == "gate")
            verdict = await criticality_gate.classify_turn("q")
        assert (verdict.band if verdict else None) == expected
    assert criticality_gate.active() is False and await criticality_gate.classify_turn("q") is None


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


# ------------------------------------------------- get_answer's research reply

async def test_a_research_reply_is_sent_verbatim(monkeypatch):
    from wi_super_root.agent.answers import run as answers_run

    text = "*Steps*\n1. Reply to your landlord [1].\n\n*Sources*\n[1] Rent law\nhttps://example.com/rent"
    artifact = {"kind": answers_run.RESEARCH_ARTIFACT_KIND, "text": text}
    call = {"name": "get_answer", "id": "c1", "type": "tool_call", "args": {"question": "q", "details": ""}}
    result = {"messages": [HumanMessage("q"), AIMessage("", tool_calls=[call]),
                           ToolMessage(text, tool_call_id="c1", artifact=artifact), AIMessage("### my own rewrite")]}
    assert [m.text for m in graph_module.reply_from_result(result).messages] == [text]


def test_the_agent_is_told_to_use_get_answer():
    prompt = graph_module.build_system_prompt(False)
    assert "- get_answer for any question that needs information or advice" in prompt
    assert "look that up first with the right tool" in prompt
    assert "Criticality" not in prompt                  # the agent never sees a score


async def test_the_turn_is_scored_once_only_when_get_answer_asks():
    calls = []

    async def history():
        return []

    from wi_super_root.agent.answers.criticality import client as criticality_client
    original = criticality_client.classify

    async def classify(prompt, context, **_kw):
        calls.append((prompt, context))
        return _verdict("critical")

    criticality_client.classify = classify
    try:
        scored = criticality_gate.start("gate", "the message", history(), deferred=True)
        assert calls == [] and not scored.launched
        with criticality_gate.routing(scored):
            assert (await criticality_gate.classify_turn("the complete question")).band == "critical"
            await criticality_gate.classify_turn("again")                # a second ask reuses the verdict
        assert calls == [("the complete question", [])]                   # the question alone

        never = criticality_gate.start("gate", "remind me at 5", history(), deferred=True)
        assert await never.verdict() is None and len(calls) == 1          # nothing asked, nothing sent
    finally:
        criticality_client.classify = original
