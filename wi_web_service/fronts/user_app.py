"""Serve the Wi web app for users (wi_web_service/user_front/, a static export) at the site root.

The Docker build copies wi_web_service/user_front's out/ to USER_FRONT_DIR (/srv/user_front).
When that build is there, a signed-in user gets the new app at /, /circle,
/connectors, /channels and /settings (main.py asks page() for each); a visitor
who isn't signed in still gets the welcome page at / and /login elsewhere.
Without the build (local runs, tests) page() returns None and main.py serves
the old app pages, so nothing changes there.

The app's own files (/_next/..., the per-page .txt data Next fetches when
moving between pages, favicon.ico) are served by the catch-all at the end,
which main.py registers after every other route. They hold no user data:
the pages fetch everything from /api with the session. Paths under /api,
/auth, /internal and /experts are never answered from here.

File reading, cache headers and the 404 page are expert_front.py's (one
implementation for both static fronts).
"""
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import RedirectResponse

from wi_web_service.auth.session import get_signed_in_user_or_none
from wi_web_service.config import get_settings
from wi_web_service.fronts import expert_app as expert_front

router = APIRouter(tags=["user-front"])

PAGES = {"": "index.html", "circle": "circle.html", "connectors": "connectors.html",
         "channels": "channels.html", "settings": "settings.html", "settings/usage": "settings/usage.html",
         "expert-chat": "expert-chat.html",
         "expert": "expert.html", "signin-link": "signin/link.html"}
_NEVER = ("api/", "auth/", "internal/", "experts/", "experts", "webhooks/", "mcp")


def _root() -> Path:
    return Path(get_settings().app.user_front_dir).resolve()


def available() -> bool:
    return (_root() / "index.html").is_file()


async def page(request: Request, name: str) -> Response | None:
    """The new app's page for a signed-in user, /login for anyone else, or
    None when the build isn't there (the caller serves the old page)."""
    if not available():
        return None
    if await get_signed_in_user_or_none(request) is None:
        return RedirectResponse("/login")
    return expert_front._serve(PAGES[name], _root())


def home_for_visitor() -> Response | None:
    """The chat page for someone not signed in (the free guest messages), or
    None when the build isn't there."""
    return expert_front._serve(PAGES[""], _root()) if available() else None


@router.api_route("/expert", methods=["GET", "HEAD"], include_in_schema=False)
async def become_an_expert_page(request: Request) -> Response:
    """Become an expert (owner, 2026-12-17: one address, /expert): open to anyone.
    The page works out where you are - a finished expert goes to the dashboard,
    a started sign-up continues where it stopped, a visitor starts with the number."""
    if not available():
        return RedirectResponse("/")
    return expert_front._serve(PAGES["expert"], _root())


@router.api_route("/signin/link", methods=["GET", "HEAD"], include_in_schema=False)
async def signin_link_page(request: Request) -> Response:
    """Where a WhatsApp sign-in link lands (auth/link_signin.py): open to anyone, since it
    signs them in. The token is in the #fragment, which the browser never sends here."""
    if not available():
        return RedirectResponse("/")
    return expert_front._serve(PAGES["signin-link"], _root())


@router.api_route("/expert-signup", methods=["GET", "HEAD"], include_in_schema=False)
async def old_expert_signup(request: Request) -> Response:
    """The old address: one redirect to /expert, keeping ?google=... from an older Google return."""
    query = request.url.query
    return RedirectResponse("/expert" + (f"?{query}" if query else ""), status_code=301)


@router.api_route("/connectors", methods=["GET", "HEAD"], include_in_schema=False)
async def connectors_page(request: Request) -> Response:
    return await page(request, "connectors") or RedirectResponse("/workspace")


@router.api_route("/channels", methods=["GET", "HEAD"], include_in_schema=False)
async def channels_page(request: Request) -> Response:
    return await page(request, "channels") or RedirectResponse("/workspace")


@router.api_route("/settings/usage", methods=["GET", "HEAD"], include_in_schema=False)
async def usage_settings_page(request: Request) -> Response:
    """Settings > Usage & credits (owner, 2026-12-31: usage under settings, as in ChatGPT).
    Without the build, the old usage page."""
    return await page(request, "settings/usage") or RedirectResponse("/usage")


@router.api_route("/expert-chat", methods=["GET", "HEAD"], include_in_schema=False)
async def expert_chat_page(request: Request) -> Response:
    """A chat with one expert (?id=...): its data comes from /api/experts, served by wi-expert."""
    return await page(request, "expert-chat") or RedirectResponse("/workspace")


catch_all = APIRouter(tags=["user-front"])


@catch_all.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
async def app_file(path: str) -> Response:
    """The app's static files. Pages go through page() above (sign-in first)."""
    if not available() or path.startswith(_NEVER) or path.endswith(".html"):
        raise HTTPException(status_code=404, detail="Not Found")
    if expert_front._resolve(path, _root()) is None or Path(path).suffix == "":
        raise HTTPException(status_code=404, detail="Not Found")
    return expert_front._serve(path, _root())
