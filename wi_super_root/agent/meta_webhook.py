"""Direct Meta Graph API webhook - inbound receiving + dispatch to the
agent, outbound send via tools/meta_tool.py.

Trimmed down (2026-10, when wi_super_root became agent-only) from the
old meta/webhook.py - that file's briefs list, recommendation carousels,
and group-chat lifecycle handling existed for the retired
answer_pipeline._answer_and_reply flow (carousels rendered Circle/Social
candidates; the real agent has no recommend_people tool at all now -
see tools/__init__.py - that logic moved to wi_demo, demo-only). Only
plain text in/out survives here; carousels/briefs/groups can come back
as their own tool(s) later if the agent regains that capability - this
is not a claim that nobody wants them, just that they don't have an
agent-side equivalent yet.

Meta is the sole WhatsApp channel (2026-10, Twilio removed) - see
config.py's MetaWhatsAppConfig docstring.
"""
import hashlib
import hmac
import logging

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import PlainTextResponse

from .config import get_settings
from .pipeline import _answer_via_agent
from .tools.meta_tool import send_text_message

logger = logging.getLogger("wi_super_root.agent.meta_webhook")

router = APIRouter()


@router.get("/webhooks/whatsapp-meta")
async def verify_webhook(request: Request):
    """Meta's one-time handshake when you save the webhook URL in the App
    Dashboard - echoes hub.challenge back only if hub.verify_token
    matches META_WHATSAPP_WEBHOOK_VERIFY_TOKEN.
    """
    params = request.query_params
    settings = get_settings().meta_whatsapp
    if params.get("hub.mode") == "subscribe" and params.get("hub.verify_token") == settings.webhook_verify_token:
        return PlainTextResponse(params.get("hub.challenge", ""))
    raise HTTPException(status_code=403, detail="Verification token mismatch")


async def _verify_meta_signature(request: Request, raw_body: bytes) -> None:
    settings = get_settings().meta_whatsapp
    if not settings.validate_signatures:
        return
    if not settings.app_secret:
        raise HTTPException(status_code=500, detail="META_WHATSAPP_APP_SECRET is not configured")

    signature = request.headers.get("x-hub-signature-256", "")
    expected = "sha256=" + hmac.new(settings.app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise HTTPException(status_code=403, detail="Invalid webhook signature")


@router.post("/webhooks/whatsapp-meta")
async def receive_webhook(request: Request, background_tasks: BackgroundTasks):
    raw_body = await request.body()
    await _verify_meta_signature(request, raw_body)
    payload = await request.json()

    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for message in value.get("messages", []):
                try:
                    _handle_message(message, background_tasks)
                except Exception:
                    # An unhandled error here must not propagate: Meta
                    # retries a non-2xx webhook response, resending the
                    # same message repeatedly instead of the single
                    # clean failure a try/except turns it into.
                    logger.error(
                        "failed to handle inbound message", exc_info=True,
                        extra={"from_number": message.get("from", "")},
                    )

    return {"status": "received"}


def _handle_message(message: dict, background_tasks: BackgroundTasks) -> None:
    if message.get("type") != "text":
        return
    from_number = message.get("from", "")
    body = (message.get("text", {}).get("body") or "").strip()
    if not from_number or not body:
        return
    logger.info(
        "meta whatsapp message received",
        extra={"from_number": from_number, "body_preview": body[:80]},
    )
    background_tasks.add_task(_answer_via_agent, from_number, body, send_text_message)
