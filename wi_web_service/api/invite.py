"""The Invite tab's one endpoint - a user's own invite code plus how many
accounts exist because of it. No pagination/detail list of who they've
invited, just the count; matches app_ui.py's render_invite_page mockup.
"""
from sqlalchemy import func, select

from fastapi import APIRouter
from pydantic import BaseModel

from wi_data_access.models import User
from wi_data_access.utils.database import db_manager

from ..auth.session import CurrentUser

router = APIRouter(prefix="/api/me/invite", tags=["invite"])


class InviteResponse(BaseModel):
    invite_code: str
    invited_count: int


@router.get("", response_model=InviteResponse)
async def get_my_invite(user: User = CurrentUser):
    async with db_manager.session() as session:
        result = await session.execute(
            select(func.count()).select_from(User).where(User.invited_by_id == user.id)
        )
        invited_count = result.scalar_one()
    return InviteResponse(invite_code=user.invite_code, invited_count=invited_count)
