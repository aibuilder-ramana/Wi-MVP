"""Direct Meta Graph API webhook - the "View Briefs" interactive flow.

template tap (type="button") -> send_list_message (5 brief categories)
list item tap (interactive.list_reply) -> that brief's underlying question
    is run through the exact same ack-then-reply-async answer_pipeline a
    typed free-text message gets (see _handle_message's "text" branch) -
    picking a brief IS asking its question, not a separate canned-answer
    path, so there's only one answer pipeline in this file, not two.

Entirely separate from the Twilio pipeline in main.py - see config.py's
MetaWhatsAppConfig docstring.
"""
import hashlib
import hmac
import logging
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import PlainTextResponse

from .answer_pipeline import ACK_MESSAGE, _DEMO_CONTACT_NUMBER, _answer_and_reply
from .config import get_settings
from .meta_whatsapp_sender import send_carousel_message, send_list_message, send_text_message

logger = logging.getLogger("wi_super_root.meta_whatsapp_webhook")

router = APIRouter()

BRIEFS = [
    {
        "id": "brief_day_ahead",
        "title": "Day Ahead Brief",
        "description": "What's on your schedule today",
        "question": "What's on my schedule for today?",
    },
    {
        "id": "brief_travel",
        "title": "Travel Brief",
        "description": "Upcoming trips and flights",
        "question": "What upcoming trips or flights do I have?",
    },
    {
        "id": "brief_finance",
        "title": "Finance Brief",
        "description": "Bills and financial updates",
        "question": "What bills or financial updates do I have?",
    },
    {
        "id": "brief_meetings",
        "title": "Meetings Brief",
        "description": "Upcoming meetings and appointments",
        "question": "What meetings or appointments do I have coming up?",
    },
    {
        "id": "brief_network",
        "title": "Network Brief",
        "description": "People to follow up with",
        "question": "Who should I be following up with or reaching out to?",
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


def _send_recommendation_carousel(from_number: str, finalists: list, question: str) -> None:
    """send_carousel_fn for _answer_and_reply - turns a "people" addendum's
    raw ctx.finalists (see expertise/__init__.py) into one native
    swipeable WhatsApp card per person, instead of the plain wa.me-link
    text block Twilio/SMS still get (see answer_pipeline.py's
    _answer_and_reply, which only takes this path when there are >=2
    finalists - the Carousel API itself requires a minimum of 2 cards).
    """
    base_url = get_settings().app.public_base_url
    if not base_url:
        logger.warning(
            "PUBLIC_BASE_URL not configured - skipping recommendation carousel",
            extra={"from_number": from_number},
        )
        return

    cards = []
    for finalist in finalists[:10]:
        person = finalist["person"]
        # The same grounded, evidence-based reason ctx.addendum's text is
        # built from (see expertise/__init__.py's docstring and
        # step07_write_recommendation.py) - not re-derived from
        # relationship/location, which would be a weaker, genuinely
        # different "why" than what the LLM actually found in their
        # evidence. Falls back to a plain relationship/location line only
        # if a reason genuinely wasn't produced for this person.
        reason = finalist.get("reason", "")
        if not reason:
            relationship_type = (person.relationship or {}).get("type", "").replace("_", " ")
            city = (person.location or {}).get("city", "")
            reason = " · ".join(bit for bit in (relationship_type, city) if bit)
        # 160-char hard API limit on card body text - the prompt already
        # asks for well under this, but a card can't be dropped from the
        # carousel just because one reason ran long, so truncate instead
        # of failing the whole send.
        body_text = f"*{person.name}*" + (f"\n{reason}" if reason else "")
        if len(body_text) > 160:
            body_text = body_text[:157] + "..."

        prefill = f"Hi {person.name}, Wi mentioned you might be able to help with: {question}"
        cards.append({
            "image_url": f"{base_url}/avatars/{quote(person.name)}",
            "body_text": body_text,
            "button_text": "Message",
            "button_url": f"https://wa.me/{_DEMO_CONTACT_NUMBER}?text={quote(prefill)}",
        })

    send_carousel_message(
        to_number=from_number,
        body_text="Here are a few people who might be able to help:",
        cards=cards,
    )


def _ask(from_number: str, question: str, background_tasks: BackgroundTasks) -> None:
    """Routes a question - whether typed free-text or the question behind
    a tapped brief - through the real answer pipeline. Same ack-then-
    reply-async pattern as the Twilio webhook (see
    answer_pipeline._answer_and_reply's docstring): a real graph+LLM
    answer routinely takes well past what Meta will wait for a webhook
    response, so this sends a quick ack now and the real answer as its
    own outbound message once it's ready.
    """
    send_text_message(from_number, ACK_MESSAGE)
    background_tasks.add_task(
        _answer_and_reply, from_number, question, send_text_message, _send_recommendation_carousel,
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
            brief_id = list_reply.get("id", "")
            brief = _BRIEFS_BY_ID.get(brief_id)
            logger.info("brief selected", extra={"from_number": from_number, "brief_id": brief_id})
            if brief is None:
                send_text_message(from_number, "Sorry, I didn't recognize that selection.")
                return
            # Picking a brief IS asking its question - same pipeline a
            # typed question gets, not a separate canned-answer path.
            _ask(from_number, brief["question"], background_tasks)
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
        _ask(from_number, body, background_tasks)
        return

    logger.info("ignoring unhandled message type", extra={"from_number": from_number, "message_type": message_type})
