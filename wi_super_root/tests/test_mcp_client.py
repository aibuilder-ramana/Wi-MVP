"""call_bot_tool's contract: structured_content comes back as a plain
dict, is_error and connection failures both raise BotCallError (never a
raw exception type the dispatch step would need to know about), and the
internal token goes on the HTTP client, never in the tool arguments.
"""
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from wi_super_root.bots.mcp_client import BotCallError, call_bot_tool


def _fake_result(structured_content=None, is_error=False):
    result = MagicMock()
    result.is_error = is_error
    result.structured_content = structured_content
    result.content = ["error detail"] if is_error else []
    return result


def _patch_mcp(call_tool_return=None, call_tool_side_effect=None, init_side_effect=None):
    @asynccontextmanager
    async def fake_streamable_http_client(url, http_client=None):
        yield (AsyncMock(), AsyncMock())

    fake_session = AsyncMock()
    fake_session.__aenter__.return_value = fake_session
    fake_session.initialize = AsyncMock(side_effect=init_side_effect)
    fake_session.call_tool = AsyncMock(return_value=call_tool_return, side_effect=call_tool_side_effect)

    return patch(
        "wi_super_root.bots.mcp_client.streamable_http_client", new=fake_streamable_http_client
    ), patch("wi_super_root.bots.mcp_client.ClientSession", return_value=fake_session), fake_session


@pytest.mark.asyncio
async def test_returns_structured_content_on_success():
    patch_transport, patch_session, fake_session = _patch_mcp(
        call_tool_return=_fake_result(structured_content={"items": [1, 2]})
    )
    with patch_transport, patch_session:
        result = await call_bot_tool("http://bot/mcp", "tok", "email_search", {"query": "today"}, 10.0)

    assert result == {"items": [1, 2]}
    fake_session.call_tool.assert_awaited_once()
    assert fake_session.call_tool.call_args.args[0] == "email_search"
    assert fake_session.call_tool.call_args.args[1] == {"query": "today"}


@pytest.mark.asyncio
async def test_is_error_raises_bot_call_error():
    patch_transport, patch_session, _ = _patch_mcp(call_tool_return=_fake_result(is_error=True))
    with patch_transport, patch_session:
        with pytest.raises(BotCallError):
            await call_bot_tool("http://bot/mcp", "tok", "email_search", {}, 10.0)


@pytest.mark.asyncio
async def test_missing_structured_content_raises_bot_call_error():
    patch_transport, patch_session, _ = _patch_mcp(call_tool_return=_fake_result(structured_content=None))
    with patch_transport, patch_session:
        with pytest.raises(BotCallError):
            await call_bot_tool("http://bot/mcp", "tok", "email_search", {}, 10.0)


@pytest.mark.asyncio
async def test_connection_failure_raises_bot_call_error():
    patch_transport, patch_session, _ = _patch_mcp(init_side_effect=ConnectionError("unreachable"))
    with patch_transport, patch_session:
        with pytest.raises(BotCallError):
            await call_bot_tool("http://bot/mcp", "tok", "email_search", {}, 10.0)


@pytest.mark.asyncio
async def test_token_goes_on_the_http_client_not_tool_arguments():
    captured = {}

    @asynccontextmanager
    async def fake_streamable_http_client(url, http_client=None):
        captured["auth_header"] = http_client.headers.get("Authorization")
        yield (AsyncMock(), AsyncMock())

    fake_session = AsyncMock()
    fake_session.__aenter__.return_value = fake_session
    fake_session.call_tool = AsyncMock(return_value=_fake_result(structured_content={}))

    with patch("wi_super_root.bots.mcp_client.streamable_http_client", new=fake_streamable_http_client), \
         patch("wi_super_root.bots.mcp_client.ClientSession", return_value=fake_session):
        await call_bot_tool("http://bot/mcp", "secret-token", "email_search", {"query": "x"}, 10.0)

    assert captured["auth_header"] == "Bearer secret-token"
    assert "token" not in fake_session.call_tool.call_args.args[1]
