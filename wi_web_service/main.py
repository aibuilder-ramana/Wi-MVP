"""Wi Web Service - Google sign-in and read-only Gmail/Calendar consent."""
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from llm_gateway.api_docs import api_docs_kwargs
from llm_gateway.build_info import build_commit
from llm_gateway.observability import init_error_tracking
from llm_gateway.pricing import validate as validate_credit_settings
from llm_gateway.telemetry import init_telemetry, instrument_app
from wi_common.db.schema_guard import ensure_code_matches_database
from wi_common.security.service_auth import install_http_hardening
from wi_common.utils.logging import configure_logging
from wi_web_service.api.chat import router as chat_router
from wi_web_service.api.circle import router as circle_router
from wi_web_service.api.invite import router as invite_router
from wi_web_service.api.ops import router as ops_router
from wi_web_service.api.settings import router as settings_router
from wi_web_service.api.usage import router as usage_router
from wi_web_service.api.waitlist import router as waitlist_router
from wi_web_service.api.whatsapp_number import router as whatsapp_number_router
from wi_web_service.api.whatsapp_verify import router as whatsapp_verify_router
from wi_web_service.api.workspace import router as workspace_router
from wi_web_service.auth import rate_limit
from wi_web_service.auth.cookie_domain import RequestHostMiddleware
from wi_web_service.auth.google_signin import router as google_signin_router
from wi_web_service.config import get_settings
from wi_web_service.experts.gate import close_client as close_expert_gate_client
from wi_web_service.experts.gate import install_gate as install_expert_gate
from wi_web_service.experts.gate.demo_inbox import router as demo_inbox_router
from wi_web_service.experts.gate.links import router as expert_chat_links_router
from wi_web_service.experts.signin import router as expert_signin_router
from wi_web_service.experts.whatsapp_pages import router as expert_router
from wi_web_service.fronts import user_app as user_front
from wi_web_service.fronts.expert_app import router as expert_front_router
from wi_web_service.security.csp import StrictCSPMiddleware

configure_logging("wi-web-service")
init_error_tracking("wi-web-service")  # Sentry - off until SENTRY_DSN is set
init_telemetry("wi-web-service")  # OpenTelemetry - export off until OTEL_EXPORTER_OTLP_ENDPOINT is set
logger = logging.getLogger("wi_web_service")


# The Claude/ChatGPT connector (connectors/claude_mcp/), off unless MCP_ENABLED: one
# server per Wi domain (beta.getwi.app and askwi.ai - claude_mcp/site.py).
_mcp_sites: list[tuple[str, Any, Any]] = []      # (public url, server, ASGI app)
if get_settings().mcp.enabled:
    from wi_web_service.connectors.claude_mcp import site as mcp_site
    from wi_web_service.connectors.claude_mcp.server import build_app as build_mcp_app

    for _url in mcp_site.all_public_urls():
        _mcp_sites.append((_url, *build_mcp_app(_url)))


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    validate_credit_settings()
    await ensure_code_matches_database("wi-web-service")
    try:
        async with AsyncExitStack() as stack:
            for _url, server, _asgi in _mcp_sites:
                await stack.enter_async_context(server.session_manager.run())
            yield
    finally:
        await close_expert_gate_client()


app = FastAPI(
    title="Wi Web Service",
    description="Google sign-in, read-only Gmail/Calendar consent, ingestion triggers",
    version="0.1.0",
    lifespan=lifespan,
    **api_docs_kwargs(),  # /docs, /redoc, /openapi.json: development only
)

# CORS only for CORS_ALLOWED_ORIGINS (getwi.app), never "*" with
# credentials, and security headers on every response. The CSP itself comes
# from StrictCSPMiddleware (csp.py): scripts only with a per-response nonce,
# no 'unsafe-inline'.
install_http_hardening(app, browser_facing=True)
instrument_app(app)  # request spans, HTTP metrics, X-Request-ID
app.add_middleware(StrictCSPMiddleware)
# The request's host, for the sign-in cookies' Domain= (auth/cookie_domain.py, W-163).
app.add_middleware(RequestHostMiddleware)

# Per-IP limit on every endpoint reachable without signing in (login, OTP,
# waitlist, the OAuth callback): blunts credential stuffing and form spam.
# The per-phone OTP limits in auth/otp.py still apply on top of this.
_PUBLIC_PREFIXES = ("/auth/", "/api/waitlist", "/waitlist", "/connect/", "/expert/",
                    # the short chat links (expert_gate/links.py): they sign a user in
                    "/c/",
                    # the WhatsApp sign-in link (auth/link_signin.py)
                    "/l/",
                    # the experts' public pages' data (expert_chats/public_profile.py): each
                    # call runs the open-times queries (owner, 2026-12-19)
                    "/api/public/",
                    # the Claude connector's sign-in and OAuth endpoints (MCP_PUBLIC_URL's host)
                    "/consent", "/register", "/token", "/authorize")
PUBLIC_REQUESTS_PER_MINUTE = 30


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")


@app.middleware("http")
async def _limit_public_endpoints(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    if request.url.path.startswith(_PUBLIC_PREFIXES):
        key = f"ip:{_client_ip(request)}"
        if not await rate_limit.check_and_increment(key, PUBLIC_REQUESTS_PER_MINUTE, 60):
            return JSONResponse(status_code=429, content={"detail": "Too many requests. Please wait a minute."})
    return await call_next(request)


@app.exception_handler(Exception)
async def log_unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    """FastAPI's default behavior for an uncaught exception is to log a
    plain traceback and return a bare 500 - fine for debugging locally, but
    in production that traceback only reaches `railway logs`, unstructured
    and easy to miss (this is how the users.whatsapp_number column-drop
    broke wi-super-root's WhatsApp webhook without anyone noticing until a
    real user reported it). Logging it explicitly here puts it through the
    same structured JSON format as everything else.
    """
    logger.error(
        "unhandled exception", exc_info=exc,
        extra={"path": request.url.path, "method": request.method},
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


app.include_router(settings_router)
app.include_router(workspace_router)
app.include_router(circle_router)
app.include_router(invite_router)
app.include_router(usage_router)
app.include_router(chat_router)
app.include_router(whatsapp_number_router)
app.include_router(whatsapp_verify_router)
app.include_router(waitlist_router)
app.include_router(google_signin_router)
app.include_router(expert_signin_router)  # public config; the Google round trip is V01's
app.include_router(ops_router)
app.include_router(expert_router)
app.include_router(demo_inbox_router)  # /api/demo-inbox: the owner's demo-expert inbox
app.include_router(expert_chat_links_router)  # GET /c/{token}: the session is issued here, the link is wi-expert's
app.include_router(expert_front_router)
# The expert gate: every expert route goes to wi-expert (wi_expert/README.md).
# Its routes go first, ahead of every router above and of the /experts
# front's catch-all.
install_expert_gate(app)
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
if _mcp_sites:
    # The connector's own paths on each of its domains go to that domain's server, first;
    # every other path there is the web app as before.
    from urllib.parse import urlsplit

    from wi_web_service.connectors.claude_mcp.server import ConnectorPaths

    for _url, _server, _asgi in _mcp_sites:
        app.router.routes.insert(0, ConnectorPaths(urlsplit(_url).hostname or "", _asgi, _url))



@app.get("/health", response_model=None)
async def health_check() -> dict[str, str]:
    return {"status": "healthy", "service": "wi-web-service", "commit": build_commit()}


# The site's own routes: sign-in by code, connecting Google, the home and the old pages.
from wi_web_service.auth.link_signin import router as link_signin_router  # noqa: E402
from wi_web_service.auth.routes import router as code_signin_router  # noqa: E402
from wi_web_service.connectors.google_routes import router as google_connect_router  # noqa: E402
from wi_web_service.legacy.routes import router as legacy_pages_router  # noqa: E402

app.include_router(legacy_pages_router)
app.include_router(google_connect_router)
app.include_router(code_signin_router)
app.include_router(link_signin_router)


# Last: the user app's static files (/_next/..., page data). After every
# other route, so it can never shadow one (user_front.py).
app.include_router(user_front.router)
app.include_router(user_front.catch_all)


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "wi_web_service.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=settings.app.env == "development",
    )
