"""Wi Super Root - the WhatsApp query endpoint.

Deliberately not the LangGraph agent yet, per explicit direction: this is
just "receive a WhatsApp message, authenticate who sent it, fetch from the
knowledge graph, reply" - no reasoning step, no on-demand sync trigger.
Both of those are designed (see memory: sync_cadence_design) for when the
actual agent gets built here later.

Twilio webhook mechanics (signature verification, TwiML reply construction,
parsing the inbound form) are adapted from the prior WhatsApp bot
prototype at ~/Desktop/rag-kg/whatsapp_bot/app/services/twilio.py - the
query/answer logic there was a separate mock KG+RAG demo unrelated to our
real GraphService, so only the Twilio plumbing carried over.
"""
import logging
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from twilio.request_validator import RequestValidator
from twilio.twiml.messaging_response import MessagingResponse

from wi_data_access.graphiti import get_graph_service
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.endpoint_logging import install_endpoint_logging
from wi_data_access.utils.logging import configure_logging

from .answer_pipeline import ACK_MESSAGE, _answer_and_reply
from .avatars import router as avatars_router
from .config import get_settings
from .meta_whatsapp_webhook import router as meta_whatsapp_router
from .sms_sender import send_sms_message
from .whatsapp_sender import send_whatsapp_message

configure_logging("wi-super-root")
logger = logging.getLogger("wi_super_root")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await get_graph_service().initialize()
    yield
    await get_graph_service().close()
    await db_manager.close()


app = FastAPI(
    title="Wi Super Root",
    description="WhatsApp query endpoint - fetch-only, no agent yet",
    version="0.1.0",
    lifespan=lifespan,
)

install_endpoint_logging(app, "wi-super-root")
app.include_router(meta_whatsapp_router)
app.include_router(avatars_router)


@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "wi-super-root"}


@app.exception_handler(Exception)
async def log_unhandled_exception(request: Request, exc: Exception):
    logger.error(
        "unhandled exception", exc_info=exc,
        extra={"path": request.url.path, "method": request.method},
    )
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


def _request_url(request: Request) -> str:
    """The exact URL Twilio signed - respects a reverse proxy's forwarded
    scheme/host (Railway, ngrok) rather than what FastAPI sees internally,
    since a mismatch there is the most common cause of a "valid" webhook
    failing signature verification.
    """
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("x-forwarded-host", request.url.netloc)
    return f"{scheme}://{host}{request.url.path}"


async def _verify_twilio_signature(request: Request, form: dict) -> None:
    settings = get_settings().twilio
    if not settings.validate_signatures:
        return
    if not settings.auth_token:
        raise HTTPException(status_code=500, detail="TWILIO_AUTH_TOKEN is not configured")

    signature = request.headers.get("x-twilio-signature", "")
    validator = RequestValidator(settings.auth_token)
    if not validator.validate(_request_url(request), form, signature):
        raise HTTPException(status_code=403, detail="Invalid Twilio signature")


@app.post("/webhooks/whatsapp")
async def whatsapp_webhook(request: Request, background_tasks: BackgroundTasks):
    """Twilio calls this on every inbound WhatsApp message. Acks
    immediately via TwiML so Twilio doesn't time out and drop the reply,
    then answers the actual question in the background and sends it as a
    separate outbound message via Twilio's REST API (see _answer_and_reply
    and whatsapp_sender.py) - requires TWILIO_ACCOUNT_SID/FROM_NUMBER to be
    set, not just TWILIO_AUTH_TOKEN (that alone only covers verifying
    inbound signatures, see config.py's TwilioConfig).
    """
    form = dict(await request.form())
    await _verify_twilio_signature(request, form)

    from_number = form.get("From", "").removeprefix("whatsapp:")
    body = (form.get("Body") or "").strip()
    logger.info(
        "whatsapp message received",
        extra={"from_number": from_number, "body_preview": body[:80]},
    )

    reply = MessagingResponse()

    if not from_number or not body:
        reply.message("Send a question and I'll look it up.")
        return Response(content=str(reply), media_type="application/xml")

    background_tasks.add_task(_answer_and_reply, from_number, body, send_whatsapp_message)
    reply.message(ACK_MESSAGE)
    return Response(content=str(reply), media_type="application/xml")


@app.post("/webhooks/sms")
async def sms_webhook(request: Request, background_tasks: BackgroundTasks):
    """Plain-SMS counterpart to whatsapp_webhook above - same Twilio form
    shape, same signature verification, same ack-then-reply-async pattern,
    just a bare From number (no "whatsapp:" prefix to strip) and
    send_sms_message instead of send_whatsapp_message at delivery time.
    Requires TWILIO_SMS_FROM_NUMBER to be set to a real SMS-capable Twilio
    number (see config.py's TwilioConfig.sms_from_number) - the WhatsApp
    sandbox number in TWILIO_FROM_NUMBER cannot send plain SMS.
    """
    form = dict(await request.form())
    await _verify_twilio_signature(request, form)

    from_number = form.get("From", "").removeprefix("whatsapp:")
    body = (form.get("Body") or "").strip()
    logger.info(
        "sms message received",
        extra={"from_number": from_number, "body_preview": body[:80]},
    )

    reply = MessagingResponse()

    if not from_number or not body:
        reply.message("Send a question and I'll look it up.")
        return Response(content=str(reply), media_type="application/xml")

    background_tasks.add_task(_answer_and_reply, from_number, body, send_sms_message)
    reply.message(ACK_MESSAGE)
    return Response(content=str(reply), media_type="application/xml")


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "wi_super_root.main:app",
        host=settings.app.host,
        port=settings.app.port,
        reload=settings.app.env == "development",
    )
