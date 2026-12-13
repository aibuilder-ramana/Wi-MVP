"""Sign in to Wi Experts with Google (D42, plan-onboarding-v2).

Only wi-web-service authenticates browsers, so the expert's Google round trip
lives here (D36). This module is ours: it reuses, without editing,
`google_signin.find_or_create_account` / `issue_session_cookie` and
`wi_common.google.connections`.

V00 ships the one piece the front needs before it has a session: a public,
cache-free config endpoint. The start and callback routes arrive in V01.

    GET /auth/expert-google/config -> {onboarding_v2, signin_available}

No session, no personal data. Mounted always (not only with the flag): with
the flag off it answers `onboarding_v2: false`.
"""
from fastapi import APIRouter, Response
from pydantic import BaseModel

from ..config import get_settings

router = APIRouter(tags=["auth"])


class ExpertSigninConfigOut(BaseModel):
    onboarding_v2: bool
    signin_available: bool


@router.get("/auth/expert-google/config", response_model=ExpertSigninConfigOut)
async def config(response: Response) -> ExpertSigninConfigOut:
    """What the expert front reads once at startup (its guard and entry
    screens). Never cached: flipping the flag must reach the next load."""
    response.headers["Cache-Control"] = "no-store"
    return ExpertSigninConfigOut(
        onboarding_v2=get_settings().app.expert_onboarding_v2_enabled,
        # V01 adds EXPERT_SIGNIN_MODE; until then Google sign-in is not offered.
        signin_available=False,
    )
