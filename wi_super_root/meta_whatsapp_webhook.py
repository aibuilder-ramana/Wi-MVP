"""Direct Meta Graph API webhook - the "View Briefs" interactive flow.

template tap (type="button") -> send_list_message (5 static briefs)
list item tap (interactive.list_reply) -> send_text_message (that brief's
    static answer)

Static BRIEFS content only, by explicit choice, to prove the tap -> list ->
selection -> answer round trip end to end before wiring in any real content
source. Entirely separate from the Twilio pipeline in main.py - see
config.py's MetaWhatsAppConfig docstring.
"""
import hashlib
import hmac
import logging

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import PlainTextResponse

from .answer_pipeline import ACK_MESSAGE, _answer_and_reply
from .config import get_settings
from .meta_whatsapp_sender import send_list_message, send_text_message

logger = logging.getLogger("wi_super_root.meta_whatsapp_webhook")

router = APIRouter()

BRIEFS = [
    {
        "id": "brief_1",
        "title": "Brief 1",
        "description": "First test brief",
        "answer": "This is the placeholder answer for Brief 1.",
    },
    {
        "id": "brief_2",
        "title": "Brief 2",
        "description": "Second test brief",
        "answer": "This is the placeholder answer for Brief 2.",
    },
    {
        "id": "brief_3",
        "title": "Brief 3",
        "description": "Third test brief",
        "answer": "This is the placeholder answer for Brief 3.",
    },
    {
        "id": "brief_4",
        "title": "Brief 4",
        "description": "Fourth test brief",
        "answer": "This is the placeholder answer for Brief 4.",
    },
    {
        "id": "brief_5",
        "title": "Brief 5",
        "description": "Fifth test brief",
        "answer": "This is the placeholder answer for Brief 5.",
    },
]
_BRIEFS_BY_ID = {brief["id"]: brief for brief in BRIEFS}


@router.get("/webhooks/whatsapp-meta")
async def verify_webhook(request: Request):
    """Meta's one-time handshake when you save the webhook URL in the App
    Dashboard - echoes hub.challenge back only if hub.verify_token matches
    META_WHATSAPP_WEBHOOK_VERIFY_TOKEN.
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
            for message in change.get("value", {}).get("messages", []):
                try:
                    _handle_message(message, background_tasks)
                except Exception:
                    # An unhandled error here (e.g. the outbound send to
                    # Meta itself failing - expired token, bad request)
                    # must not propagate: Meta retries a non-2xx webhook
                    # response, resending the same message repeatedly
                    # (observed: 6 retries for one failed send) instead of
                    # the single clean failure a try/except turns it into.
                    logger.error(
                        "failed to handle inbound message", exc_info=True,
                        extra={"from_number": message.get("from", "")},
                    )

    return {"status": "received"}


def _send_briefs_list(from_number: str) -> None:
    send_list_message(
        to_number=from_number,
        body_text="Pick a brief to read:",
        button_text="View Briefs",
        rows=[{"id": b["id"], "title": b["title"], "description": b["description"]} for b in BRIEFS],
    )


def _handle_message(message: dict, background_tasks: BackgroundTasks) -> None:
    from_number = message.get("from", "")
    message_type = message.get("type")

    if message_type == "button":
        logger.info("view_briefs button tapped", extra={"from_number": from_number})
        _send_briefs_list(from_number)
        return

    if message_type == "interactive":
        list_reply = message.get("interactive", {}).get("list_reply")
        if list_reply:
            brief = _BRIEFS_BY_ID.get(list_reply.get("id", ""))
            logger.info(
                "brief selected",
                extra={"from_number": from_number, "brief_id": list_reply.get("id")},
            )
            answer = brief["answer"] if brief else "Sorry, I didn't recognize that selection."
            send_text_message(from_number, answer)
            return

    if message_type == "text":
        body = (message.get("text", {}).get("body") or "").strip()
        if not body:
            return

        # The WhatsApp "/" commands menu (see conversational_automation,
        # registered separately via the Graph API - not something set in
        # this codebase) is the closest thing WhatsApp has to an
        # always-accessible button: it's in the compose bar's "/" picker
        # regardless of how far back the original template message has
        # scrolled, unlike a message's own buttons which only live on
        # that one message. Tapping a registered command sends its text
        # back as an ordinary inbound text message, same as if the user
        # had typed it - so this is just string-matching that, not a
        # distinct message type.
        if body.lower() in ("/briefs", "briefs"):
            logger.info("briefs command used", extra={"from_number": from_number})
            _send_briefs_list(from_number)
            return

        logger.info("free-text query received", extra={"from_number": from_number, "body_preview": body[:80]})
        # Same ack-then-reply-async pattern as the Twilio webhook (see
        # answer_pipeline._answer_and_reply's docstring) - a real
        # graph+LLM answer routinely takes well past what Meta will wait
        # for a webhook response, so send a quick ack now and the real
        # answer as its own outbound message once it's ready.
        send_text_message(from_number, ACK_MESSAGE)
        background_tasks.add_task(_answer_and_reply, from_number, body, send_text_message)
        return

    logger.info("ignoring unhandled message type", extra={"from_number": from_number, "message_type": message_type})
