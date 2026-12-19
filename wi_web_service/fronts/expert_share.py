"""An expert's public page as a link preview (experts share
their Wi profile to market themselves).

/experts/@<handle> is one exported page for every expert; the page itself loads
the profile in the browser, so a link pasted into WhatsApp, LinkedIn or X would
only show "Wi Experts". Here the server puts the expert's own card into the
page's head as it serves it: the title, a one-line description, the photo, the
canonical address and the Open Graph / Twitter tags those apps read. Search
engines may index it (the owner chose "anyone with the link; Google can find
it"); every other expert page stays noindex.

Only what the public page shows (wi-expert's /api/public/experts/{id}): never
an email, a phone or anything private. Every value is HTML-escaped. If the
expert doesn't exist, the route is a 404; if wi-expert can't answer, the page
is served without the card.
"""
import logging
import re
import uuid
from html import escape
from pathlib import Path
from typing import Any

import httpx

from wi_common.expert_handles import is_valid_handle, public_profile_path
from wi_common.security.service_auth import service_headers
from wi_web_service.config import get_settings
from wi_web_service.experts.gate.proxy import CONNECT_SECONDS, get_client

logger = logging.getLogger("wi_web_service.fronts.expert_share")

_TIMEOUT = httpx.Timeout(connect=CONNECT_SECONDS, read=4.0, write=4.0, pool=CONNECT_SECONDS)
_TITLE = re.compile(r"<title>.*?</title>", re.S)
_DESCRIPTION = re.compile(r'<meta name="description" content="[^"]*"/?>')
_ROBOTS = re.compile(r'<meta name="robots" content="[^"]*"/?>')


def _site() -> str:
    return get_settings().mcp.public_url.rstrip("/")


class Unavailable(Exception):
    """wi-expert couldn't answer (timeout, connection, 5xx, bad body): not the
    same as an expert who doesn't exist, so never a 404 for the visitor."""


async def lookup(address: str) -> dict[str, Any] | None:
    """The public page's data ({id, slug, profile, ...}) for a handle, or for
    an expert id (old /experts/p/<id> links); None if there is no such expert.
    Raises Unavailable when wi-expert can't say."""
    if not (is_valid_handle(address) or _is_uuid(address)):
        return None
    try:
        response = await get_client().get(f"/api/public/experts/{address}", headers=service_headers(),
                                          timeout=_TIMEOUT)
    except httpx.HTTPError as error:
        logger.warning("public profile unavailable", extra={"error": type(error).__name__})
        raise Unavailable from error
    if response.status_code == 404:  # noqa: PLR2004
        return None
    if response.status_code != 200:  # noqa: PLR2004
        logger.warning("public profile unavailable", extra={"status": response.status_code})
        raise Unavailable
    try:
        data = response.json()
    except ValueError as error:
        logger.warning("public profile unavailable", extra={"error": "bad_json"})
        raise Unavailable from error
    if not (isinstance(data, dict) and isinstance(data.get("profile"), dict)):
        logger.warning("public profile unavailable", extra={"error": "bad_shape"})
        raise Unavailable
    return data


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def card(profile: dict[str, Any]) -> tuple[str, str, str]:
    """(title, description, image URL) for one expert."""
    name = str(profile.get("name") or "A Wi expert")
    headline = str(profile.get("headline") or "")
    city = str(profile.get("city") or "")
    title = f"{name} · {headline}" if headline else f"{name} · Wi expert"
    bits = [("Verified by Wi" if profile.get("verified") else ""), city]
    first = str(profile.get("first_name") or name)
    description = " · ".join(b for b in bits if b)
    description = f"{description}. " if description else ""
    description += f"Chat with {first} or book a call on Wi."
    avatar = (profile.get("avatar") or {}).get("url")
    if isinstance(avatar, str) and avatar.startswith("/api/public/experts/"):
        avatar = f"{_site()}{avatar}"  # an uploaded photo, served by this site
    image = str(avatar) if isinstance(avatar, str) and avatar.startswith("https://") else f"{_site()}/experts/icon.png"
    return title[:120], description[:200], image


def with_card(html: str, handle: str, profile: dict[str, Any]) -> str:
    title, description, image = card(profile)
    url = f"{_site()}{public_profile_path(handle)}"
    t, d, i, u = escape(title), escape(description), escape(image), escape(url)
    html = _TITLE.sub(f"<title>{t}</title>", html, count=1)
    html = _DESCRIPTION.sub(f'<meta name="description" content="{d}"/>', html, count=1)
    html = _ROBOTS.sub('<meta name="robots" content="index, follow"/>', html, count=1)
    tags = (
        f'<link rel="canonical" href="{u}"/>'
        f'<meta property="og:type" content="profile"/>'
        f'<meta property="og:site_name" content="Wi"/>'
        f'<meta property="og:title" content="{t}"/>'
        f'<meta property="og:description" content="{d}"/>'
        f'<meta property="og:url" content="{u}"/>'
        f'<meta property="og:image" content="{i}"/>'
        f'<meta name="twitter:card" content="summary"/>'
        f'<meta name="twitter:title" content="{t}"/>'
        f'<meta name="twitter:description" content="{d}"/>'
        f'<meta name="twitter:image" content="{i}"/>'
    )
    return html.replace("</head>", tags + "</head>", 1)


async def public_page(file: Path, handle: str) -> str | None:
    """The page with this expert's card in its head; None for a 404 (no such
    expert). When wi-expert can't answer, the page as it is, without the card:
    the browser loads the profile itself, and a shared link never 404s
    because of a deploy or a blip."""
    page = file.read_text(encoding="utf-8")
    try:
        data = await lookup(handle)
    except Unavailable:
        return page
    if data is None:
        return None
    canonical = str(data.get("slug") or "").lower()
    if not is_valid_handle(canonical):
        logger.error("public expert has no valid handle", extra={"expert_id": str(data.get("id"))})
        return page
    return with_card(page, canonical, data["profile"])
