"""demo.getwi.app-only "Connect your WhatsApp" signup step.

A visitor's WhatsApp display name is only ever revealed by the Meta Cloud
API on an incoming message - never from the phone number alone (see the
WhatsAppLinkCode model docstring). This issues a short-lived, single-use
code and a prefilled wa.me deep link; wi_super_root's Meta webhook
(meta_webhook.py's _consume_whatsapp_link_code) consumes the code when the
matching message arrives and records the display name here, so this
service's /api/whatsapp-link/status can be polled for the result.

beta.getwi.app has no use for this - the login phone number already IS the
WhatsApp identity there (see host_mode.is_demo_host's callers elsewhere).
Both routes 403 outside a demo host, same convention as other demo-only
surfaces in this codebase.
"""
import logging
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select

from wi_data_access.models import User, WhatsAppLinkCode
from wi_data_access.utils.database import db_manager

from ..auth.session import CurrentUser
from ..config import get_settings
from ..host_mode import is_demo_host

router = APIRouter(prefix="/api/whatsapp-link", tags=["whatsapp-link"])
logger = logging.getLogger("wi_web_service")

_CODE_TTL_MINUTES = 10


def _require_demo_host(request: Request) -> None:
    if not is_demo_host(request):
        raise HTTPException(status_code=403, detail="WhatsApp linking is only available on the demo site")


class WhatsAppLinkStartResponse(BaseModel):
    code: str
    wa_link: str
    expires_in_seconds: int


@router.post("/start", response_model=WhatsAppLinkStartResponse)
async def start_whatsapp_link(request: Request, user: User = CurrentUser):
    _require_demo_host(request)

    display_number = get_settings().meta_whatsapp.display_number
    if not display_number:
        raise HTTPException(status_code=503, detail="WhatsApp is not configured yet")

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=_CODE_TTL_MINUTES)

    # token_hex(4) matches User.invite_code's own generator (phone.py's
    # generate_unique_invite_code) - 8 hex chars, short enough to type/read
    # back out of a WhatsApp message, long enough that a stranger guessing
    # another visitor's live code within its 10-minute window is not a
    # realistic concern for a demo flow.
    async with db_manager.session() as session:
        for _ in range(5):
            code = secrets.token_hex(4)
            existing = await session.execute(
                select(WhatsAppLinkCode).where(WhatsAppLinkCode.code == code)
            )
            if existing.scalar_one_or_none() is None:
                break
        else:
            raise HTTPException(status_code=500, detail="Could not generate a linking code")

        session.add(WhatsAppLinkCode(user_id=user.id, code=code, expires_at=expires_at))

    message = f"Hi Wi, connect my account {code}"
    wa_link = f"https://wa.me/{display_number}?text={quote(message)}"
    return WhatsAppLinkStartResponse(
        code=code, wa_link=wa_link, expires_in_seconds=_CODE_TTL_MINUTES * 60,
    )


class WhatsAppLinkStatusResponse(BaseModel):
    linked: bool
    expired: bool
    display_name: str | None = None


@router.get("/status", response_model=WhatsAppLinkStatusResponse)
async def whatsapp_link_status(request: Request, code: str, user: User = CurrentUser):
    _require_demo_host(request)

    async with db_manager.session() as session:
        result = await session.execute(
            select(WhatsAppLinkCode).where(
                WhatsAppLinkCode.code == code,
                WhatsAppLinkCode.user_id == user.id,
            )
        )
        link = result.scalar_one_or_none()

    if link is None:
        raise HTTPException(status_code=404, detail="Unknown linking code")
    if link.consumed_at is not None:
        return WhatsAppLinkStatusResponse(linked=True, expired=False, display_name=link.whatsapp_display_name)
    expired = datetime.now(timezone.utc) > link.expires_at
    return WhatsAppLinkStatusResponse(linked=False, expired=expired)
