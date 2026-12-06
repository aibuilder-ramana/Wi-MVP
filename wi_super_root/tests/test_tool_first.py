"""Every message starts with a tool call (graph.model_for_step), gpt-4o
choosing which; anything that isn't an action is get_answer, so gpt-4o
never answers in its own words. Thanks, rubbish and answers to what is
waiting never reach the agent (agent/reply/). Live 2026-12-04: "want to prepare for system design"
got a generic list straight from gpt-4o."""
import uuid
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.tools import BASE_TOOLS
from wi_super_root.config import get_settings

CONFIG = {"configurable": {"user_id": uuid.uuid4(), "from_number": "910000000000"}}


class FakeModel:
    def __init__(self):
        self.bound = []

    def bind_tools(self, tools, **kwargs):
        self.bound.append(kwargs.get("tool_choice"))
        return SimpleNamespace(tool_choice=kwargs.get("tool_choice"))


@pytest.fixture
def model(monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(graph_module, "build_chat_model", lambda: fake)
    monkeypatch.setattr(get_settings().agent, "provider", "openai")
    monkeypatch.setattr(get_settings().agent, "require_tool_first", True)
    return fake


def _choice(select, messages):
    return select({"messages": messages}, None).tool_choice


def test_the_first_step_must_call_a_tool_later_steps_are_free(model):
    select = graph_module.model_for_step(BASE_TOOLS)
    assert _choice(select, [HumanMessage("want to prepare for system design")]) == "required"
    after_tool = [HumanMessage("what's on tomorrow"), AIMessage("", tool_calls=[{"id": "1", "name": "x", "args": {}}]),
                  ToolMessage("2 meetings", tool_call_id="1")]
    assert _choice(select, after_tool) is None                        # free: write the reply from the result
    next_message = [*after_tool, AIMessage("You have 2 meetings."), HumanMessage("thanks")]
    assert _choice(select, next_message) == "required"                # a new message starts forced again


def test_it_can_be_switched_off(model, monkeypatch):
    monkeypatch.setattr(get_settings().agent, "require_tool_first", False)
    assert _choice(graph_module.model_for_step(BASE_TOOLS), [HumanMessage("hi")]) is None


def test_never_forced_where_the_provider_refuses_it(model, monkeypatch):
    monkeypatch.setattr(get_settings().agent, "provider", "anthropic")
    assert _choice(graph_module.model_for_step(BASE_TOOLS), [HumanMessage("hi")]) is None


def test_it_is_on_by_default():
    assert get_settings().agent.__class__().require_tool_first is True


def test_no_tool_for_talking_or_for_yes_and_no():
    """Thanks, rubbish and answers to what is waiting are handled in code
    (agent/reply/) - the agent only gets new requests."""
    names = [t.name for t in BASE_TOOLS]
    assert not {"reply_to_user", "confirm_pending", "cancel_pending"} & set(names)
    assert "get_answer" in names
