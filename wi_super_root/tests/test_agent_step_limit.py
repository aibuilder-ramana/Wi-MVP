"""AGENT_MAX_TOOL_ROUNDS (graph.py): one turn takes at most that many rounds
of "model -> tools", then ends with Wi's own message instead of LangGraph's
English "need more steps". Runs the real create_react_agent with a fake
model that never stops calling tools - no live model calls."""
import uuid

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.prebuilt import create_react_agent

from wi_super_root.agent import graph as graph_module
from wi_super_root.agent.state import AgentState
from wi_super_root.config import get_settings


class ScriptedModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def _always_calls_a_tool(calls: int = 100) -> ScriptedModel:
    return ScriptedModel(messages=iter(
        AIMessage("", tool_calls=[{"name": "look_up", "args": {"what": str(n)}, "id": f"c{n}"}]) for n in range(calls)
    ))


async def _run(rounds: int) -> tuple[dict, list[str]]:
    ran: list[str] = []

    @tool
    def look_up(what: str) -> str:
        """Looks something up."""
        ran.append(what)
        return "found"

    agent = create_react_agent(_always_calls_a_tool(), [look_up], state_schema=AgentState)
    result = await agent.ainvoke({"messages": [HumanMessage("plan my whole year")]},
                                 config={"recursion_limit": graph_module.recursion_limit(rounds)})
    return result, ran


async def test_a_turn_stops_after_the_set_number_of_rounds_with_wis_own_message():
    result, ran = await _run(3)
    assert len(ran) == 3                                                  # exactly 3 rounds of tools ran
    reply = graph_module.reply_from_result(result)
    assert [m.text for m in reply.messages] == [graph_module.OUT_OF_STEPS_MESSAGE]


async def test_a_turn_that_uses_every_round_still_gets_to_answer():
    model = ScriptedModel(messages=iter([
        AIMessage("", tool_calls=[{"name": "look_up", "args": {"what": "x"}, "id": "c1"}]),
        AIMessage("Here it is."),
    ]))

    @tool
    def look_up(what: str) -> str:
        """Looks something up."""
        return "found"

    agent = create_react_agent(model, [look_up], state_schema=AgentState)
    result = await agent.ainvoke({"messages": [HumanMessage("one thing")]},
                                 config={"recursion_limit": graph_module.recursion_limit(1)})
    assert [m.text for m in graph_module.reply_from_result(result).messages] == ["Here it is."]


def test_every_run_carries_the_limit_from_settings(monkeypatch):
    monkeypatch.setattr(get_settings().agent, "max_tool_rounds", 4)
    config = graph_module._run_config(uuid.uuid4(), "14155550100", None)
    assert config["recursion_limit"] == 10
