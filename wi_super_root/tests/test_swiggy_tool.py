"""Swiggy confirm/cancel when there is nothing valid to act on, and the
connect link. resolve_pending returns either the action or a message (str);
the tools must pass the message straight back and never touch Swiggy."""
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from wi_super_root.agent.tools.approvals import tools as drafts_tools
from wi_super_root.agent.tools.food import swiggy_tool
from wi_super_root.agent.tools.user.connections import swiggy as _swiggy_connection

_USER = uuid.uuid4()
_CONFIG = {"configurable": {"user_id": _USER, "from_number": "+10000000000"}}
_MESSAGE = "There's no pending draft food order to confirm."


class _Session:
    committed = False

    async def commit(self):
        self.committed = True


@pytest.fixture
def no_pending(monkeypatch):
    session = _Session()

    @asynccontextmanager
    async def fake_session():
        yield session

    async def fake_resolve(*_args, **_kwargs):
        return _MESSAGE

    async def must_not_call(*_args, **_kwargs):
        raise AssertionError("Swiggy must not be called without a valid pending order")

    monkeypatch.setattr(swiggy_tool, "_not_enabled", lambda _config: False)
    monkeypatch.setattr(swiggy_tool.db_manager, "session", fake_session)
    monkeypatch.setattr(drafts_tools.pending, "choose", fake_resolve)
    monkeypatch.setattr(swiggy_tool, "authed_swiggy", must_not_call)
    return session


async def test_confirm_returns_message_when_nothing_pending(no_pending):
    content, artifact = await drafts_tools.confirm_pending.coroutine(config=_CONFIG)
    assert content == _MESSAGE and artifact is None
    assert not no_pending.committed


async def test_cancel_returns_message_when_nothing_pending(no_pending):
    assert (await drafts_tools.cancel_pending.coroutine(config=_CONFIG))[0] == _MESSAGE
    assert not no_pending.committed


async def test_connect_link_uses_web_service_url(monkeypatch):
    settings = SimpleNamespace(app=SimpleNamespace(web_service_url="https://beta.example.test/"))
    monkeypatch.setattr(_swiggy_connection, "get_settings", lambda: settings)
    monkeypatch.setattr(_swiggy_connection, "_mint_connect_token", lambda _user: "tok123")
    assert await _swiggy_connection.build_connect_link(_USER) == "https://beta.example.test/connect/swiggy#tok123"
