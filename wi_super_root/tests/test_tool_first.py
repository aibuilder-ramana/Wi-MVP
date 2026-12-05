"""Every message starts with a tool call (graph.model_for_step), gpt-4o
choosing which; talking without acting goes through reply_to_user, which
code keeps short - a longer text is an answer, so the user's message goes
to get_answer instead. Live 2026-12-04: "want to prepare for system design"
got a generic list straight from gpt-4o."""
import uuid
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.tools import BASE_TOOLS
from wi_super_root.agent.tools.user import reply_tool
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


def test_reply_to_user_is_a_tool_the_agent_has():
    assert "reply_to_user" in [t.name for t in BASE_TOOLS]


async def test_a_short_question_or_thanks_is_sent_as_written():
    state = {"messages": [HumanMessage("send an email to my landlord")]}
    text, artifact = await reply_tool.reply_to_user.coroutine(
        message="What should the email say?", config=CONFIG, state=state)
    assert artifact == {"kind": reply_tool.REPLY_ARTIFACT_KIND, "text": "What should the email say?"}


async def test_a_long_answer_is_not_sent_the_users_message_goes_to_get_answer(monkeypatch):
    seen = {}

    async def fake_get_answer(question, details, config, state):  # same shape as get_answer_tool.answer
        seen["question"] = question
        return "To get this right for you...", {"kind": "clarify", "text": "To get this right for you...", "topic": "x"}

    monkeypatch.setattr(reply_tool.get_answer_tool, "answer", fake_get_answer)
    generic = "To get started with system design preparation, here's what you can do: " + "core concepts. " * 30
    state = {"messages": [HumanMessage("[Pending-action classifier: UNRELATED] want to prepare for system design.")]}
    text, artifact = await reply_tool.reply_to_user.coroutine(message=generic, config=CONFIG, state=state)
    assert generic not in text and artifact["kind"] == "clarify"
    assert seen["question"] == "want to prepare for system design."       # the user's own words, notes removed


async def test_a_long_answer_with_a_quick_answer_back_is_still_sent_verbatim(monkeypatch):
    async def quick(question, details, config, state):
        return "Goa is best from November to February.", None

    monkeypatch.setattr(reply_tool.get_answer_tool, "answer", quick)
    state = {"messages": [HumanMessage("best time for goa?")]}
    text, artifact = await reply_tool.reply_to_user.coroutine(message="x" * 400, config=CONFIG, state=state)
    assert artifact == {"kind": reply_tool.REPLY_ARTIFACT_KIND, "text": "Goa is best from November to February."}


def test_the_reply_goes_out_exactly_as_written():
    sent = ToolMessage("Which one?", tool_call_id="t", name="reply_to_user",
                       artifact={"kind": reply_tool.REPLY_ARTIFACT_KIND, "text": "Which one - Ravi or the dentist?"})
    result = {"messages": [HumanMessage("yes"), sent]}
    assert graph_module.reply_from_result(result).text == "Which one - Ravi or the dentist?"
