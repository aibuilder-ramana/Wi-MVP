"""wi_super_root's MCP client side - one short-lived session per tool call
against a Wi-Bots server. Not pooled/kept-alive: Wi-Bots calls are rare
relative to the rest of the query pipeline (only when the dispatch step
decides a tool applies), so a fresh StreamableHTTP session per call is
simpler and avoids holding an open connection to a separate repo's
service for the (common) case where no call happens at all.
"""
import logging

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import httpx

logger = logging.getLogger("wi_super_root.bots")


class BotCallError(Exception):
    """The MCP call itself failed (connection, protocol error) or the tool
    reported is_error=True - either way, the caller (the dispatch step)
    treats this as "the bot couldn't answer," same as any other pipeline
    step failing, never as a reason to crash the whole query.
    """


async def call_bot_tool(
    server_url: str,
    internal_token: str,
    tool_name: str,
    arguments: dict,
    timeout_seconds: float,
) -> dict:
    """Opens one MCP session against `server_url`, calls `tool_name`, and
    returns its structured_content as a plain dict. `internal_token` goes
    on every HTTP request as a Bearer header - MCP's recommended place for
    transport-level auth, not a tool argument (so it's never something the
    LLM could see or supply itself - see wi_data_access.utils.
    internal_auth's module docstring for why that boundary matters).
    """
    http_client = httpx.AsyncClient(
        headers={"Authorization": f"Bearer {internal_token}"},
        timeout=timeout_seconds,
    )
    try:
        async with streamable_http_client(server_url, http_client=http_client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(
                    tool_name, arguments, read_timeout_seconds=timeout_seconds
                )
    except Exception as error:
        logger.warning("MCP call to %s::%s failed: %s", server_url, tool_name, error)
        raise BotCallError(f"Could not reach {tool_name}: {error}") from error
    finally:
        await http_client.aclose()

    if getattr(result, "is_error", False):
        raise BotCallError(f"{tool_name} returned an error: {result.content}")
    if result.structured_content is not None:
        return result.structured_content
    raise BotCallError(f"{tool_name} returned no structured_content")
