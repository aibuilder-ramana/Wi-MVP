"""Wi as a Claude connector: an MCP server at MCP_PUBLIC_URL/mcp (beta.getwi.app/mcp).

One tool, by the owner's choice (2026-12-04): Wi Experts only.

    find_wi_expert    a Wi Expert for the user's question, with the link to
                      chat with them or book a call on Wi

It runs wi-super-root's expert generator (internal API, service token) for
the signed-in user - their city shapes the expert, and the link is theirs.

Who the user is comes only from the OAuth access token (provider.py),
never from what Claude sends. The sign-in and Allow pages (consent.py) live
on the same host. Logs carry the tool and the user id, never their words.
"""
import logging
import uuid
from typing import Any

import httpx
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import AnyHttpUrl
from starlette.applications import Starlette
from starlette.routing import BaseRoute, Match
from starlette.types import Receive, Scope, Send

from wi_common.security.service_auth import service_headers

from ..config import get_settings
from . import tokens
from .consent import ConsentRoutes
from .provider import SCOPE, WiOAuthProvider

logger = logging.getLogger("wi_web_service.mcp_connector")

INSTRUCTIONS = (
    "Wi connects people with Wi Experts - professionals they can chat with and book a call with. When the user's "
    "question would benefit from a real expert (health, money, legal, career, parenting, pets, home and similar), "
    "use find_wi_expert and share the link."
)
TIMEOUT_SECONDS = 30.0


class WiUnavailable(Exception):
    pass


def _user_id() -> uuid.UUID:
    token = get_access_token()
    if token is None or not token.subject:
        raise PermissionError("Not signed in to Wi.")
    return uuid.UUID(token.subject)


async def _call(path: str, payload: dict[str, Any], tool: str) -> dict[str, Any]:
    """POST to wi-super-root's internal API as the signed-in user."""
    user_id = _user_id()
    url = f"{get_settings().admin.super_root_url}/internal/claude/{path}"
    logger.info("mcp tool", extra={"tool": tool, "user_id": str(user_id)})
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, headers=service_headers()) as client:
            response = await client.post(url, json={"user_id": str(user_id), **payload})
        response.raise_for_status()
        data: dict[str, Any] = response.json()
        return data
    except (httpx.HTTPError, ValueError) as error:
        logger.warning("mcp tool failed", extra={"tool": tool, "user_id": str(user_id)}, exc_info=True)
        raise WiUnavailable("Wi couldn't do that just now - nothing was changed. Please try again in a moment.") from error


def build_server(provider: WiOAuthProvider) -> MCPServer:
    cfg = get_settings().mcp
    mcp = MCPServer(
        name="Wi",
        instructions=INSTRUCTIONS,
        website_url="https://getwi.app",
        auth_server_provider=provider,
        auth=AuthSettings(
            issuer_url=AnyHttpUrl(tokens.issuer()),
            resource_server_url=AnyHttpUrl(tokens.resource_url()),
            client_registration_options=ClientRegistrationOptions(enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]),
            revocation_options=RevocationOptions(enabled=False),
            required_scopes=[SCOPE],
            validate_token_resource=False,      # tokens.read checks the audience itself
        ),
    )

    @mcp.tool(annotations=ToolAnnotations(title="Find a Wi Expert", read_only_hint=True, open_world_hint=True))
    async def find_wi_expert(question: str) -> dict[str, Any]:
        """Find a Wi Expert for the user's question - a professional they can chat with and book a call with on
        Wi. question: the user's question in full, with the details they gave (who, where, how much, by when).
        Returns the expert's name, title, why they fit, and the link to open. Share the link; booking and payment
        happen on Wi's page, never here."""
        return await _call("find-expert", {"question": question}, "find_wi_expert")

    routes = ConsentRoutes(provider)
    mcp.custom_route("/consent", methods=["GET"])(routes.page)
    mcp.custom_route("/consent", methods=["POST"])(routes.decide)
    mcp.custom_route("/consent/code", methods=["POST"])(routes.send_code)
    mcp.custom_route("/consent/verify", methods=["POST"])(routes.verify)
    logger.info("mcp server built", extra={"host": cfg.host})
    return mcp


# Every path the connector answers (MCP, OAuth, sign-in); nothing else on the host is touched.
PATHS = frozenset({"/mcp", "/authorize", "/token", "/register", "/consent", "/consent/code", "/consent/verify"})
PATH_PREFIXES = ("/.well-known/oauth-authorization-server", "/.well-known/oauth-protected-resource")


class ConnectorPaths(BaseRoute):
    """Sends the connector's own paths, on its own host only, to the connector
    app - unchanged, so its auth middleware still runs. Lets it share a host
    with the web app (beta.getwi.app/mcp: no extra custom domain)."""

    def __init__(self, host: str, app: Starlette) -> None:
        self.host = host
        self.app = app

    def _ours(self, scope: Scope) -> bool:
        if scope.get("type") != "http":
            return False
        headers = dict(scope.get("headers") or [])
        host = headers.get(b"host", b"").decode("latin-1").split(":", 1)[0].lower()
        path = str(scope.get("path") or "")
        return host == self.host and (path in PATHS or path.startswith(PATH_PREFIXES))

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        return (Match.FULL, {}) if self._ours(scope) else (Match.NONE, {})

    async def handle(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.app(scope, receive, send)


def build_app() -> tuple[MCPServer, Starlette]:
    """The server and its ASGI app (stateless Streamable HTTP, JSON replies).
    The caller must run `server.session_manager.run()` in its lifespan."""
    server = build_server(WiOAuthProvider())
    cfg = get_settings().mcp
    # DNS-rebinding protection stays on: only the connector's own host is
    # served, and browser requests only from there or Claude's sites.
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=[cfg.host, f"{cfg.host}:*"],
        allowed_origins=[cfg.public_url.rstrip("/"), "https://claude.ai", "https://claude.com"],
    )
    return server, server.streamable_http_app(stateless_http=True, json_response=True, transport_security=security)
