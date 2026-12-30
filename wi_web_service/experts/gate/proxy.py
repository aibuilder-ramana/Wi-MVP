"""The gate: forwards the expert routes of table.py to wi-expert.

Registered ahead of every router and of the /experts front's catch-all
(main.py), so a request for a table route reaches this code first. There is
no switch: since S04 the expert code lives only in wi-expert, and this is the
only way to it.

What crosses, both ways, is decided here and nowhere else:

Request  method, path, query and body (streamed, with a size cap); only the
         headers in _REQUEST_HEADERS; the Cookie header minus the session
         cookie (the OAuth state/PKCE cookies of the Google flows travel;
         the session never leaves this service). Whatever the caller sent
         as X-Wi-User-Id is dropped: the id is the gate's to set, from the
         session. A signed-in route also gets the service token. A service
         route (Auth.SERVICE) keeps the caller's own X-Service-Token and
         gets no user, so the gate can never lend its token to an anonymous
         caller.
Answer   status, body (streamed, never buffered, so an event stream lives),
         and only the headers in _RESPONSE_HEADERS, Set-Cookie included
         (every one of them) and Location as it is (redirects are not
         followed). The security headers of the answer are this service's own.

wi-expert down or too slow is a 502 here, logged as an error. Neither bodies
nor cookies are ever logged (personal data, and what the expert teaches).
"""
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from http.cookies import SimpleCookie
from urllib.parse import quote

import anyio
import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from llm_gateway.telemetry import current_trace_id
from wi_common.db.models import User
from wi_common.security.gate import REQUEST_ID_HEADER, USER_ID_HEADER
from wi_common.security.public_hosts import PUBLIC_HOST_HEADER, public_host
from wi_common.security.service_auth import SERVICE_TOKEN_HEADER, service_headers
from wi_web_service.auth.session import SESSION_COOKIE, get_current_user, get_signed_in_user_or_none
from wi_web_service.config import get_settings
from wi_web_service.experts.gate.demo_inbox import DEMO_AS_COOKIE, acting_user
from wi_web_service.experts.gate.table import ROUTES, Auth, GateRoute, Mark, match_order

logger = logging.getLogger("wi_web_service.experts.gate")

_REQUEST_HEADERS = frozenset({
    "accept", "accept-language", "content-type", "content-length", "user-agent",
    "if-none-match",
    "last-event-id",      # an event stream resuming after a drop
})
_RESPONSE_HEADERS = frozenset({
    "content-type", "content-length", "content-encoding", "content-disposition", "content-language",
    "location", "set-cookie", "cache-control", "etag", "last-modified", "retry-after", "vary",
    "referrer-policy",
    "x-accel-buffering",  # an event stream: do not buffer it at the edge
})

CONNECT_SECONDS = 5.0
API_READ_SECONDS = 120.0          # some answers wait for a model
UPLOAD_READ_SECONDS = 180.0
WRITE_SECONDS = 30.0
# The biggest file any expert route accepts is 10 MB (an ID photo, a voice
# note); the route itself enforces its own limit with its own answer. This is
# only the ceiling above all of them, so nothing unbounded reaches wi-expert.
MAX_UPLOAD_BODY_BYTES = 12 * 1024 * 1024
MAX_BODY_BYTES = 1024 * 1024


# --- the connection to wi-expert ---------------------------------------------

_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            base_url=get_settings().app.expert_server_url,
            # No cap on open connections: every event stream holds one for as long as
            # the browser stays, and a cap would starve the API calls behind them.
            limits=httpx.Limits(max_connections=None, max_keepalive_connections=50),
            follow_redirects=False,
        )
    return _client


def use_client(client: httpx.AsyncClient | None) -> httpx.AsyncClient | None:
    """Swaps the connection to wi-expert and returns the previous one (tests
    point it at a fake wi-expert)."""
    global _client
    previous, _client = _client, client
    return previous


async def close_client() -> None:
    global _client
    client, _client = _client, None
    if client is not None:
        await client.aclose()


def _timeout(route: GateRoute) -> httpx.Timeout:
    if Mark.SSE in route.marks:
        read: float | None = None
    elif Mark.UPLOAD in route.marks:
        read = UPLOAD_READ_SECONDS
    else:
        read = API_READ_SECONDS
    return httpx.Timeout(connect=CONNECT_SECONDS, read=read, write=WRITE_SECONDS, pool=CONNECT_SECONDS)


# --- what goes to wi-expert -------------------------------------------------

def _forwarded_cookie(header: str | None) -> str | None:
    """The browser's Cookie header without the session cookie, or None."""
    if not header:
        return None
    jar: SimpleCookie = SimpleCookie()
    try:
        jar.load(header)
    except Exception:  # noqa: BLE001 - a malformed Cookie header is forwarded as nothing, never an error
        return None
    kept = [f"{name}={morsel.coded_value}" for name, morsel in jar.items() if name not in (SESSION_COOKIE, DEMO_AS_COOKIE)]
    return "; ".join(kept) or None


def _upstream_headers(request: Request, route: GateRoute, user: User | None, request_id: str) -> dict[str, str]:
    headers = {k: v for k, v in request.headers.items() if k in _REQUEST_HEADERS}
    # Raw bytes in, raw bytes out: no compression is negotiated with wi-expert.
    headers["accept-encoding"] = "identity"
    cookie = _forwarded_cookie(request.headers.get("cookie"))
    if cookie:
        headers["cookie"] = cookie
    headers[REQUEST_ID_HEADER] = request_id
    # Which of Wi's domains this came in on (askwi.ai / beta.getwi.app), for Google return
    # addresses built in wi-expert. Set only here: a browser's own copy is never forwarded.
    host = public_host(request.headers.get("host"))
    if host:
        headers[PUBLIC_HOST_HEADER] = host
    if route.auth is Auth.SERVICE:
        presented = request.headers.get(SERVICE_TOKEN_HEADER)
        if presented:
            headers[SERVICE_TOKEN_HEADER] = presented
    else:
        headers.update(service_headers())
        if user is not None:
            headers[USER_ID_HEADER] = str(user.id)
    return headers


class _BodyTooLarge(Exception):
    pass


async def _capped_body(request: Request, limit: int) -> AsyncIterator[bytes]:
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            raise _BodyTooLarge
        yield chunk


def _has_body(request: Request) -> bool:
    return request.method not in ("GET", "HEAD", "OPTIONS") and (
        "content-length" in request.headers or "transfer-encoding" in request.headers
    )


# --- what comes back ----------------------------------------------------------

def _unavailable(reason: str) -> JSONResponse:
    return JSONResponse(status_code=502, content={"detail": "expert_server_unavailable", "reason": reason})


async def _stream(upstream: httpx.Response) -> AsyncIterator[bytes]:
    """The answer's body as it arrives. However it ends - done, the browser
    left (the task is cancelled) or wi-expert dropped - the connection to
    wi-expert is closed, so wi-expert notices a browser that left."""
    try:
        async for chunk in upstream.aiter_raw():
            yield chunk
    except httpx.HTTPError as error:
        logger.error("expert server dropped an answer", extra={"error": type(error).__name__})
    finally:
        with anyio.CancelScope(shield=True):
            await upstream.aclose()


def _target(request: Request) -> str:
    """The path and query exactly as the browser sent them (still percent-
    encoded, repeated parameters kept)."""
    raw_path = request.scope.get("raw_path")
    path = raw_path.decode("ascii", "replace") if raw_path else quote(request.url.path)
    return f"{path}?{request.url.query}" if request.url.query else path


async def forward(request: Request, route: GateRoute) -> Response:
    # httpx would resolve a "." or ".." segment, turning /api/chats/{id}/messages
    # into some other route of wi-expert, one that carries the gate's token.
    if any(segment in (".", "..") for segment in request.url.path.split("/")):
        return JSONResponse(status_code=404, content={"detail": "Not Found"})
    user: User | None = None
    if route.auth is Auth.USER:
        user = await get_current_user(request)      # raises the same 401 as today; nothing is sent
    elif route.auth is Auth.OPTIONAL_USER:
        user = await get_signed_in_user_or_none(request)
    # The owner acting as a demo expert (demo_inbox.py): only then another user.
    user = await acting_user(request, user)

    request_id = current_trace_id() or uuid.uuid4().hex
    limit = MAX_UPLOAD_BODY_BYTES if Mark.UPLOAD in route.marks else MAX_BODY_BYTES
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        return JSONResponse(status_code=413, content={"detail": "request_too_large"})

    upstream_request = get_client().build_request(
        request.method,
        _target(request),
        headers=_upstream_headers(request, route, user, request_id),
        content=_capped_body(request, limit) if _has_body(request) else None,
        timeout=_timeout(route),
    )
    try:
        upstream = await get_client().send(upstream_request, stream=True)
    except _BodyTooLarge:
        return JSONResponse(status_code=413, content={"detail": "request_too_large"})
    except httpx.HTTPError as error:
        # ConnectError, a timeout, a protocol error: wi-expert is not answering.
        logger.error(
            "expert server unavailable",
            extra={"route": route.path, "method": request.method, "error": type(error).__name__,
                   "request_id": request_id},
        )
        return _unavailable(type(error).__name__)

    response = StreamingResponse(_stream(upstream), status_code=upstream.status_code)
    for name, value in upstream.headers.multi_items():
        if name.lower() in _RESPONSE_HEADERS:
            response.headers.append(name, value)
    if upstream.status_code >= 500:
        logger.error(
            "expert server answered with an error",
            extra={"route": route.path, "method": request.method, "status": upstream.status_code,
                   "request_id": request_id},
        )
    return response


# --- registration -----------------------------------------------------------

def _endpoint(route: GateRoute) -> Callable[[Request], Awaitable[Response]]:
    async def endpoint(request: Request) -> Response:
        return await forward(request, route)
    return endpoint


def gate_routes() -> list[Route]:
    """One route per table row, most specific path first."""
    return [
        Route(route.path, _endpoint(route), methods=[route.method], name=f"expert_gate:{route.method}:{route.path}")
        for route in sorted(ROUTES, key=match_order)
    ]


def install_gate(app: FastAPI) -> None:
    """Puts the gate's routes first in the app's router, ahead of every
    router and of the /experts catch-all."""
    app.router.routes[0:0] = gate_routes()
    logger.info("expert gate installed", extra={"routes": len(ROUTES)})
