"""Which of Wi's domains the connector is serving right now.

The connector answers on MCP_PUBLIC_URL (beta.getwi.app) and, since 2026-12-30, on Wi's
other public domain too (askwi.ai - owner: "askwi.ai mcp server should be also there").
Each domain has its own server instance, because an OAuth server's issuer is fixed per
instance and ChatGPT/Claude check it matches the address they connected to. Everything
that names the connector's own address (issuer, token audience, consent page, card links)
reads public_url() here, set per request by ConnectorPaths and while a server is built.
"""
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlsplit

from wi_common.security.public_hosts import PUBLIC_HOSTS
from wi_web_service.config import get_settings

_serving: ContextVar[str | None] = ContextVar("wi_mcp_public_url", default=None)


def public_url() -> str:
    """https://<domain> the connector is answering on (no trailing slash)."""
    return (_serving.get() or get_settings().mcp.public_url).rstrip("/")


def host() -> str:
    return (urlsplit(public_url()).hostname or "").lower()


@contextmanager
def serving(url: str) -> Iterator[None]:
    token = _serving.set(url.rstrip("/"))
    try:
        yield
    finally:
        _serving.reset(token)


def all_public_urls() -> list[str]:
    """MCP_PUBLIC_URL first, then Wi's other public domains - only when MCP_PUBLIC_URL is
    itself one of them (a dev or test address gets no extra domains)."""
    main = get_settings().mcp.public_url.rstrip("/")
    main_host = (urlsplit(main).hostname or "").lower()
    if main_host not in PUBLIC_HOSTS:
        return [main]
    return [main, *(f"https://{name}" for name in sorted(PUBLIC_HOSTS) if name != main_host)]
