"""GET /internal/experts/summary: the `expert` of the web's GET/PATCH /api/me
(wi_common.security.gate). /api/me is the web's own route (the user's
settings), so the gate does not forward it; it asks here instead, with the
service token and the user it resolved from the session (auth.py), so the web
never reads the expert tables. null when the user is no expert or
EXPERT_ONBOARDING_ENABLED is off.
"""
from fastapi import APIRouter

from wi_common.db.models import User
from wi_common.security.gate import EXPERT_SUMMARY_PATH, ExpertSummary

from .auth import CurrentUser
from .expert_onboarding.router import expert_summary

router = APIRouter(tags=["expert-summary"])


@router.get(EXPERT_SUMMARY_PATH, response_model=ExpertSummary | None)
async def summary(user: User = CurrentUser) -> ExpertSummary | None:
    found = await expert_summary(user)
    return None if found is None else ExpertSummary.model_validate(found.model_dump())
