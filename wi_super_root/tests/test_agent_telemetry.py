"""Agent tool metrics: each tool call is counted by tool name and outcome."""
import uuid

from llm_gateway.telemetry import testing
from wi_super_root.telemetry import ToolMetricsCallback


async def test_tool_calls_are_counted_by_tool_and_outcome():
    testing.start_metrics()
    callback = ToolMetricsCallback()
    ok_before = testing.metric_value("wi.agent.tool.calls", tool="search_the_web", outcome="ok")
    err_before = testing.metric_value("wi.agent.tool.calls", tool="manage_reminders", outcome="error")

    first, second = uuid.uuid4(), uuid.uuid4()
    await callback.on_tool_start({"name": "search_the_web"}, "q", run_id=first)
    await callback.on_tool_start({"name": "manage_reminders"}, "q", run_id=second)
    await callback.on_tool_end("answer", run_id=first)
    await callback.on_tool_error(RuntimeError("x"), run_id=second)

    assert testing.metric_value("wi.agent.tool.calls", tool="search_the_web", outcome="ok") == ok_before + 1
    assert testing.metric_value("wi.agent.tool.calls", tool="manage_reminders", outcome="error") == err_before + 1
