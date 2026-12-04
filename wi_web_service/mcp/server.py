"""Wi as a Claude connector: an MCP server at MCP_PUBLIC_URL/mcp (beta.getwi.app/mcp).

Claude does the thinking; each tool runs one of Wi's own abilities for the
signed-in user, through wi-super-root's internal API (service token) -
the same code WhatsApp uses:

    about_me          what Wi knows about them (no phone, email, Gmail or Calendar)
    list_reminders    their reminders
    set_reminder      a new reminder - it arrives on WhatsApp
    update_reminder   move, snooze, finish, skip, pause, resume, cancel, undo
    find_wi_expert    a Wi Expert for a question, with the link to chat or book

Who the user is comes only from the OAuth access token (provider.py),
never from what Claude sends. The sign-in and Allow pages (consent.py) live
on the same host. Logs carry the tool and the user id, never their words.
"""
import logging
import uuid
from typing import Any, Literal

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

logger = logging.getLogger("wi_web_service.mcp")

INSTRUCTIONS = (
    "Wi is the user's personal assistant on WhatsApp. Use these tools for their Wi reminders (Wi sends them on "
    "WhatsApp at the right time), for what Wi knows about them, and to find a Wi Expert they can chat with or book "
    "a call with. Wi can't read their email or calendar through this connector."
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


def _reminders(action: str, request: str, **fields: str | None) -> dict[str, Any]:
    return {"action": action, "request": request, "request_id": uuid.uuid4().hex,
            **{key: value for key, value in fields.items() if value}}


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

    @mcp.tool(annotations=ToolAnnotations(title="What Wi knows about me", read_only_hint=True, open_world_hint=False))
    async def about_me() -> str:
        """What Wi knows about the user: their name, where they live, their time zone, how they like Wi to treat
        them, and what they've asked Wi to remember. Use it to personalise answers, or when they ask what Wi knows."""
        return str((await _call("about-me", {}, "about_me"))["text"])

    @mcp.tool(annotations=ToolAnnotations(title="List my Wi reminders", read_only_hint=True, open_world_hint=False))
    async def list_reminders() -> str:
        """The user's upcoming Wi reminders, numbered. Use the numbers (or words from a title) in update_reminder."""
        return str((await _call("reminders", _reminders("list", "list my reminders"), "list_reminders"))["text"])

    @mcp.tool(annotations=ToolAnnotations(title="Set a Wi reminder", destructive_hint=False, open_world_hint=False))
    async def set_reminder(what: str, when: str, kind: Literal["todo", "event"] = "todo") -> str:
        """Set a reminder that Wi will send the user on WhatsApp.

        what: what to remind them about, without the time ("call mom", "pay rent").
        when: the time in the user's own words - "tomorrow at 9am", "every Friday at 5pm", "in 2 hours",
              "on 3 Jan at 10" - never a computed timestamp; Wi reads it in their time zone.
        kind: "event" for an appointment, flight or meeting they just want a heads-up about; "todo" otherwise.
        Wi's reply says exactly what was set; if Wi asks a question (for example their time zone), ask the user."""
        payload = _reminders("create", f"remind me to {what} {when}", title=what, when_text=when, kind=kind)
        return str((await _call("reminders", payload, "set_reminder"))["text"])

    @mcp.tool(annotations=ToolAnnotations(title="Change a Wi reminder", destructive_hint=True, open_world_hint=False))
    async def update_reminder(
        action: Literal["modify", "snooze", "complete", "skip", "pause", "resume", "cancel", "undo"],
        which: str,
        when: str | None = None,
        new_title: str | None = None,
        scope: Literal["occurrence", "series", "all", "unspecified"] = "unspecified",
    ) -> str:
        """Change one of the user's Wi reminders.

        action: modify (move or rename) | snooze | complete (done) | skip (just the next one of a repeating
                reminder) | pause | resume | cancel | undo.
        which: the number from list_reminders ("3"), words from its title, or "all".
        when: for modify or snooze, the new time in the user's words ("Friday at 10", "in 1 hour").
        new_title: for modify, the new wording.
        scope: "series" for all future ones of a repeating reminder, "occurrence" for just this one.
        Confirm with the user before cancelling."""
        payload = _reminders(action, f"{action} reminder {which}", target_text=which, when_text=when,
                             title=new_title, scope=scope)
        return str((await _call("reminders", payload, "update_reminder"))["text"])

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
