"""wi_common.swiggy.client.call_tool against a fake MCP server.

HTTP is mocked at the transport boundary (httpx.MockTransport behind the
module's own httpx.AsyncClient), and the retry backoff is replaced by a
recorder, so these run instantly and never reach mcp.swiggy.com.

What matters most here: a tool that places a real order is NEVER retried
(a retry after a timeout can place a second order), and every failure comes
out as the right exception class.
"""
import json

import httpx
import pytest

from wi_common.swiggy import client as swiggy

pytestmark = pytest.mark.asyncio


class FakeMCP:
    def __init__(self, *responses):
        """Each response is an httpx.Response, an exception to raise, or a
        callable(request) -> Response. The last one repeats forever."""
        self.responses = list(responses)
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, Exception):
            raise item
        if callable(item):
            return item(request)
        return item


@pytest.fixture
def backoffs(monkeypatch):
    attempts: list[int] = []

    async def fake_backoff(attempt):
        attempts.append(attempt)

    monkeypatch.setattr(swiggy, "_backoff", fake_backoff)
    return attempts


@pytest.fixture
def mcp(monkeypatch, backoffs):
    holder = {}
    real_async_client = httpx.AsyncClient

    def install(*responses):
        server = FakeMCP(*responses)
        holder["server"] = server

        def factory(*args, **kwargs):
            return real_async_client(*args, transport=httpx.MockTransport(server.handler), **kwargs)

        monkeypatch.setattr(swiggy.httpx, "AsyncClient", factory)
        return server

    return install


def _ok(payload):
    return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": payload})


def _rpc_error(code, message="boom"):
    return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "error": {"code": code, "message": message}})


async def _call(tool="get_addresses", server="food", **kwargs):
    return await swiggy.call_tool(server, tool, {"q": "biryani"}, "access-tok", **kwargs)


# ------------------------------------------------------------ request shape

async def test_sends_a_json_rpc_tools_call_with_a_bearer_token(mcp):
    server = mcp(_ok({"structuredContent": {"addresses": []}}))
    await swiggy.call_tool("/im", "search_products", {"query": "milk"}, "tok-1")
    request = server.requests[0]
    assert str(request.url) == "https://mcp.swiggy.com/im"
    assert request.headers["Authorization"] == "Bearer tok-1"
    assert "text/event-stream" in request.headers["Accept"]
    assert json.loads(request.content) == {
        "jsonrpc": "2.0",
        "method": "tools/call",
        "params": {"name": "search_products", "arguments": {"query": "milk"}},
        "id": 1,
    }


# --------------------------------------------------------- result parsing

async def test_structured_content_wins(mcp):
    mcp(_ok({"structuredContent": {"restaurants": [1]}, "content": [{"type": "text", "text": '{"ignored": 1}'}]}))
    assert await _call() == {"restaurants": [1]}


async def test_structured_list_is_returned_as_is(mcp):
    mcp(_ok({"structuredContent": [{"id": 1}]}))
    assert await _call() == [{"id": 1}]


@pytest.mark.parametrize("empty", [None, {}, []])
async def test_empty_structured_content_falls_back_to_the_first_text_block(mcp, empty):
    mcp(_ok({"structuredContent": empty, "content": [
        {"type": "image", "data": "..."},
        {"type": "text", "text": '{"cart": {"total": 250}}'},
        {"type": "text", "text": '{"second": true}'},
    ]}))
    assert await _call() == {"cart": {"total": 250}}


async def test_non_json_text_is_wrapped(mcp):
    mcp(_ok({"content": [{"type": "text", "text": "Order placed!"}]}))
    assert await _call() == {"text": "Order placed!"}


@pytest.mark.parametrize("result", [{}, {"content": []}, {"content": None}, {"content": [{"type": "text", "text": ""}]}])
async def test_no_content_at_all_is_an_empty_dict(mcp, result):
    mcp(_ok(result))
    assert await _call() == {}


async def test_missing_result_key_is_an_empty_dict(mcp):
    mcp(httpx.Response(200, json={"jsonrpc": "2.0", "id": 1}))
    assert await _call() == {}


async def test_is_error_result_is_a_domain_error_with_the_servers_text(mcp):
    mcp(_ok({"isError": True, "content": [{"type": "text", "text": "Restaurant is closed"}]}))
    with pytest.raises(swiggy.SwiggyDomainError, match="Restaurant is closed"):
        await _call()


async def test_is_error_without_text_names_the_tool(mcp):
    mcp(_ok({"isError": True}))
    with pytest.raises(swiggy.SwiggyDomainError, match="get_food_cart failed"):
        await _call("get_food_cart")


async def test_structured_success_false_is_a_domain_error(mcp, backoffs):
    mcp(_ok({"structuredContent": {"success": False, "error": {"message": "Item out of stock"}}}))
    with pytest.raises(swiggy.SwiggyDomainError, match="Item out of stock"):
        await _call()
    assert backoffs == []  # never retried


async def test_structured_success_false_without_a_message(mcp):
    mcp(_ok({"structuredContent": {"success": False}}))
    with pytest.raises(swiggy.SwiggyDomainError, match="update_food_cart failed"):
        await _call("update_food_cart")


async def test_text_success_false_is_a_domain_error(mcp):
    mcp(_ok({"content": [{"type": "text", "text": json.dumps({"success": False, "error": {"message": "Cart invalid"}})}]}))
    with pytest.raises(swiggy.SwiggyDomainError, match="Cart invalid"):
        await _call()


async def test_text_success_false_without_a_message(mcp):
    mcp(_ok({"content": [{"type": "text", "text": '{"success": false}'}]}))
    with pytest.raises(swiggy.SwiggyDomainError, match="get_addresses failed"):
        await _call()


# ------------------------------------------------------ HTTP classification

async def test_401_is_an_auth_error_and_never_retried(mcp, backoffs):
    server = mcp(httpx.Response(401, json={"error": "invalid_token"}))
    with pytest.raises(swiggy.SwiggyAuthError, match="access token rejected"):
        await _call()
    assert len(server.requests) == 1 and backoffs == []


async def test_rpc_32001_is_an_auth_error(mcp):
    mcp(_rpc_error(-32001, "Token expired"))
    with pytest.raises(swiggy.SwiggyAuthError, match="Token expired"):
        await _call()


async def test_400_is_bad_input_with_the_servers_text(mcp, backoffs):
    mcp(httpx.Response(400, text="Missing addressId"))
    with pytest.raises(swiggy.SwiggyBadInputError, match="Missing addressId"):
        await _call()
    assert backoffs == []


async def test_other_rpc_errors_are_domain_errors(mcp, backoffs):
    mcp(_rpc_error(-32602, "Invalid params"))
    with pytest.raises(swiggy.SwiggyDomainError, match="Invalid params"):
        await _call()
    assert backoffs == []


async def test_an_rpc_error_without_a_message_uses_the_whole_error(mcp):
    mcp(httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "error": {"code": 7}}))
    with pytest.raises(swiggy.SwiggyDomainError, match="'code': 7"):
        await _call()


async def test_rate_limit_429_is_raised_not_retried(mcp, backoffs):
    # 429 is not in the retryable set: it surfaces as the raw HTTP error.
    server = mcp(httpx.Response(429, text="slow down"))
    with pytest.raises(httpx.HTTPStatusError) as excinfo:
        await _call()
    assert excinfo.value.response.status_code == 429
    assert len(server.requests) == 1 and backoffs == []


async def test_a_non_json_200_body_raises(mcp):
    mcp(httpx.Response(200, text="<html>maintenance</html>"))
    with pytest.raises(ValueError):
        await _call()


# ----------------------------------------------------------------- retries

@pytest.mark.parametrize("status", [500, 502, 503, 504])
async def test_transient_5xx_is_retried_then_succeeds(mcp, backoffs, status):
    server = mcp(httpx.Response(status), httpx.Response(status), _ok({"structuredContent": {"ok": True}}))
    assert await _call() == {"ok": True}
    assert len(server.requests) == 3
    assert backoffs == [0, 1]


async def test_5xx_gives_up_after_max_retries(mcp, backoffs):
    server = mcp(httpx.Response(503))
    with pytest.raises(httpx.HTTPStatusError):
        await _call()
    assert len(server.requests) == swiggy._MAX_RETRIES + 1
    assert backoffs == list(range(swiggy._MAX_RETRIES))


async def test_timeouts_are_retried_then_succeed(mcp, backoffs):
    server = mcp(httpx.ReadTimeout("slow"), httpx.ConnectError("refused"), _ok({"structuredContent": {"ok": 1}}))
    assert await _call() == {"ok": 1}
    assert len(server.requests) == 3 and backoffs == [0, 1]


async def test_timeouts_give_up_after_max_retries_with_the_last_error(mcp, backoffs):
    server = mcp(httpx.ReadTimeout("slow"))
    with pytest.raises(httpx.ReadTimeout):
        await _call()
    assert len(server.requests) == swiggy._MAX_RETRIES + 1


async def test_rpc_internal_error_is_retried(mcp, backoffs):
    server = mcp(_rpc_error(-32603, "internal"), _ok({"structuredContent": {"ok": 2}}))
    assert await _call() == {"ok": 2}
    assert len(server.requests) == 2 and backoffs == [0]


async def test_rpc_internal_error_becomes_a_domain_error_after_max_retries(mcp, backoffs):
    server = mcp(_rpc_error(-32603, "internal"))
    with pytest.raises(swiggy.SwiggyDomainError, match="internal"):
        await _call()
    assert len(server.requests) == swiggy._MAX_RETRIES + 1


async def test_retryable_false_disables_retries(mcp, backoffs):
    server = mcp(httpx.Response(502))
    with pytest.raises(httpx.HTTPStatusError):
        await _call(retryable=False)
    assert len(server.requests) == 1 and backoffs == []


@pytest.mark.parametrize("tool", sorted(swiggy.NON_IDEMPOTENT_TOOLS))
@pytest.mark.parametrize("failure", [
    httpx.ReadTimeout("slow"),
    httpx.Response(504),
    _rpc_error(-32603, "internal"),
])
async def test_order_placing_tools_are_never_retried(mcp, backoffs, tool, failure):
    server = mcp(failure)
    with pytest.raises((httpx.HTTPError, swiggy.SwiggyDomainError)):
        await _call(tool, retryable=True)
    assert len(server.requests) == 1, "a retried order can be placed twice"
    assert backoffs == []


# ----------------------------------------------------------------- backoff

async def test_backoff_is_exponential_capped_and_jittered(monkeypatch):
    sleeps: list[float] = []

    async def fake_sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(swiggy.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(swiggy.random, "random", lambda: 1.0)  # jitter factor 1.0
    for attempt in range(7):
        await swiggy._backoff(attempt)
    assert sleeps == [0.5, 1.0, 2.0, 4.0, 8.0, 8.0, 8.0]

    sleeps.clear()
    monkeypatch.setattr(swiggy.random, "random", lambda: 0.0)  # jitter factor 0.5
    await swiggy._backoff(2)
    assert sleeps == [1.0]
