"""A website visitor before signing up (owner, 2026-12-16): 3 free messages
for questions; anything past an answer asks them to sign up with WhatsApp.

The visitor agent has only get_answer and sign_up_first; which agent serves
a turn is read from the account itself (graph.is_visitor), never from the
caller. No model is called here."""
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from wi_super_root import evals
from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.system_prompt import VISITOR_NOTE, build_system_prompt, build_visitor_prompt
from wi_super_root.agent.tools import ALL_TOOLS, VISITOR_TOOLS
from wi_super_root.agent.tools.user.sign_up_tool import SIGN_UP_BUTTON_ID, SIGN_UP_PATH, sign_up_first


def test_a_visitor_can_only_get_answers_or_be_asked_to_sign_up():
    assert [t.name for t in VISITOR_TOOLS] == ["get_answer", "sign_up_first"]
    assert "sign_up_first" not in [t.name for t in ALL_TOOLS]      # a signed-up account never gets it


def test_the_visitor_prompt_is_the_base_prompt_plus_what_a_visitor_cannot_do():
    assert build_visitor_prompt() == build_system_prompt(False) + VISITOR_NOTE
    assert "sign_up_first" in VISITOR_NOTE and "WhatsApp" in VISITOR_NOTE


@pytest.mark.parametrize("needs, words", [("reminders", "set reminders"), ("email", "your email"),
                                          ("expert", "an expert"), ("anything", "do that")])
async def test_sign_up_first_is_a_sign_up_button_kept_verbatim(needs, words):
    message = await sign_up_first.ainvoke({"type": "tool_call", "id": "c1", "name": "sign_up_first",
                                           "args": {"needs": needs}})
    artifact = message.artifact
    assert words in artifact["text"] and "WhatsApp" in artifact["text"]
    assert artifact["kind"] in graph_module._VERBATIM_ARTIFACT_KINDS
    assert artifact["buttons"] == [{"id": SIGN_UP_BUTTON_ID, "title": "Sign up with WhatsApp", "url": SIGN_UP_PATH}]


def test_the_visitor_agent_is_built_once_and_apart_from_the_others(monkeypatch):
    built = []
    monkeypatch.setattr(graph_module, "_graphs", {})
    monkeypatch.setattr(graph_module, "build_agent_graph",
                        lambda include=False, visitor=False: built.append((include, visitor)) or object())
    visitor = graph_module.get_visitor_graph()
    member = graph_module.get_agent_graph(False)
    assert visitor is not member and graph_module.get_visitor_graph() is visitor
    assert built == [(False, True), (False, False)]


def _accounts(monkeypatch, row):
    class _Session:
        async def get(self, _model, _id):
            if isinstance(row, Exception):
                raise row
            return row

    @asynccontextmanager
    async def session():
        yield _Session()

    monkeypatch.setattr(graph_module.db_manager, "session", session)


@pytest.mark.parametrize("row, visitor", [
    (SimpleNamespace(preferences={"guest": True, "guest_messages": 1}), True),
    (SimpleNamespace(preferences={}), False),
    (SimpleNamespace(preferences=None), False),
    (None, False),
    (RuntimeError("database down"), False),
])
async def test_only_a_guest_account_is_a_visitor(monkeypatch, row, visitor):
    _accounts(monkeypatch, row)
    assert await graph_module.is_visitor(uuid.uuid4()) is visitor


class _Stub:
    async def ainvoke(self, state, config):
        return {"messages": [HumanMessage("q"), AIMessage("answer")]}


async def test_a_guest_turn_is_served_by_the_visitor_agent(monkeypatch):
    picked = []
    _accounts(monkeypatch, SimpleNamespace(preferences={"guest": True}))
    monkeypatch.setattr(graph_module, "get_visitor_graph", lambda: picked.append("visitor") or _Stub())
    monkeypatch.setattr(graph_module, "get_agent_graph", lambda include=False: picked.append("member") or _Stub())

    async def nothing_waiting(graph, user_id, question):
        return graph_module.router.NEW, []

    async def no_timezone(user_id, phone):
        return None, "unknown"

    async def no_repair(graph, user_id):
        return None

    monkeypatch.setattr(graph_module, "_route", nothing_waiting)
    monkeypatch.setattr(graph_module, "resolve_timezone", no_timezone)
    monkeypatch.setattr(graph_module, "_repair", no_repair)
    monkeypatch.setattr(graph_module, "_turn_inputs", lambda config, q: _inputs())
    await graph_module.ainvoke_agent(uuid.uuid4(), "", "remind me at 9")
    assert picked == ["visitor"]


async def _inputs():
    return {}


def test_the_visitor_eval_cases_use_only_the_visitor_tools():
    names = {t.name for t in VISITOR_TOOLS}
    cases = [c for c in evals.CASES if c.name.startswith("visitor_")]
    assert len(cases) == 2 and sum(len(c.turns) for c in cases) >= 6
    for case in cases:
        for turn in case.turns:
            assert turn.visitor and turn.web and turn.from_number == ""
            assert set(turn.expect_any_of) <= names
