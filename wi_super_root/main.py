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

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from twilio.request_validator import RequestValidator
from twilio.twiml.messaging_response import MessagingResponse

from wi_data_access.graphiti import get_graph_service
from wi_data_access.utils.database import db_manager

from .config import get_settings
from .query import answer_query, get_user_by_phone, not_linked_message

logging.basicConfig(level=logging.INFO)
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


@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "wi-super-root"}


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
async def whatsapp_webhook(request: Request):
    """Twilio calls this on every inbound WhatsApp message. Replies inline
    via TwiML in this same response - no outbound Twilio API call, no
    background task, since a graph search is fast enough to answer
    synchronously within Twilio's webhook timeout.
    """
    form = dict(await request.form())
    await _verify_twilio_signature(request, form)

    from_number = form.get("From", "").removeprefix("whatsapp:")
    body = (form.get("Body") or "").strip()
    logger.info("whatsapp message from=%s body=%r", from_number, body[:80])

    reply = MessagingResponse()

    if not from_number or not body:
        reply.message("Send a question and I'll look it up.")
        return Response(content=str(reply), media_type="application/xml")

    user = await get_user_by_phone(from_number)
    if user is None:
        reply.message(not_linked_message())
        return Response(content=str(reply), media_type="application/xml")

    answer = await answer_query(user.id, body)
    reply.message(answer)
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
