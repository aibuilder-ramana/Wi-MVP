"""POST /internal/experts/signin: the expert side of the Google sign-in (D42).

wi-web-service authenticates the browser, creates the user and the Google
connection, and then calls this route with the service token. Behind both
EXPERT_ONBOARDING_ENABLED and EXPERT_ONBOARDING_V2_ENABLED: with either off,
it answers 404.

Creates the expert with the market taken from the browser's time zone, the
name/email/photo from Google and the Calendar connection, accepting `terms`
(the version the front sent) and `privacy_notice` (the one in force). An
expert that already exists only gets the Calendar connection updated.
"""
import logging
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from wi_common.db.models import Expert, ExpertConsent, GoogleConnection, User
from wi_common.db.session import db_manager
from wi_common.security.service_auth import require_service_token

from ..config import get_settings
from . import rules, state
from .router import _out, fail, require_enabled
from .schemas import ExpertOut, ExpertSigninIn

logger = logging.getLogger("wi_expert.expert_onboarding.signin")


def require_v2() -> None:
    if not get_settings().app.expert_onboarding_v2_enabled:
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(tags=["expert-onboarding-internal"],
                   dependencies=[Depends(require_enabled), Depends(require_v2), Depends(require_service_token)])


@router.post("/internal/experts/signin", response_model=ExpertOut)
async def signin(body: ExpertSigninIn) -> ExpertOut:
    market = rules.market_of_timezone(body.tz)
    current_terms = rules.CURRENT_CONSENTS[market]["terms"]
    # v3 (state.v3_on): the terms are accepted at the end of the sign-up, so none here.
    if body.terms_version is not None and body.terms_version != current_terms:
        fail(409, "terms_changed", current_version=current_terms)
    if body.terms_version is None and not state.v3_on():
        fail(409, "terms_changed", current_version=current_terms)

    async with db_manager.session() as session:
        connection = await session.get(GoogleConnection, body.google_connection_id)
        if connection is None or connection.user_id != body.user_id:
            fail(422, "validation", field="google_connection_id", reason="not this user's connection")
        expert = (await session.execute(
            select(Expert).where(Expert.user_id == body.user_id).with_for_update()
        )).scalar_one_or_none()
        now = datetime.now(UTC)
        if expert is not None:
            if expert.calendar_google_connection_id != body.google_connection_id:
                expert.calendar_google_connection_id = body.google_connection_id
                expert.updated_at = now
            return await _out(session, expert)

        # A Wi user becoming an expert (owner, 2026-12-17): what the account already knows
        # starts the sign-up - the city they told Wi (area and city only), confirmed in one tap.
        account = await session.get(User, body.user_id)
        known_city = (account.location_city or "").strip() if account is not None else ""
        expert = Expert(
            user_id=body.user_id, market=market, lifecycle="onboarding",
            first_name=body.first_name, last_name=body.last_name, email=body.email,
            avatar_url=body.avatar_url, google_sub=body.google_sub,
            calendar_google_connection_id=body.google_connection_id,
            onboarding={"city": known_city} if known_city else None,
        )
        session.add(expert)
        await session.flush()
        if body.terms_version is not None:
            session.add_all([
                ExpertConsent(expert_id=expert.id, kind="terms", market=market, version=body.terms_version,
                              accepted_at=now),
                ExpertConsent(expert_id=expert.id, kind="privacy_notice", market=market,
                              version=rules.CURRENT_CONSENTS[market]["privacy_notice"], accepted_at=now),
            ])
        logger.info("expert created by google sign-in", extra={"expert_id": str(expert.id), "market": market})
        return await _out(session, expert)
