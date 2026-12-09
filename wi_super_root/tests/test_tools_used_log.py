"""One log line per turn with the tools it used (agent/graph.py, W-017):
names, result kinds, sizes and failures - never the content."""
import logging

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from wi_super_root.agent import graph


def _turn():
    call = {"id": "c1", "name": "find_events", "args": {"query": "skin care"}}
    return [
        HumanMessage("what's on tomorrow"),
        ToolMessage("old result", tool_call_id="c0", name="get_upcoming_events"),     # an earlier turn
        AIMessage("..."),
        HumanMessage("resend the skin care invite"),
        AIMessage("", tool_calls=[call]),
        ToolMessage("No events matching \"skin care\"", tool_call_id="c1", name="find_events"),
        ToolMessage("", tool_call_id="c2", name="get_upcoming_events", artifact={"kind": "connect_prompt"}),
        ToolMessage("boom", tool_call_id="c3", name="draft_create_event", status="error"),
    ]


def test_only_this_turns_tools_are_listed_with_their_result_kind():
    assert graph.tools_used(_turn()) == [
        {"tool": "find_events", "result": "text", "chars": 30, "error": False},
        {"tool": "get_upcoming_events", "result": "connect_prompt", "chars": 0, "error": False},
        {"tool": "draft_create_event", "result": "text", "chars": 4, "error": True},
    ]


def test_the_log_line_never_carries_the_content(caplog):
    with caplog.at_level(logging.INFO, logger="wi_super_root.agent.graph"):
        graph.log_tools_used(_turn())
    [record] = [r for r in caplog.records if r.getMessage() == "tools used"]
    assert record.tool_count == 3 and record.tool_errors == 1
    assert "skin care" not in str(record.tools) and "boom" not in str(record.tools)


def test_a_turn_without_tools_logs_none():
    assert graph.tools_used([HumanMessage("hi"), AIMessage("hello")]) == []
