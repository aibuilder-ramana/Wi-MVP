"""get_answer: one tool, the score decides. At or above RESEARCH_THRESHOLD
-> Exa research, sent verbatim; below it, a failed score or no score -> the
quick web answer, back to the agent."""
import uuid

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_super_root.agent.answers import plan as answer_plan
from wi_super_root.agent.answers import run as answers_run
from wi_super_root.agent.answers.criticality import gate as criticality_gate
from wi_super_root.agent.answers.criticality.client import Verdict
from wi_super_root.agent.answers.write import research as answer_research
from wi_super_root.agent.answers.write import web_search as answer_web_search
from wi_super_root.agent.tools.answers import get_answer_tool as tool_module

USER = uuid.uuid4()
CONFIG = {"configurable": {"user_id": USER}}
STATE = {"timezone": "Asia/Kolkata", "profile": "Lives in: HSR Layout, Bangalore", "messages": [
    HumanMessage("bachelor trip in Dec"), AIMessage("Where from?"), ToolMessage("an email body", tool_call_id="t"),
    HumanMessage("[Pending-action classifier: CONFIRM] from Hyderabad, 6 of us"),
]}


@pytest.fixture
def calls(monkeypatch):
    seen = {"scored": [], "research": [], "quick": []}

    async def research(question, details, user_id):
        seen["research"].append((question, details, user_id))
        return "*Steps*\n1. Do this\n\n*Sources*\n[1] example"

    async def quick(question, *, user_id, tz_name, about_user):
        seen["quick"].append((question, tz_name, about_user))
        return "Goa"

    monkeypatch.setattr(answer_research, "research", research)
    monkeypatch.setattr(answer_web_search, "quick_answer", quick)
    return seen


def score(monkeypatch, calls, verdict):
    async def classify_turn(question, about_user=""):
        calls["scored"].append(question)
        calls.setdefault("about_user", []).append(about_user)
        return verdict
    monkeypatch.setattr(criticality_gate, "classify_turn", classify_turn)


async def ask(question="landlord wants me out in 3 days, what can I do?", details="Bangalore, renting 2 years"):
    return await tool_module.get_answer.coroutine(question=question, details=details, config=CONFIG, state=STATE)


async def test_a_score_at_the_threshold_gets_research_sent_verbatim(monkeypatch, calls):
    score(monkeypatch, calls, Verdict("r", "ok", "critical", 0.85))
    text, artifact = await ask()
    assert artifact == {"kind": answers_run.RESEARCH_ARTIFACT_KIND, "text": text,
                        "question": "landlord wants me out in 3 days, what can I do?"}
    assert calls["quick"] == []
    question, details, user_id = calls["research"][0]
    assert details == "Bangalore, renting 2 years | about the user: Lives in: HSR Layout, Bangalore" and user_id == USER
    assert calls["scored"] == ["landlord wants me out in 3 days, what can I do?"]     # once, the question alone


@pytest.mark.parametrize("verdict", [
    Verdict("r", "ok", "uncertain", 0.84),        # just below
    Verdict("r", "ok", "non_critical", 0.01),
    Verdict("r", "timeout"),                      # the service failed
    None,                                         # not scored (not gate mode)
])
async def test_anything_else_gets_the_quick_answer_back_to_the_agent(monkeypatch, calls, verdict):
    score(monkeypatch, calls, verdict)
    assert await ask("capital of Australia?", "") == ("Goa", None)
    assert calls["research"] == []
    question, tz_name, about_user = calls["quick"][0]
    assert question == "capital of Australia?" and tz_name == "Asia/Kolkata"
    assert about_user == (
        "time zone Asia/Kolkata; about the user: Lives in: HSR Layout, Bangalore; "
        "their recent messages, oldest first: bachelor trip in Dec | from Hyderabad, 6 of us"
    )                                             # Wi's notes, replies and tool results never go


def test_the_quick_answer_with_nothing_known_sends_nothing_extra():
    assert answers_run.about_user({"messages": []}) == ""


def test_the_profile_is_optional():
    assert answers_run.with_profile("budget 1L", None) == "budget 1L"
    assert answers_run.with_profile("", "Lives in: Pune") == "about the user: Lives in: Pune"


def test_research_and_web_search_are_not_agent_tools():
    from wi_super_root.agent.tools import ALL_TOOLS
    names = {t.name for t in ALL_TOOLS}
    assert "get_answer" in names and not {"search_the_web", "research_with_sources"} & names


@pytest.mark.parametrize(("verdict", "deep"), [
    (Verdict("r", "ok", "critical", 0.85), True),
    (Verdict("r", "ok", "critical", 0.99), True),
    (Verdict("r", "ok", "uncertain", 0.8499), False),
    (Verdict("r", "provider_error"), False),
    (None, False),
])
def test_goes_deep_is_the_threshold(verdict, deep):
    assert criticality_gate.goes_deep(verdict) is deep


async def test_what_wi_knows_about_the_user_goes_with_the_score(monkeypatch, calls):
    score(monkeypatch, calls, Verdict("r", "ok", "uncertain", 0.5))
    state = {**STATE, "about_user": "Lives in: HSR Layout, Bangalore\nPreference: Vegetarian"}
    await tool_module.get_answer.coroutine(question="dinner ideas?", details="", config=CONFIG, state=state)
    assert calls["about_user"] == ["Lives in: HSR Layout, Bangalore\nPreference: Vegetarian"]
