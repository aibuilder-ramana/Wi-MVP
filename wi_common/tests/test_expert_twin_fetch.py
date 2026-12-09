"""SSRF and crawl defenses of the twin's source fetch (X07a).

No network: a fake getter/resolver exercises the checks; the pinned backend is
checked separately. The live request itself is exercised by the browser run.
"""
import asyncio
import socket

import pytest

from wi_web_service.twin_training import fetch
from wi_web_service.twin_training.fetch import FetchedPage, FetchError, UnsafeURL

PUBLIC = "93.184.216.34"


async def allowed(*args, **kwargs):
    return True


def _addrinfo(*ips: str):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0)) for ip in ips]


def test_public_ip_accepts_a_global_address(monkeypatch):
    monkeypatch.setattr(fetch.socket, "getaddrinfo", lambda *a, **k: _addrinfo(PUBLIC))
    assert fetch._public_ip("example.com", 443) == PUBLIC


@pytest.mark.parametrize("ip", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "0.0.0.0", "192.168.1.1"])  # noqa: S104
def test_public_ip_rejects_private_loopback_link_local_metadata(monkeypatch, ip):
    monkeypatch.setattr(fetch.socket, "getaddrinfo", lambda *a, **k: _addrinfo(ip))
    with pytest.raises(UnsafeURL):
        fetch._public_ip("example.com", 443)


def test_the_socket_connects_to_the_validated_ip_not_the_host(monkeypatch):
    calls = []

    async def fake_connect(host, port, **kwargs):
        calls.append((host, port))
        return object()

    backend = fetch._PinnedBackend(PUBLIC)
    monkeypatch.setattr(backend._backend, "connect_tcp", fake_connect)
    asyncio.run(backend.connect_tcp("example.com", 443))
    assert calls == [(PUBLIC, 443)]


@pytest.mark.parametrize("url,code", [
    ("file:///etc/passwd", "scheme"),
    ("ftp://example.com/a", "scheme"),
    ("https://example.com:8080/a", "port"),
    ("https://:443/a", "host"),
])
def test_unsafe_schemes_ports_and_hosts(monkeypatch, url, code):
    monkeypatch.setattr(fetch.socket, "getaddrinfo", lambda *a, **k: _addrinfo(PUBLIC))
    with pytest.raises(UnsafeURL) as error:
        fetch.resolve(url)
    assert error.value.args[0] == code


def test_http_is_upgraded_and_public_ips_resolve(monkeypatch):
    monkeypatch.setattr(fetch.socket, "getaddrinfo", lambda *a, **k: _addrinfo(PUBLIC))
    url, ip = fetch.resolve("http://example.com/a?b=1")
    assert url == "https://example.com/a?b=1" and ip == PUBLIC


def _getter(pages: dict[str, FetchedPage]):
    async def get(url, ip, *, max_bytes=fetch.MAX_BYTES):
        return pages[url]
    return get


def test_a_redirect_is_followed_and_checked(monkeypatch):
    monkeypatch.setattr(fetch.socket, "getaddrinfo", lambda *a, **k: _addrinfo(PUBLIC))
    pages = {
        "https://example.com/a": FetchedPage("https://example.com/a", "text/html", b"", 301,
                                             "https://example.com/b"),
        "https://example.com/b": FetchedPage("https://example.com/b", "text/html", b"ok", 200),
    }
    page = asyncio.run(fetch.fetch("https://example.com/a", getter=_getter(pages),
                                   robots=allowed))
    assert page.status == 200 and page.body == b"ok"


def test_a_redirect_to_a_private_address_is_refused(monkeypatch):
    monkeypatch.setattr(fetch.socket, "getaddrinfo",
                        lambda host, *a, **k: _addrinfo("127.0.0.1" if host == "127.0.0.1" else PUBLIC))
    pages = {"https://example.com/a": FetchedPage("https://example.com/a", "text/html", b"", 302,
                                                  "http://127.0.0.1/secret")}
    with pytest.raises(UnsafeURL):
        asyncio.run(fetch.fetch("https://example.com/a", getter=_getter(pages),
                                robots=allowed))


def test_more_than_three_redirects_fail(monkeypatch):
    monkeypatch.setattr(fetch.socket, "getaddrinfo", lambda *a, **k: _addrinfo(PUBLIC))
    pages = {
        "https://example.com/a": FetchedPage("https://example.com/a", "text/html", b"", 301,
                                             "https://example.com/b"),
        "https://example.com/b": FetchedPage("https://example.com/b", "text/html", b"", 301,
                                             "https://example.com/c"),
        "https://example.com/c": FetchedPage("https://example.com/c", "text/html", b"", 301,
                                             "https://example.com/d"),
        "https://example.com/d": FetchedPage("https://example.com/d", "text/html", b"", 301,
                                             "https://example.com/e"),
    }
    with pytest.raises(FetchError) as error:
        asyncio.run(fetch.fetch("https://example.com/a", getter=_getter(pages),
                                robots=allowed))
    assert error.value.code == "redirect"


def test_robots_disallow_is_respected(monkeypatch):
    monkeypatch.setattr(fetch.socket, "getaddrinfo", lambda *a, **k: _addrinfo(PUBLIC))
    async def getter(url, ip, *, max_bytes=fetch.MAX_BYTES):
        if url.endswith("/robots.txt"):
            return FetchedPage(url, "text/plain", b"User-agent: *\nDisallow: /private", 200)
        return FetchedPage(url, "text/html", b"ok", 200)
    assert asyncio.run(fetch.robots_allowed("https://example.com/private", PUBLIC, getter=getter)) is False
    assert asyncio.run(fetch.robots_allowed("https://example.com/public", PUBLIC, getter=getter)) is True


class _FakeResponse:
    def __init__(self, chunks: list[bytes], *, delay: float = 0) -> None:
        self.status = 200
        self.headers = [(b"content-type", b"text/html")]
        self._chunks = chunks
        self._delay = delay

    async def aiter_stream(self):
        for chunk in self._chunks:
            if self._delay:
                await asyncio.sleep(self._delay)
            yield chunk

    async def aclose(self):
        return None


class _FakePool:
    response: _FakeResponse

    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs

    async def handle_async_request(self, request):
        return self.response

    async def aclose(self):
        return None


def test_a_response_over_the_byte_cap_is_refused(monkeypatch):
    monkeypatch.setattr(fetch, "MAX_BYTES", 10)
    monkeypatch.setattr(fetch.httpcore, "AsyncConnectionPool", _FakePool)
    _FakePool.response = _FakeResponse([b"a" * 11])
    with pytest.raises(FetchError) as error:
        asyncio.run(fetch._request("https://example.com", PUBLIC, max_bytes=10))
    assert error.value.code == "too_large"


def test_a_slow_response_times_out(monkeypatch):
    monkeypatch.setattr(fetch, "TIMEOUT_SECONDS", 0.02)
    monkeypatch.setattr(fetch.httpcore, "AsyncConnectionPool", _FakePool)
    _FakePool.response = _FakeResponse([b"slow"], delay=0.1)
    with pytest.raises(FetchError) as error:
        asyncio.run(fetch._request("https://example.com", PUBLIC, max_bytes=10))
    assert error.value.code == "timeout"


def test_crawl_stays_on_the_host_and_stops_at_the_page_cap(monkeypatch):
    monkeypatch.setattr(fetch.socket, "getaddrinfo", lambda *a, **k: _addrinfo(PUBLIC))
    pages = {}
    for n in range(5):
        url = f"https://example.com/{n}"
        pages[url] = FetchedPage(url, "text/html", f'<a href="/{n + 1}">next</a>'.encode(), 200)
    pages["https://example.com/5"] = FetchedPage("https://example.com/5", "text/html", b"last", 200)
    crawled = asyncio.run(fetch.crawl("https://example.com/0", getter=_getter(pages),
                                      robots=allowed, max_pages=3))
    assert len(crawled) == 3
    assert all(page.url.startswith("https://example.com/") for page in crawled)
