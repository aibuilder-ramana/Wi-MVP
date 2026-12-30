"""Wi's public domains, and Google return addresses on the domain the person is using.

Wi answers on two names (owner, 2026-12-30): beta.getwi.app and askwi.ai. Each Google
flow has one configured return address (a beta.getwi.app URL). Someone who started on
askwi.ai must come back to askwi.ai: the flow's check cookie lives there, and so should
their session. So the configured address gets the request's host - only if that host is
one of ours (a forged Host header never sends Google's code anywhere else), and only when
the configured address is itself on one of ours (a localhost dev setup stays as it is).

Every https://<host>/<callback> pair here must be in the Google OAuth client's
Authorized redirect URIs (the owner added askwi.ai's four on 2026-12-30).
"""
from urllib.parse import urlsplit, urlunsplit

PUBLIC_HOSTS = frozenset({"beta.getwi.app", "askwi.ai"})

# Set by the web service's gate on requests it forwards to wi-expert (never taken from the
# browser: the gate forwards only its own allow-listed headers).
PUBLIC_HOST_HEADER = "x-wi-public-host"

# The address experts hand out for their public page (/@handle), whichever domain they
# are on (owner, 2026-12-30: "copy link ... should say askwi.ai/@...").
SHARE_HOST = "askwi.ai"


def public_host(host: str | None) -> str | None:
    """`host` (a Host header, port allowed) when it is one of Wi's public domains."""
    name = (host or "").strip().lower().rsplit(":", 1)[0]
    return name if name in PUBLIC_HOSTS else None


def on_host(url: str, host: str | None) -> str:
    """`url` moved to `host`, when both the url's host and `host` are Wi's public domains."""
    target = public_host(host)
    if target is None:
        return url
    parts = urlsplit(url)
    if (parts.hostname or "").lower() not in PUBLIC_HOSTS:
        return url
    return urlunsplit(("https", target, parts.path, parts.query, parts.fragment))


def share_link(url: str) -> str:
    """`url` on SHARE_HOST, when it is on one of Wi's public domains (dev stays as it is)."""
    return on_host(url, SHARE_HOST)
