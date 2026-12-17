"""The demo-expert inbox (owner, 2026-12-17): the owner opens the expert app as
one of the demo experts (scripts/seed_demo_experts.py) to try the expert side
of a chat end to end - see the chats users start with them and answer.

    GET  /api/demo-inbox          {experts: [{id, name}], acting}   owners only (else 404)
    POST /api/demo-inbox/act-as   {expert_id} to start, {expert_id: null} to stop

The choice is the wi_demo_as cookie. The gate honours it only when, on every
request, all of these hold - otherwise the request goes as the signed-in user:
  - the signed-in user is in DEMO_INBOX_OWNER_IDS;
  - the expert is in DEMO_INBOX_EXPERT_IDS;
  - the expert is a demo in its data (email demo.*@example.com, as the seed
    script makes them): a real expert can never be opened this way;
  - the request comes from a page of the expert app (/experts/..., the
    Referer the browser sends same-origin): the user app in another tab stays
    the owner's own, so both sides of one chat can be open at once.
Only the expert routes (the gate) change.
Each start and stop is logged with the two ids (no names, no content).
"""
import logging
import uuid
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from wi_common.db.models import Expert, User
from wi_common.db.session import db_manager
from wi_web_service.auth.session import get_current_user
from wi_web_service.config import get_settings

logger = logging.getLogger("wi_web_service.demo_inbox")

DEMO_AS_COOKIE = "wi_demo_as"
_MAX_AGE = 12 * 3600

router = APIRouter(tags=["demo-inbox"])


def _ids(raw: str) -> set[uuid.UUID]:
    out: set[uuid.UUID] = set()
    for part in raw.split(","):
        try:
            out.add(uuid.UUID(part.strip()))
        except ValueError:
            continue
    return out


def _owners() -> set[uuid.UUID]:
    return _ids(get_settings().app.demo_inbox_owner_ids)


def _demo_experts() -> list[uuid.UUID]:
    return sorted(_ids(get_settings().app.demo_inbox_expert_ids), key=str)


def _is_demo(expert: Expert | None) -> bool:
    email = (expert.email or "").lower() if expert is not None else ""
    return email.startswith("demo.") and email.endswith("@example.com")


def _cookie_expert(request: Request) -> uuid.UUID | None:
    raw = request.cookies.get(DEMO_AS_COOKIE)
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


def _from_expert_app(request: Request) -> bool:
    path = urlsplit(request.headers.get("referer") or "").path
    return path == "/experts" or path.startswith("/experts/")


async def acting_user(request: Request, user: User | None) -> User | None:
    """The user the gate sends as: the demo expert's account while the owner
    acts as one from the expert app, else `user` unchanged."""
    expert_id = _cookie_expert(request)
    if not _from_expert_app(request):
        return user
    if user is None or expert_id is None or user.id not in _owners() or expert_id not in _demo_experts():
        return user
    async with db_manager.session() as session:
        expert = await session.get(Expert, expert_id)
        if not _is_demo(expert):
            return user
        assert expert is not None  # noqa: S101 - narrowed by _is_demo  # nosec B101
        demo_user = await session.get(User, expert.user_id)
    return demo_user or user


class DemoExpert(BaseModel):
    id: str
    name: str


class DemoInboxOut(BaseModel):
    experts: list[DemoExpert]
    acting: str | None


class ActAsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expert_id: str | None


async def _owner(request: Request) -> User:
    user = await get_current_user(request)
    if user.id not in _owners():
        raise HTTPException(status_code=404, detail="Not Found")
    return user


async def _listed() -> list[DemoExpert]:
    ids = _demo_experts()
    if not ids:
        return []
    async with db_manager.session() as session:
        rows = (await session.execute(select(Expert).where(Expert.id.in_(ids)))).scalars().all()
    named = [DemoExpert(id=str(e.id), name=" ".join(p for p in (e.first_name, e.last_name) if p) or "Demo expert")
             for e in rows if _is_demo(e)]
    return sorted(named, key=lambda e: e.name)


@router.get("/api/demo-inbox", response_model=DemoInboxOut)
async def demo_inbox(request: Request) -> DemoInboxOut:
    await _owner(request)
    experts = await _listed()
    current = _cookie_expert(request)
    acting = str(current) if current and any(e.id == str(current) for e in experts) else None
    return DemoInboxOut(experts=experts, acting=acting)


@router.post("/api/demo-inbox/act-as", response_model=DemoInboxOut)
async def act_as(body: ActAsIn, request: Request, response: Response) -> DemoInboxOut:
    owner = await _owner(request)
    experts = await _listed()
    if body.expert_id is None:
        response.delete_cookie(DEMO_AS_COOKIE, path="/", secure=True, httponly=True, samesite="lax")
        logger.info("demo inbox stopped", extra={"owner_id": str(owner.id)})
        return DemoInboxOut(experts=experts, acting=None)
    if not any(e.id == body.expert_id for e in experts):
        raise HTTPException(status_code=404, detail="Not Found")
    response.set_cookie(DEMO_AS_COOKIE, body.expert_id, max_age=_MAX_AGE, path="/",
                        secure=True, httponly=True, samesite="lax")
    logger.info("demo inbox started", extra={"owner_id": str(owner.id), "expert_id": body.expert_id})
    return DemoInboxOut(experts=experts, acting=body.expert_id)
