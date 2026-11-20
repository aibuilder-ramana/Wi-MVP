"""Raw MCP client for Swiggy's Builders Club servers (Food/Instamart/
Dineout/Scenes) - no SDK is published, so this talks the documented
JSON-RPC-over-HTTP shape directly: POST {server} {"jsonrpc":"2.0",
"method":"tools/call","params":{"name":...,"arguments":...}}.

Response parsing follows Swiggy's own documented readToolData order
(https://mcp.swiggy.com/builders/docs/build/read-tool-results/):
structuredContent when present, else the first text block parsed as
JSON. Error classification follows
https://mcp.swiggy.com/builders/docs/reference/errors.md.
"""
import asyncio
import json
import logging
import random
from typing import Any, Optional, TypedDict

import httpx

logger = logging.getLogger("wi_common.swiggy.client")

BASE_URL = "https://mcp.swiggy.com"

# Tools that place a real order or payment - the server does not
# de-duplicate these, so a retried call after a timeout/5xx can place a
# second real order. Never retried automatically; callers must check
# get_food_orders/track_food_order instead of blindly re-calling these.
NON_IDEMPOTENT_TOOLS = {"place_food_order", "checkout", "book_table", "place_event_order"}

_RETRYABLE_STATUS = {500, 502, 503, 504}
_MAX_RETRIES = 5
_BASE_BACKOFF_SECONDS = 0.5
_MAX_BACKOFF_SECONDS = 8.0


class _ContentBlock(TypedDict, total=False):
    type: str
    text: str


class _ToolResult(TypedDict, total=False):
    """The MCP tools/call `result` object - only the fields read here."""

    isError: bool
    # Whatever JSON the tool returns (a dict or a list) - tool-specific.
    structuredContent: Any
    content: list[_ContentBlock]


class SwiggyAuthError(Exception):
    """401 or JSON-RPC -32001 - the access token is missing/expired.
    Caller should refresh and retry once; a second failure means the
    refresh token itself is dead (REAUTH_REQUIRED)."""


class SwiggyBadInputError(Exception):
    """HTTP 400 / "Invalid ..." / "Missing ..." - a bug in what we sent,
    never retried."""


class SwiggyDomainError(Exception):
    """HTTP 200 but {"success": false, "error": {...}} - a real-world
    failure (restaurant closed, item out of stock, cart invalid), never
    retried."""


def _status_wants_retry(response: httpx.Response, tool_name: str, can_retry: bool) -> bool:
    """Raises for a classified HTTP failure; True for a transient 5xx that may be retried."""
    if response.status_code == 401:
        raise SwiggyAuthError(f"{tool_name}: access token rejected")
    if response.status_code == 400:
        raise SwiggyBadInputError(f"{tool_name}: {response.text}")
    if response.status_code in _RETRYABLE_STATUS:
        if not can_retry:
            response.raise_for_status()
        return True
    response.raise_for_status()
    return False


def _raise_unless_retryable(error: dict[str, Any], tool_name: str, can_retry: bool) -> None:
    """A JSON-RPC error: auth (-32001) and domain errors raise; an internal
    error (-32603) returns so the call is retried, while retries remain."""
    code = error.get("code")
    message = error.get("message", str(error))
    if code == -32001:
        raise SwiggyAuthError(f"{tool_name}: {message}")
    if code == -32603 and can_retry:
        return
    raise SwiggyDomainError(f"{tool_name}: {message}")


async def call_tool(
    server: str, tool_name: str, arguments: dict[str, Any], access_token: str, *, retryable: bool = True,
) -> Any:
    """Calls one MCP tool and returns its parsed payload (the dict/list
    `structuredContent` carries, or the parsed first text block).
    `server` is one of "food", "im" (Instamart), "dineout", "scenes".

    Raises SwiggyAuthError/SwiggyBadInputError/SwiggyDomainError on a
    classified failure, or the last httpx error after exhausting
    retries for a transient one. `retryable` is forced False for any
    tool in NON_IDEMPOTENT_TOOLS regardless of what's passed, since
    retrying those risks a real duplicate order.
    """
    retryable = retryable and tool_name not in NON_IDEMPOTENT_TOOLS
    url = f"{BASE_URL}/{server.lstrip('/')}"
    body = {
        "jsonrpc": "2.0",
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments},
        "id": 1,
    }
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }

    attempt = 0
    while True:
        can_retry = retryable and attempt < _MAX_RETRIES
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                response = await client.post(url, json=body, headers=headers)
        except httpx.HTTPError:
            if not can_retry:
                raise
            await _backoff(attempt)
            attempt += 1
            continue

        if not _status_wants_retry(response, tool_name, can_retry):
            envelope = response.json()
            if "error" not in envelope:
                return _read_tool_data(envelope.get("result", {}), tool_name)
            _raise_unless_retryable(envelope["error"], tool_name, can_retry)
        await _backoff(attempt)
        attempt += 1


def _read_tool_data(result: _ToolResult, tool_name: str) -> Any:
    if result.get("isError"):
        message = _first_text(result) or f"{tool_name} failed"
        raise SwiggyDomainError(message)

    structured = result.get("structuredContent")
    if structured not in (None, {}, []):
        if isinstance(structured, dict) and structured.get("success") is False:
            error = structured.get("error", {})
            raise SwiggyDomainError(error.get("message", f"{tool_name} failed"))
        return structured

    text = _first_text(result)
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return {"text": text}
    if isinstance(parsed, dict) and parsed.get("success") is False:
        error = parsed.get("error", {})
        raise SwiggyDomainError(error.get("message", f"{tool_name} failed"))
    return parsed


def _first_text(result: _ToolResult) -> str | None:
    for block in result.get("content", []) or []:
        if block.get("type") == "text":
            return block.get("text")
    return None


async def _backoff(attempt: int) -> None:
    delay = min(_BASE_BACKOFF_SECONDS * (2 ** attempt), _MAX_BACKOFF_SECONDS)
    await asyncio.sleep(delay * (0.5 + random.random() / 2))  # noqa: S311 - backoff jitter, not security
