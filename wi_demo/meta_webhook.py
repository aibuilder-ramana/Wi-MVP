"""Direct Meta Graph API webhook for the simple demo pipeline - inbound
receiving + dispatch to _answer_and_reply, outbound send via
meta_sender.py. Same shape as wi_super_root/agent/meta_webhook.py, just
pointed at the plain pipeline instead of the agent.
"""
import hashlib
import hmac
import logging

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import PlainTextResponse

from .config import get_settings
from .meta_sender import send_text_message
from .pipeline import _answer_and_reply

logger = logging.getLogger("wi_demo.meta_webhook")

router = APIRouter()


@router.get("/webhooks/whatsapp-meta")
async def verify_webhook(request: Request):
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
    background_tasks.add_task(_answer_and_reply, from_number, body, send_text_message)
