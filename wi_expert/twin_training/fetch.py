"""Fetch a web page (and a small site) without opening an SSRF hole (X07a).

Only https (http is upgraded), only public IPs on ports 80/443, every redirect
checked, at most 3 redirects and 20 pages per site, 5 MB and 10 s per response,
robots.txt respected and a generic User-Agent with no expert data. The host is
resolved once and the socket is opened to that validated IP (SNI/certificate
still use the host), so a DNS rebinding between the check and the connection
cannot reach a private address. Never log the URL or the content: only the host.
"""
import asyncio
import ipaddress
import re
import socket
import ssl
import urllib.robotparser
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import SplitResult, urljoin, urlsplit, urlunsplit

import httpcore
from httpcore import SOCKET_OPTION

USER_AGENT = "WiExpertTwin/1.0 (+https://getwi.app)"
ALLOWED_PORTS = {80, 443}
MAX_BYTES = 5 * 1024 * 1024
MAX_ROBOTS_BYTES = 100 * 1024
TIMEOUT_SECONDS = 10.0
MAX_REDIRECTS = 3
MAX_PAGES = 20
HTML_TYPES = ("text/html", "application/xhtml+xml")


class UnsafeURL(Exception):
    """The URL is not allowed to be fetched (scheme, port, host or IP)."""


class FetchError(Exception):
    """The fetch did not produce a usable page; `code` is stable for the API."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


Getter = Callable[..., Awaitable["FetchedPage"]]
Resolver = Callable[[str], tuple[str, str]]
Robots = Callable[..., Awaitable[bool]]


@dataclass(frozen=True)
class FetchedPage:
    url: str
    content_type: str
    body: bytes
    status: int
    location: str | None = None


class _PinnedBackend(httpcore.AsyncNetworkBackend):
    """The connection goes to the IP we already validated; the TLS layer still
    gets the original host from httpcore, so the certificate is checked against
    the hostname and never against the pinned IP."""

    def __init__(self, ip: str) -> None:
        self._ip = ip
        self._backend = httpcore.AnyIOBackend()

    async def connect_tcp(self, host: str, port: int, timeout: float | None = None,
                          local_address: str | None = None,
                          socket_options: Iterable[SOCKET_OPTION] | None = None) -> httpcore.AsyncNetworkStream:
        return await self._backend.connect_tcp(self._ip, port, timeout=timeout, local_address=local_address,
                                               socket_options=socket_options)

    async def connect_unix_socket(self, path: str, timeout: float | None = None,
                                  socket_options: Iterable[SOCKET_OPTION] | None = None) -> httpcore.AsyncNetworkStream:
        raise FetchError("unsupported")

    async def sleep(self, seconds: float) -> None:
        await self._backend.sleep(seconds)


def _public_ip(host: str, port: int) -> str:
    """Resolve once and return one public IP; anything else is refused."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise FetchError("dns") from error
    for info in infos:
        address = info[4][0]
        try:
            ip = ipaddress.ip_address(address)
        except ValueError as error:
            raise FetchError("dns") from error
        if not ip.is_global:
            continue
        return str(ip)
    raise UnsafeURL("private_address")


def _normalized(url: str) -> SplitResult:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise UnsafeURL("scheme")
    if not parts.hostname:
        raise UnsafeURL("host")
    if parts.scheme == "http":
        host = parts.hostname
        netloc = f"[{host}]" if ":" in host else host
        parts = urlsplit(urlunsplit(("https", netloc, parts.path, parts.query, "")))
    port = parts.port or 443
    if port not in ALLOWED_PORTS:
        raise UnsafeURL("port")
    return parts


def validate(url: str) -> str:
    """The normalized URL, without resolving DNS (the processing worker does that)."""
    parts = _normalized(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def resolve(url: str) -> tuple[str, str]:
    """(normalized URL, pinned public IP). Raises UnsafeURL or FetchError."""
    parts = _normalized(url)
    ip = _public_ip(parts.hostname or "", parts.port or 443)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, "")), ip


def _headers(response: httpcore.Response) -> dict[str, str]:
    return {key.decode("latin-1").lower(): value.decode("latin-1") for key, value in response.headers}


async def _request(url: str, ip: str, *, max_bytes: int = MAX_BYTES) -> FetchedPage:
    """One GET, pinned to `ip`, with the byte and time caps."""
    if max_bytes <= 0:
        raise FetchError("too_large")
    pool = httpcore.AsyncConnectionPool(
        ssl_context=ssl.create_default_context(), network_backend=_PinnedBackend(ip),
        max_connections=1, http1=True, http2=False, retries=0,
    )
    response = None
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            parts = urlsplit(url)
            request = httpcore.Request(
                "GET", url,
                headers=[(b"Host", (parts.netloc or "").encode("latin-1")),
                         (b"User-Agent", USER_AGENT.encode("latin-1")),
                         (b"Accept", b"text/html,application/pdf,*/*")],
            )
            response = await pool.handle_async_request(request)
            headers = _headers(response)
            declared = headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise FetchError("too_large")
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_stream():
                total += len(chunk)
                if total > max_bytes:
                    raise FetchError("too_large")
                chunks.append(chunk)
            return FetchedPage(url=url, content_type=headers.get("content-type", ""),
                               body=b"".join(chunks), status=response.status,
                               location=headers.get("location"))
    except TimeoutError as error:
        raise FetchError("timeout") from error
    except httpcore.ConnectError as error:
        raise FetchError("connect") from error
    except httpcore.ReadError as error:
        raise FetchError("read") from error
    finally:
        if response is not None:
            await response.aclose()
        await pool.aclose()


async def robots_allowed(url: str, ip: str, *, getter: Getter = _request) -> bool:
    """robots.txt for the origin: 2xx is parsed; 404/410 allow; 401/403/5xx refuse."""
    parts = urlsplit(url)
    robots_url = urlunsplit((parts.scheme, parts.netloc, "/robots.txt", "", ""))
    try:
        page = await getter(robots_url, ip, max_bytes=MAX_ROBOTS_BYTES)
    except FetchError:
        return False
    if page.status in (404, 410):
        return True
    if page.status == 401 or page.status == 403 or page.status >= 500:
        return False
    if not 200 <= page.status < 300:
        return True
    text = page.body.decode("utf-8", errors="ignore")
    parser = urllib.robotparser.RobotFileParser()
    parser.parse(text.splitlines())
    return parser.can_fetch(USER_AGENT, url)


async def fetch(url: str, *, getter: Getter = _request, resolver: Resolver = resolve,
                robots: Robots = robots_allowed) -> FetchedPage:
    """A page at a safe URL, following at most 3 validated redirects."""
    current, ip = resolver(url)
    for redirects in range(MAX_REDIRECTS + 1):
        if not await robots(current, ip, getter=getter):
            raise FetchError("robots")
        page = await getter(current, ip)
        if page.status in (301, 302, 303, 307, 308):
            if not page.location or redirects >= MAX_REDIRECTS:
                raise FetchError("redirect")
            current, ip = resolver(urljoin(current, page.location))
            continue
        if page.status >= 400:
            raise FetchError("http")
        return page
    raise FetchError("redirect")


def _links(html: bytes, base: str) -> list[str]:
    text = html.decode("utf-8", errors="ignore")
    found = re.findall(r"""(?is)<a\s[^>]*href\s*=\s*["']([^"']+)["']""", text)
    targets: list[str] = []
    base_host = urlsplit(base).hostname
    for href in found:
        target = urlsplit(urljoin(base, href)) if href else None
        if target is None or target.scheme not in ("http", "https") or not target.hostname:
            continue
        if target.hostname != base_host:
            continue
        clean = urlunsplit((target.scheme, target.netloc, target.path, target.query, ""))
        targets.append(clean)
    return targets


async def crawl(url: str, *, getter: Getter = _request, resolver: Resolver = resolve,
                robots: Robots = robots_allowed, max_pages: int = MAX_PAGES) -> list[FetchedPage]:
    """The page and up to `max_pages - 1` same-host HTML pages, breadth first."""
    first = await fetch(url, getter=getter, resolver=resolver, robots=robots)
    pages = [first]
    seen = {first.url}
    queue = _links(first.body, first.url) if first.content_type.split(";")[0] in HTML_TYPES else []
    while queue and len(pages) < max_pages:
        target = queue.pop(0)
        if target in seen:
            continue
        seen.add(target)
        try:
            page = await fetch(target, getter=getter, resolver=resolver, robots=robots)
        except (FetchError, UnsafeURL):
            continue
        pages.append(page)
        if page.content_type.split(";")[0] in HTML_TYPES:
            queue.extend(_links(page.body, page.url))
    return pages
