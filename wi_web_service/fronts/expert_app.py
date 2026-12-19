"""Serve the Wi Experts static export under /experts (flag EXPERT_FRONT_ENABLED).

The export is built by the Dockerfile from wi_web_service/experts_front/ and copied to
/srv/experts_front (outside /app: the local compose volume shadows /app).
This module only reads files from EXPERT_FRONT_DIR; it never lists a
directory and refuses paths that resolve outside it.

The global StrictCSPMiddleware hardens every text/html response (nonce +
handler shim) and install_http_hardening sets the other security headers.
This handler adds only what is specific to the front: the microphone policy
and the cache policy (the global middleware uses setdefault, so these win).
"""
import mimetypes
from pathlib import Path
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from wi_common.expert_handles import handle_from_route_segment, is_valid_handle, public_profile_path
from wi_web_service.config import get_settings

# Python's mimetypes doesn't know every asset Next can emit; register the
# common ones so the browser gets a usable Content-Type.
for _type, _extensions in {
    "font/woff2": (".woff2",),
    "font/woff": (".woff",),
    "image/webp": (".webp",),
    "image/avif": (".avif",),
    "text/javascript": (".js", ".mjs"),
    "text/css": (".css",),
}.items():
    for _extension in _extensions:
        mimetypes.add_type(_type, _extension)


def require_enabled() -> None:
    if not get_settings().app.expert_front_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(tags=["expert-front"], dependencies=[Depends(require_enabled)])

_HTML_POLICY = "camera=(), microphone=(self), geolocation=(), payment=()"


def _root() -> Path:
    return Path(get_settings().app.expert_front_dir).resolve()


def _resolve(path: str, root: Path | None = None) -> Path | None:
    """A real file inside the front directory, or None (never directory listing)."""
    root = root or _root()
    if not root.is_dir():
        return None
    cleaned = path.strip("/")
    if not cleaned:
        candidates = [root / "index.html"]
    else:
        base = root / cleaned
        candidates = [base]
        if not base.suffix:
            # Next's export uses x.html, but accept x/index.html too.
            candidates += [base.with_suffix(".html"), base / "index.html"]
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved.is_relative_to(root) and resolved.is_file():
            return resolved
    return None


def _headers(file: Path, root: Path | None = None) -> dict[str, str]:
    relative = file.relative_to(root or _root()).as_posix()
    if file.suffix == ".html":
        return {"Permissions-Policy": _HTML_POLICY, "Cache-Control": "no-store"}
    if relative.startswith("_next/static/"):
        return {"Cache-Control": "public, max-age=31536000, immutable"}
    return {"Cache-Control": "public, max-age=86400"}


def _not_found(root: Path | None = None) -> Response:
    root = root or _root()
    page = root / "404.html"
    try:
        resolved = page.resolve()
    except OSError:
        resolved = None
    if resolved is not None and resolved.is_relative_to(root) and resolved.is_file():
        return FileResponse(resolved, status_code=404, headers=_headers(resolved, root))
    raise HTTPException(status_code=404, detail="Not Found")


def _serve(path: str, root: Path | None = None) -> Response:
    """The file at `path` in a static export (`root`: the experts' by default;
    user_front.py passes its own)."""
    root = root or _root()
    file = _resolve(path, root)
    if file is None:
        return _not_found(root)
    return FileResponse(file, headers=_headers(file, root))


# One exported chat page for every id (the page reads the id from the address).
_ONE_PAGE_FOR_EVERY_ID = {"chats"}


def _moved(path: str, request: Request) -> str | None:
    """Where an old address of the expert app lives now (owner, 2026-12-17: one
    redirect from the server, never a chain in the browser), or None."""
    first = path.strip("/").split("/")[0]
    if first == "":
        return "/experts/chats"
    if first == "chat":                       # /chat?c=<id> -> /chats/<id>
        chat_id = request.query_params.get("c", "")
        return f"/experts/chats/{quote(chat_id, safe='')}" if chat_id and chat_id != "wi" else "/experts/chats"
    if first == "expert":                     # the user's view of an expert: the user app
        chat_id = request.query_params.get("c", "")
        return f"/expert-chat?{urlencode({'chat': chat_id})}" if chat_id else "/"
    if first in ("onboarding", "login"):      # sign-up and sign-in live in the user app
        return "/expert"
    return None


@router.api_route("/experts", methods=["GET", "HEAD"], include_in_schema=False)
async def expert_front_root() -> Response:
    return RedirectResponse("/experts/chats", status_code=302)


@router.api_route("/experts/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
async def expert_front_path(path: str, request: Request) -> Response:
    moved = _moved(path, request)
    if moved is not None:
        return RedirectResponse(moved, status_code=302)
    # The public page: /experts/@handle (one trailing slash accepted).
    if path.startswith("@"):
        handle = handle_from_route_segment(path)
        file = _resolve("p") if handle is not None else None
        if handle is None or file is None:
            return _not_found()
        from wi_web_service.fronts.expert_share import public_page

        html = await public_page(file, handle)
        return HTMLResponse(html, headers=_headers(file)) if html is not None else _not_found()
    # Links shared before 2026-12-19 (/experts/p/<name or id>): a permanent
    # redirect to the expert's /experts/@handle (owner, 2026-12-19).
    if path == "p" or path == "p.html" or path.startswith("p/"):
        return await _old_public_link(path, request)

    # /experts/chats/<chat id> remains one exported page for every chat.
    parts = path.strip("/").split("/")
    if len(parts) == 2 and parts[0] in _ONE_PAGE_FOR_EVERY_ID and parts[1] and "." not in parts[1]:  # noqa: PLR2004
        return _serve(parts[0])
    return _serve(path)


async def _old_public_link(path: str, request: Request) -> Response:
    from wi_web_service.fronts.expert_share import Unavailable, lookup

    address = path[2:].rstrip("/") if path.startswith("p/") else ""
    if not address or "/" in address:
        return _not_found()
    try:
        data = await lookup(address.lower())
    except Unavailable:
        return Response("Try again in a moment.", status_code=503, headers={"Retry-After": "5"})
    handle = str((data or {}).get("slug") or "")
    if not is_valid_handle(handle):
        return _not_found()
    target = public_profile_path(handle)
    if request.url.query:
        target += f"?{request.url.query}"
    return RedirectResponse(f"/{target.lstrip('/')}", status_code=301)
