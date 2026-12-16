"""No Google, no draft (live 2026-12-16): an email or a calendar event that
needs Google asks to connect it first, instead of a draft whose send later
fails. connections.google.connect_first decides."""
import uuid

import pytest

from wi_super_root.agent.connections import google
from wi_super_root.agent.tools.google import calendar_tool, email_tool

# The calendar side: test_calendar_tool.py test_without_google_an_event_is_the_connect_prompt_not_a_draft.

PROMPT = ("Connect your Google account so Wi can read your email and calendar.", {"kind": "connect_prompt"})


@pytest.fixture
def no_google(monkeypatch):
    drafted = []

    async def prompt(_user_id):
        return PROMPT

    async def create(*args, **kwargs):
        drafted.append(args)

    monkeypatch.setattr(email_tool, "connect_first", prompt)
    monkeypatch.setattr(calendar_tool, "connect_first", prompt)
    monkeypatch.setattr(email_tool, "create_pending_action", create)
    monkeypatch.setattr(calendar_tool, "create_pending_action", create)
    return drafted


async def test_an_email_without_google_is_the_connect_prompt_not_a_draft(no_google):
    assert await email_tool.make_draft(uuid.uuid4(), "a@b.test", "Hi", "the report") == PROMPT
    assert no_google == []


async def test_connect_first_is_none_with_an_active_google_account(monkeypatch):
    async def one(_user_id):
        return [object()]

    monkeypatch.setattr(google, "active_connections", one)
    assert await google.connect_first(uuid.uuid4()) is None
