"""A reply made in code (agent/reply/) is written to the account's thread as
if the agent had run, on a real LangGraph graph: on an empty thread and an
existing one, and the next agent turn sees it and runs normally."""
import uuid

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.prebuilt import create_react_agent

from wi_super_root.agent import graph as graph_module
from wi_super_root.tests.test_interrupted_turns import Spy

USER = uuid.uuid4()
CONFIG = {"configurable": {"thread_id": str(USER), "user_id": USER}}


@tool
def get_answer(question: str) -> str:
    """Answers."""
    return "an answer"


async def test_a_code_reply_is_in_the_thread_and_the_next_turn_runs_on_it():
    Spy.seen = []
    agent = create_react_agent(Spy(messages=iter([AIMessage("Sure - what's on tomorrow is nothing.")])), [get_answer],
                               checkpointer=InMemorySaver())
    # An empty thread: a thanks answered in code.
    await graph_module._record(agent, CONFIG, "thanks", "You're welcome!")
    # Answers to clarifying questions: get_answer ran in code.
    call = {"id": "code_1", "name": "get_answer", "args": {"question": "LLD, backend, 2 weeks"}}
    called = [AIMessage("", tool_calls=[call]), ToolMessage("Here's a plan.", tool_call_id="code_1", name="get_answer")]
    await graph_module._record(agent, CONFIG, "backend, 2 weeks", "Here's a plan.", called)

    messages = (await agent.aget_state(CONFIG)).values["messages"]
    assert [type(m).__name__ for m in messages] == [
        "HumanMessage", "AIMessage", "HumanMessage", "AIMessage", "ToolMessage", "AIMessage"]
    assert not (await agent.aget_state(CONFIG)).next                    # nothing left to run

    await agent.ainvoke({"messages": [HumanMessage("what's on tomorrow?")]}, CONFIG)
    seen = [getattr(m, "content", "") for m in Spy.seen[-1]]
    assert "You're welcome!" in seen and "Here's a plan." in seen    # the agent had both as context
