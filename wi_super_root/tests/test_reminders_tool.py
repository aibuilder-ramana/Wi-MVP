"""The manage_reminders adapter: flag gating, the envelope it passes to
wi_nudges, artifacts, and failure handling."""
import uuid

import pytest

from wi_common.config import get_settings
from wi_nudges import NudgeReply, NudgeStatus
from wi_super_root.agent.tools.reminders import reminders_tool as nudges_tool
from wi_super_root.agent.tools.reminders.reminders_tool import REMINDER_ARTIFACT_KIND, manage_reminders

USER_ID = uuid.uuid4()
CONFIG = {"configurable": {"user_id": USER_ID, "from_number": "14155550100", "inbound_message_id": "wamid.IN"}}


def call(**args):
    return manage_reminders.ainvoke({"name": "manage_reminders", "args": args, "id": "call-1", "type": "tool_call"}, config=CONFIG)


@pytest.fixture
def enabled(monkeypatch):
    flags = get_settings().feature_flags
    monkeypatch.setattr(flags, "nudges_plumbing_enabled", True)
    monkeypatch.setattr(flags, "nudges_enabled", True)
    monkeypatch.setattr(flags, "nudges_allowlist", "14155550100")      # the number CONFIG calls from


def test_the_tool_returns_directly_with_an_artifact():
    assert manage_reminders.return_direct is True
    assert manage_reminders.response_format == "content_and_artifact"


async def test_the_reply_text_and_buttons_come_back_as_content_and_artifact(enabled, monkeypatch):
    seen = {}

    async def fake_handle(ctx, command, llm_complete=None):
        seen.update(ctx=ctx, command=command, llm=llm_complete)
        return NudgeReply(status=NudgeStatus.COMPLETED, text="Set - I'll remind you to call Mom tomorrow.",
                          buttons=[{"id": "nudge:undo:1", "title": "Undo"}])

    monkeypatch.setattr(nudges_tool, "handle_command", fake_handle)
    message = await call(action="create", request="remind me to call mom tomorrow at 3", title="call Mom",
                         when_text="tomorrow at 3")
    assert message.content == "Set - I'll remind you to call Mom tomorrow."
    assert message.artifact["kind"] == REMINDER_ARTIFACT_KIND and message.artifact["status"] == "completed"
    assert message.artifact["buttons"] == [{"id": "nudge:undo:1", "title": "Undo"}]
    assert seen["ctx"].user_id == USER_ID and seen["ctx"].inbound_message_id == "wamid.IN"
    assert seen["ctx"].from_number == "14155550100" and seen["ctx"].now.tzinfo is not None
    command = seen["command"]
    assert (command.action, command.title, command.when_text, command.kind) == ("create", "call Mom", "tomorrow at 3", "todo")
    assert command.request == "remind me to call mom tomorrow at 3" and command.scope == "unspecified"
    assert seen["llm"] is nudges_tool._llm_complete


async def test_the_model_cannot_pass_a_timestamp_field(enabled):
    assert "start_iso" not in manage_reminders.args and "due_at" not in manage_reminders.args
    assert set(manage_reminders.args) == {"action", "request", "title", "kind", "when_text", "target_text", "scope", "setting", "why"}


async def test_a_number_not_enabled_gets_an_unavailable_reply_and_nothing_runs(monkeypatch):
    flags = get_settings().feature_flags
    monkeypatch.setattr(flags, "nudges_plumbing_enabled", True)
    monkeypatch.setattr(flags, "nudges_enabled", True)
    monkeypatch.setattr(flags, "nudges_allowlist", "19998887777")

    async def must_not_run(*args, **kwargs):
        pytest.fail("handle_command must not run for a non-allowlisted number")

    monkeypatch.setattr(nudges_tool, "handle_command", must_not_run)
    message = await call(action="create", request="remind me", title="x", when_text="tomorrow")
    assert message.artifact["status"] == "temporarily_unavailable" and "aren't available" in message.content


async def test_the_default_off_flag_disables_the_tool(monkeypatch):
    monkeypatch.setattr(get_settings().feature_flags, "nudges_enabled", False)
    message = await call(action="list", request="what reminders do I have")
    assert message.artifact["status"] == "temporarily_unavailable"


async def test_a_failure_never_reads_as_reminder_set(enabled, monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("db down")

    monkeypatch.setattr(nudges_tool, "handle_command", boom)
    message = await call(action="create", request="remind me", title="call Mom", when_text="tomorrow")
    assert message.artifact["status"] == "temporarily_unavailable"
    assert "nothing was changed" in message.content and "Set" not in message.content


async def test_the_allowlist_accepts_a_number_typed_with_a_plus(monkeypatch, enabled):
    monkeypatch.setattr(get_settings().feature_flags, "nudges_allowlist", "+1 (415) 555-0100")

    async def fake_handle(ctx, command, llm_complete=None):
        return NudgeReply(status=NudgeStatus.COMPLETED, text="ok")

    monkeypatch.setattr(nudges_tool, "handle_command", fake_handle)
    assert (await call(action="list", request="x")).content == "ok"
