"""The expert's public page: beta.getwi.app/@<handle>,
open to anyone with the link, no sign-in.

    GET /api/public/experts/{expert_id}          the public profile, the links the expert
                                                 kept at sign-up, and the next open times
    GET /api/public/experts/{expert_id}/qr.png   the page's QR code (qr_code.py), and
    GET /api/public/experts/{expert_id}/qr.svg   ?download=1 to save it as a file

Only an expert who finished sign-up and isn't blocked has a page; anything else
is a 404, the same as an unknown id. Only what the chat's profile already shows
(expert_profile.py) plus the expert's own links and a few open times: never the
email, phone, documents, consents or the calendar itself. The open times come
from the expert's availability and Wi's bookings (not Google's busy times, which
need a live call); the booking in the chat confirms the real time.
"""
import asyncio
import logging
import uuid
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Expert, ExpertAvailability, ExpertPhoto
from wi_common.db.session import db_manager
from wi_common.expert_handles import is_valid_handle, public_profile_path
from wi_common.utils.timezones import valid_timezone
from wi_expert.config import get_settings
from wi_expert.expert_chats.starters import for_page as starters_for_page
from wi_expert.expert_onboarding.router import fail

from . import qr_code
from .consultation import _free_slots, slot_label
from .deps import require_chats_enabled
from .expert_profile import profile_of
from .schemas import ExpertProfileOut

logger = logging.getLogger("wi_expert.expert_chats.public_profile")

router = APIRouter(tags=["expert-public"], dependencies=[Depends(require_chats_enabled)])

OPEN_TIMES = 3
DEFAULT_MINUTES = 30


class PublicLink(BaseModel):
    url: str
    label: str
    title: str


class OpenTime(BaseModel):
    starts_at: str
    label: str


class PublicExpertOut(BaseModel):
    id: str
    slug: str | None = None     # the address by name, when the expert has one
    profile: ExpertProfileOut
    links: list[PublicLink]
    # The next few open times for the shortest call, labelled in `timezone` (the expert's).
    open_times: list[OpenTime]
    open_minutes: int
    timezone: str | None
    # The next open times for every call length the expert offers ("30" -> [...]).
    open_times_by_length: dict[str, list[OpenTime]] = {}
    # The page's full address, from PUBLIC_BASE_URL (the QR code on the Wi card opens it).
    public_url: str | None = None
    # The card's "Ask me ..." line and the page's starter questions: the expert's own,
    # else the model's (written at onboarding), else built from their expertise (starters.py).
    ask_me: str | None = None
    starter_questions: list[str] = []


async def expert_at(session: AsyncSession, address: str) -> Expert | None:
    """Resolve an internal API address by UUID or by case-insensitive handle."""
    try:
        return await session.get(Expert, uuid.UUID(address))
    except ValueError:
        handle = address.lower()
        if not is_valid_handle(handle):
            return None
        return (await session.execute(
            select(Expert).where(Expert.public_slug == handle)
        )).scalar_one_or_none()


def _public(expert: Expert | None) -> bool:
    return expert is not None and expert.lifecycle != "onboarding" and expert.blocked_reason is None


def _links(expert: Expert) -> list[PublicLink]:
    """Where to find the expert, in the page's order (owner, 2026-12-19): their LinkedIn,
    then their own websites, then what Wi's search found. The page's "Find ... on" shows
    the first. Any LinkedIn we have is shown, entered or found (owner, 2026-12-19,
    replacing the 2026-12-18 verified-only rule, which nothing could satisfy)."""
    ob = expert.onboarding or {}

    def rows(raw: Any) -> list[PublicLink]:
        out = []
        for item in raw or []:
            if isinstance(item, dict) and str(item.get("url") or "").startswith(("https://", "http://")):
                out.append(PublicLink(url=str(item["url"]), label=str(item.get("label") or ""),
                                      title=str(item.get("title") or "")))
        return out

    own, found = rows(ob.get("websites")), rows(ob.get("links"))
    entered = str(ob.get("linkedin_url") or "")
    linkedin = ([PublicLink(url=entered, label="LinkedIn", title="")] if entered.startswith("https://") else []) + \
        [x for x in [*own, *found] if "linkedin.com/" in x.url.lower()]
    others = [x for x in [*own, *found] if "linkedin.com/" not in x.url.lower()]
    seen: set[str] = set()
    ordered: list[PublicLink] = []
    for link in [*linkedin[:1], *others]:
        key = link.url.rstrip("/").lower()
        if key not in seen:
            seen.add(key)
            ordered.append(link)
    return ordered


def _public_url(expert: Expert) -> str | None:
    """None (and an error logged) if a finished expert has no handle: never a
    UUID address, never an empty one."""
    if expert.public_slug:
        return get_settings().app.public_page_link(public_profile_path(expert.public_slug))
    logger.error("public expert has no handle", extra={"expert_id": str(expert.id)})
    return None


def _page_photo(expert: Expert, url: str | None) -> bool:
    """The photo the expert uploaded, else the picture of the Google account they
    connected on their profile (owner, 2026-12-31: "when the expert connects their
    Google account, show its icon"). Never the picture of the Wi account they signed
    in with, which may be another person's (owner, 2026-12-19). Else the initials."""
    if not url:
        return False
    if url.startswith(f"/api/public/experts/{expert.id}/photo"):
        return True
    return bool(expert.google_sub) and url == expert.avatar_url and url.startswith("https://")


@router.get("/api/public/experts/{expert_id}", response_model=PublicExpertOut)
async def public_expert(expert_id: str) -> PublicExpertOut:
    async with db_manager.session() as session:
        expert = await expert_at(session, expert_id)
        if not _public(expert):
            fail(404, "expert_not_found")
        assert expert is not None  # noqa: S101 - narrowed by _public  # nosec B101
        profile = await profile_of(session, expert)
        if not _page_photo(expert, profile.avatar.url):
            profile = profile.model_copy(update={"avatar": profile.avatar.model_copy(update={"url": None})})
        minutes = min((o.duration_minutes for o in profile.offerings), default=DEFAULT_MINUTES)
        availability = await session.get(ExpertAvailability, expert.id)
        zone = availability.timezone if availability is not None and valid_timezone(availability.timezone) else None
        by_length: dict[str, list[OpenTime]] = {}
        if zone is not None:
            now = datetime.now(UTC)
            for length in sorted({o.duration_minutes for o in profile.offerings} | {minutes}):
                starts = await _free_slots(session, expert.id, length, now, want=OPEN_TIMES)
                by_length[str(length)] = [
                    OpenTime(starts_at=s.isoformat(), label=slot_label(s.astimezone(ZoneInfo(zone)))) for s in starts]
        # Read only: a page view never calls the model (owner, 2026-12-19; starters.py).
        starters, ask = starters_for_page(expert.profile or {}, profile)
        return PublicExpertOut(
            id=str(expert.id), slug=expert.public_slug, profile=profile, links=_links(expert),
            open_times=by_length.get(str(minutes), []), open_minutes=minutes, timezone=zone,
            open_times_by_length=by_length,
            public_url=_public_url(expert),
            ask_me=ask, starter_questions=starters,
        )


@router.get("/api/public/experts/{expert_id}/photo")
async def public_photo(expert_id: str) -> Response:
    """The photo the expert uploaded, for anyone who can see the page. The
    URL carries a version (?v=), so it can be cached for long."""
    async with db_manager.session() as session:
        expert = await expert_at(session, expert_id)
        if not _public(expert):
            fail(404, "expert_not_found")
        assert expert is not None  # noqa: S101 - narrowed by _public  # nosec B101
        photo = await session.get(ExpertPhoto, expert.id)
        if photo is None:
            fail(404, "photo_not_found")
        return Response(content=photo.data, media_type=photo.content_type, headers={
            "Cache-Control": "public, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
        })


@router.get("/api/public/experts/{expert_id}/qr.png")
async def public_qr_png(expert_id: str, download: bool = False) -> Response:
    """The page's QR code as a 1024 x 1024 PNG; ?download=1 saves it as a file."""
    return await _qr(expert_id, "png", download)


@router.get("/api/public/experts/{expert_id}/qr.svg")
async def public_qr_svg(expert_id: str, download: bool = False) -> Response:
    """The page's QR code as an SVG (the Profile and the Wi card show this one)."""
    return await _qr(expert_id, "svg", download)


async def _qr(address: str, kind: str, download: bool) -> Response:
    """Drawn from the page's address on every request, nothing stored (qr_code.py):
    for anyone who can see the page, by id or by handle."""
    async with db_manager.session() as session:
        expert = await expert_at(session, address)
        if not _public(expert):
            fail(404, "expert_not_found")
        assert expert is not None  # noqa: S101 - narrowed by _public  # nosec B101
        url = _public_url(expert)
        if url is None or expert.public_slug is None:   # logged by _public_url
            fail(404, "expert_not_found")
        handle = expert.public_slug
    headers = {
        # The same address always gives the same image. A day, not a year, so a
        # change to how codes are drawn reaches every browser quickly.
        "Cache-Control": "public, max-age=86400",
        "X-Content-Type-Options": "nosniff",
    }
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{qr_code.file_name(handle, kind)}"'
    # Drawing is plain CPU work (a PNG takes ~6-9 ms): off the event loop, after the
    # session is closed. A failure is the app's generic 500, logged without details.
    if kind == "png":
        return Response(content=await asyncio.to_thread(qr_code.png, url), media_type="image/png", headers=headers)
    return Response(content=await asyncio.to_thread(qr_code.svg, url), media_type="image/svg+xml", headers=headers)
