"""/api/me/expert: the expert side of the signed-in user (Wi Experts API
contract §6.2). Behind EXPERT_ONBOARDING_ENABLED: off, every route is a 404.

    POST   /api/me/expert            create it, accepting terms + privacy notice
    GET    /api/me/expert            everything the front needs (ExpertOut)
    PATCH  /api/me/expert            identity / profile / offerings
    POST   /api/me/expert/consents   accept a text, or revoke one
    DELETE /api/me/expert            delete the expert side, keep the account

The user always comes from the session, never from the body. Every write
returns the full ExpertOut, so the front never needs a second GET.
"""
import logging
from datetime import UTC, datetime
from typing import Any, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Expert, ExpertConsent, ExpertOffering, User
from wi_common.db.session import db_manager

from ..auth.session import CurrentUser
from ..config import get_settings
from . import rules, state
from .schemas import (
    ConsentChangeIn,
    CreateExpertIn,
    ExpertOut,
    ExpertSummaryOut,
    IdentityIn,
    OfferingIn,
    ProfileIn,
    UpdateExpertIn,
)

logger = logging.getLogger("wi_web_service.expert_onboarding")


def require_enabled() -> None:
    if not get_settings().app.expert_onboarding_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(prefix="/api/me/expert", tags=["expert-onboarding"], dependencies=[Depends(require_enabled)])


def fail(status: int, code: str, **extra: Any) -> NoReturn:
    """Domain errors: `detail` is an object with a stable `code` (contract §3)."""
    raise HTTPException(status_code=status, detail={"code": code, **extra})


async def _expert_of(session: AsyncSession, user: User, *, lock: bool = False) -> Expert:
    query = select(Expert).where(Expert.user_id == user.id)
    if lock:
        query = query.with_for_update()
    expert = (await session.execute(query)).scalar_one_or_none()
    if expert is None:
        fail(404, "no_expert")
    return expert


async def _out(session: AsyncSession, expert: Expert) -> ExpertOut:
    await session.flush()
    await session.refresh(expert)
    return state.to_out(await state.load(session, expert))


async def expert_summary(user: User) -> ExpertSummaryOut | None:
    """GET /api/me's `expert`: null when the flag is off or there is none."""
    if not get_settings().app.expert_onboarding_enabled:
        return None
    async with db_manager.session() as session:
        expert = (await session.execute(select(Expert).where(Expert.user_id == user.id))).scalar_one_or_none()
        if expert is None:
            return None
        return state.summary(await state.load(session, expert))


def _check_consent_version(market: str, kind: str, version: str) -> None:
    current = rules.CURRENT_CONSENTS[market][kind]
    if version != current:
        fail(422, "consent_required", kind=kind, current_version=current)


@router.post("", response_model=ExpertOut, status_code=201)
async def create_expert(body: CreateExpertIn, user: User = CurrentUser) -> ExpertOut:
    market = rules.market_of_phone(user.phone_number)
    if market is None or market not in get_settings().app.expert_markets_open():
        fail(422, "market_not_open")
    given = {c.kind: c.version for c in body.consents}
    for kind in rules.REQUIRED_TO_START:
        if kind not in given:
            fail(422, "consent_required", kind=kind, current_version=rules.CURRENT_CONSENTS[market][kind])
    for kind, version in given.items():
        _check_consent_version(market, kind, version)

    async with db_manager.session() as session:
        existing = (await session.execute(select(Expert.id).where(Expert.user_id == user.id))).first()
        if existing is not None:
            fail(409, "expert_exists")
        now = datetime.now(UTC)
        expert = Expert(user_id=user.id, market=market, lifecycle="onboarding")
        session.add(expert)
        await session.flush()
        session.add_all([
            ExpertConsent(expert_id=expert.id, kind=kind, market=market, version=version, accepted_at=now)
            for kind, version in given.items()
        ])
        logger.info("expert created", extra={"expert_id": str(expert.id), "market": market})
        return await _out(session, expert)


@router.get("", response_model=ExpertOut)
async def get_expert(user: User = CurrentUser) -> ExpertOut:
    async with db_manager.session() as session:
        return state.to_out(await state.load(session, await _expert_of(session, user)))


def _apply_identity(expert: Expert, body: IdentityIn) -> None:
    if expert.verified_name is not None:
        fail(409, "name_locked")
    expert.first_name = body.first_name
    if "last_name" in body.model_fields_set:
        expert.last_name = body.last_name or None


def _apply_profile(expert: Expert, body: ProfileIn, now: datetime) -> None:
    if expert.profile is None:
        fail(409, "wrong_lifecycle", lifecycle=expert.lifecycle, reason="no profile generated yet")
    profile = dict(expert.profile)
    for field in body.model_fields_set:
        value = getattr(body, field)
        if value is None and field != "years_experience":
            fail(422, "validation", field=f"profile.{field}", reason="can't be cleared")
        profile[field] = value
    if expert.lifecycle != "onboarding" and not state.profile_complete(profile):
        fail(422, "validation", field="profile", reason="would leave the profile incomplete")
    expert.profile = profile
    expert.profile_edited_at = now


def _offerings_error(expert: Expert, offerings: list[OfferingIn]) -> str | None:
    if expert.lifecycle != "onboarding" and not offerings:
        return "at least one offering once registered"
    durations = [o.duration_minutes for o in offerings]
    if len(set(durations)) != len(durations):
        return "one offering per duration"
    currency = rules.CURRENCY[expert.market]
    for o in offerings:
        if o.currency != currency:
            return f"currency must be {currency}"
        error = rules.price_error(o.price_minor, o.currency)
        if error:
            return error
    return None


async def _replace_offerings(session: AsyncSession, expert: Expert, offerings: list[OfferingIn]) -> None:
    error = _offerings_error(expert, offerings)
    if error:
        fail(422, "validation", field="offerings", reason=error)
    await session.execute(delete(ExpertOffering).where(ExpertOffering.expert_id == expert.id))
    session.add_all([
        ExpertOffering(expert_id=expert.id, duration_minutes=o.duration_minutes,
                       price_minor=o.price_minor, currency=o.currency)
        for o in offerings
    ])


@router.patch("", response_model=ExpertOut)
async def update_expert(body: UpdateExpertIn, user: User = CurrentUser) -> ExpertOut:
    """Omitted = unchanged; offerings replace the whole list."""
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        now = datetime.now(UTC)
        if body.identity is not None:
            _apply_identity(expert, body.identity)
        if body.profile is not None:
            _apply_profile(expert, body.profile, now)
        if "offerings" in body.model_fields_set:
            await _replace_offerings(session, expert, body.offerings or [])
        expert.updated_at = now
        return await _out(session, expert)


@router.post("/consents", response_model=ExpertOut)
async def change_consent(body: ConsentChangeIn, user: User = CurrentUser) -> ExpertOut:
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        bundle = await state.load(session, expert)
        active = state.active_consents(bundle).get(body.kind)
        now = datetime.now(UTC)
        if body.revoke:
            if body.kind in rules.REQUIRED_TO_START:
                # Withdrawing these means leaving Wi Experts: DELETE /api/me/expert.
                fail(422, "validation", field="kind", reason="delete the expert profile to withdraw this")
            if active is not None:
                active.revoked_at = now
        else:
            if body.version is None:
                fail(422, "validation", field="version", reason="required to accept")
            _check_consent_version(expert.market, body.kind, body.version)
            if active is None or active.version != body.version:
                if active is not None:
                    active.revoked_at = now
                session.add(ExpertConsent(expert_id=expert.id, kind=body.kind, market=expert.market,
                                          version=body.version, accepted_at=now))
        return await _out(session, expert)


@router.delete("", status_code=204)
async def delete_expert(user: User = CurrentUser) -> Response:
    """Deletes the expert side (everything cascades); the consumer account and
    the session stay. Held earnings would block this; there are none until
    bookings exist."""
    async with db_manager.session() as session:
        expert = await _expert_of(session, user, lock=True)
        await session.delete(expert)
        logger.info("expert deleted", extra={"expert_id": str(expert.id)})
    return Response(status_code=204)
