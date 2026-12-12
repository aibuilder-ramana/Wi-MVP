"""A website account with no WhatsApp number (signed in with Google, or a
guest): the agent still gets the reminders tool while reminders are on, and
the tool asks for the number instead of setting a reminder nobody could get;
the weekly plan check-in is skipped."""
import uuid
from types import SimpleNamespace

import pytest

from wi_super_root.agent import graph
from wi_super_root.agent.answers import plan
from wi_super_root.agent.tools.reminders import reminders_tool


def _flags(monkeypatch, module, on=True, numbers=True):
    flags = SimpleNamespace(nudges_plumbing_enabled=on, nudges_enabled=on,
                            nudges_enabled_for=lambda number: on and numbers and bool(number))
    monkeypatch.setattr(module, "get_data_access_settings", lambda: SimpleNamespace(feature_flags=flags))


def test_a_number_less_account_gets_the_reminders_tool_while_reminders_are_on(monkeypatch):
    _flags(monkeypatch, graph)
    assert graph.reminders_on_for("") and graph.reminders_on_for("+918000000001")
    _flags(monkeypatch, graph, on=False)
    assert not graph.reminders_on_for("")


async def test_the_reminders_tool_asks_for_the_whatsapp_number(monkeypatch):
    _flags(monkeypatch, reminders_tool)

    async def never(*args, **kwargs):
        raise AssertionError("no reminder may be set without a number")

    monkeypatch.setattr(reminders_tool, "handle_command", never)
    config = {"configurable": {"user_id": uuid.uuid4(), "from_number": ""}}
    text, _ = await reminders_tool.manage_reminders.coroutine(action="create", request="remind me at 9 to pay rent",
                                                              config=config)
    assert text == reminders_tool.REGISTER_NUMBER_FOR_REMINDERS and "WhatsApp" in text


async def test_no_weekly_check_in_without_a_number(monkeypatch):
    _flags(monkeypatch, plan)
    assert await plan.weekly_check_in(uuid.uuid4(), "", "plan my week", "k") == ""


