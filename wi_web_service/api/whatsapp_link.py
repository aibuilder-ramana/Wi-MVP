"""demo.getwi.app-only "Connect your WhatsApp" signup step.

A visitor's WhatsApp display name is only ever revealed by the Meta Cloud
API on an incoming message - never from the phone number alone. This
mints a stateless, signed link-token (wi_data_access.utils.whatsapp_signing,
purpose="link") and a prefilled wa.me deep link; wi_super_root's Meta
webhook (meta_webhook.py's _try_consume_whatsapp_link_token) verifies the
token when the matching message arrives and writes the captured display
name + User.whatsapp_linked_at directly onto that user's own row, so this
service's /api/whatsapp-link/status can be polled for the result.

No database table for the token itself (2026-10-26, replacing
WhatsAppLinkCode) - see whatsapp_signing's module docstring for why.
User.whatsapp_linked_at is the one piece of real state that couldn't be
made stateless too: the captured RESULT, needed later by a separate
polling request.

beta.getwi.app has no use for this - the login phone number already IS the
WhatsApp identity there (see host_mode.is_demo_host's callers elsewhere).
Both routes 403 outside a demo host, same convention as other demo-only
surfaces in this codebase.
"""
import logging
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from wi_data_access.models import User
from wi_data_access.utils.whatsapp_signing import mint_token

from ..auth.session import CurrentUser
from ..config import get_settings
from ..host_mode import is_demo_host

router = APIRouter(prefix="/api/whatsapp-link", tags=["whatsapp-link"])
logger = logging.getLogger("wi_web_service")

_PURPOSE = "link"
# Matches whatsapp_signing's effective validity window (current + 2
# previous 10-min windows) - purely informational for the response, the
# token's own expiry is enforced by verify_token, not this number.
_EXPIRES_IN_SECONDS = 20 * 60


def _require_demo_host(request: Request) -> None:
    if not is_demo_host(request):
        raise HTTPException(status_code=403, detail="WhatsApp linking is only available on the demo site")


class WhatsAppLinkStartResponse(BaseModel):
    wa_link: str
    expires_in_seconds: int


@router.post("/start", response_model=WhatsAppLinkStartResponse)
async def start_whatsapp_link(request: Request, user: User = CurrentUser):
    _require_demo_host(request)

    display_number = get_settings().meta_whatsapp.display_number
    if not display_number:
        raise HTTPException(status_code=503, detail="WhatsApp is not configured yet")

    token = mint_token(_PURPOSE, user.id)
    message = f"Hi Wi, connect my account {token}"
    wa_link = f"https://wa.me/{display_number}?text={quote(message)}"
    return WhatsAppLinkStartResponse(wa_link=wa_link, expires_in_seconds=_EXPIRES_IN_SECONDS)


class WhatsAppLinkStatusResponse(BaseModel):
    linked: bool
    display_name: str | None = None


@router.get("/status", response_model=WhatsAppLinkStatusResponse)
async def whatsapp_link_status(request: Request, user: User = CurrentUser):
    _require_demo_host(request)
    if user.whatsapp_linked_at is None:
        return WhatsAppLinkStatusResponse(linked=False)
    return WhatsAppLinkStatusResponse(linked=True, display_name=user.name)
