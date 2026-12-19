"""An expert's public page as a link preview (owner, 2026-12-17: experts share
their Wi profile to market themselves).

/experts/p/<id> is one exported page for every expert; the page itself loads
the profile in the browser, so a link pasted into WhatsApp, LinkedIn or X would
only show "Wi Experts". Here the server puts the expert's own card into the
page's head as it serves it: the title, a one-line description, the photo, the
canonical address and the Open Graph / Twitter tags those apps read. Search
engines may index it (the owner chose "anyone with the link; Google can find
it"); every other expert page stays noindex.

Only what the public page shows (wi-expert's /api/public/experts/{id}): never
an email, a phone or anything private. Every value is HTML-escaped. If the
profile can't be read (unknown id, wi-expert down), the page is served as it
is - the browser shows "This profile isn't available" itself.
"""
import logging
import re
import uuid
from html import escape
from pathlib import Path
from typing import Any

import httpx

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


# The page's address: an expert id, or the name the expert's page goes by (2026-12-18).
_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _address(expert_id: str) -> bool:
    try:
        uuid.UUID(expert_id)
        return True
    except ValueError:
        return len(expert_id) <= 80 and _SLUG.fullmatch(expert_id) is not None  # noqa: PLR2004


async def _profile(expert_id: str) -> dict[str, Any] | None:
    """The public page's data ({id, slug, profile, ...}), or None."""
    if not _address(expert_id):
        return None
    try:
        response = await get_client().get(f"/api/public/experts/{expert_id}", headers=service_headers(),
                                          timeout=_TIMEOUT)
    except httpx.HTTPError as error:
        logger.warning("public profile unavailable for a preview", extra={"error": type(error).__name__})
        return None
    if response.status_code != 200:
        return None
    data = response.json()
    return data if isinstance(data, dict) and isinstance(data.get("profile"), dict) else None


def card(expert_id: str, profile: dict[str, Any]) -> tuple[str, str, str]:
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


def with_card(html: str, expert_id: str, profile: dict[str, Any]) -> str:
    title, description, image = card(expert_id, profile)
    url = f"{_site()}/experts/p/{expert_id}"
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


async def public_page(file: Path, expert_id: str) -> str | None:
    """The page with this expert's card in its head, or None to serve it as it is."""
    data = await _profile(expert_id)
    if data is None:
        return None
    # The canonical address is the name one, when the expert has it (old id links point to it).
    return with_card(file.read_text(encoding="utf-8"), str(data.get("slug") or expert_id), data["profile"])
