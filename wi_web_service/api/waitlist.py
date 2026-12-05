"""Capture for someone who hit the invite gate at /login (see
auth/invites.py) and left an email instead - shown by the login page's
waitlist form when /auth/otp/request comes back 403. No auth: this is
reached by people who by definition can't sign in yet.
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select

from wi_common.db.models import WaitlistEntry
from wi_common.db.session import db_manager
from wi_common.utils.phone import normalize_phone_number

router = APIRouter(prefix="/waitlist", tags=["waitlist"])

# Plain str on the model, validated by hand below - EmailStr on the model
# itself would fail via FastAPI's automatic 422 body validation, which
# returns a pydantic error array rather than the plain {"detail": "..."}
# string every other error in this service (and the login page's JS) expects.
_EMAIL_ADAPTER = TypeAdapter(EmailStr)


class WaitlistRequest(BaseModel):
    phone_number: str
    email: str


@router.post("", response_model=None)
async def join_waitlist(body: WaitlistRequest) -> dict[str, str]:
    try:
        phone = normalize_phone_number(body.phone_number)
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Please enter a valid phone number.") from error

    try:
        email = _EMAIL_ADAPTER.validate_python(body.email)
    except ValidationError as error:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.") from error

    async with db_manager.session() as session:
        result = await session.execute(
            select(WaitlistEntry).where(WaitlistEntry.phone_number == phone)
        )
        entry = result.scalars().first()
        if entry is not None:
            # Resubmitting (e.g. a typo'd email) updates the same row
            # rather than erroring on the unique constraint.
            entry.email = email
        else:
            session.add(WaitlistEntry(phone_number=phone, email=email))
        await session.flush()
    return {"status": "joined"}
