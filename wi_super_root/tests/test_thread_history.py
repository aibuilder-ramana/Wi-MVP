"""A button tap is handled outside the graph, so its reply must be written
into the account's thread or the model keeps seeing the question it
answered (see graph.record_assistant_message)."""
import uuid

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.prebuilt import create_react_agent

from wi_super_root.agent import graph as graph_module

pytestmark = pytest.mark.asyncio


class ScriptedModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


@pytest.fixture
def thread(monkeypatch):
    agent = create_react_agent(
        ScriptedModel(messages=iter([AIMessage(content="May I message you here?")])), [], checkpointer=MemorySaver())
    monkeypatch.setattr(graph_module, "get_agent_graph", lambda include_nudges=False: agent)
    return agent


async def _messages(agent, user_id):
    return (await agent.aget_state({"configurable": {"thread_id": str(user_id)}})).values["messages"]


async def test_a_tap_reply_is_appended_to_the_existing_thread(thread):
    user_id = uuid.uuid4()
    await thread.ainvoke({"messages": [("user", "remind me to call Mom")]},
                         config={"configurable": {"thread_id": str(user_id)}})
    await graph_module.record_assistant_message(user_id, "14155550100", "Set - I'll remind you.")
    last = (await _messages(thread, user_id))[-1]
    assert isinstance(last, AIMessage) and last.content == "Set - I'll remind you."


async def test_recording_never_raises_even_when_the_thread_cannot_be_written(monkeypatch):
    def broken(include_nudges=False):
        raise RuntimeError("checkpointer down")

    monkeypatch.setattr(graph_module, "get_agent_graph", broken)
    await graph_module.record_assistant_message(uuid.uuid4(), "14155550100", "Done.")   # must not raise


async def test_the_graph_matching_the_flag_is_the_one_written(monkeypatch):
    chosen = []

    class Fake:
        async def aupdate_state(self, config, values):
            chosen.append(config["configurable"]["thread_id"])

    monkeypatch.setattr(graph_module, "get_agent_graph", lambda include_nudges=False: chosen.append(include_nudges) or Fake())
    user_id = uuid.uuid4()
    await graph_module.record_assistant_message(user_id, "14155550100", "Done.")
    assert chosen[1] == str(user_id)
