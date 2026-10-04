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
import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import List, Tuple
from urllib.parse import quote

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from twilio.request_validator import RequestValidator
from twilio.twiml.messaging_response import MessagingResponse

from wi_data_access.graphiti import get_graph_service
from wi_data_access.models import QueryEvent
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.endpoint_logging import install_endpoint_logging
from wi_data_access.utils.logging import configure_logging

from .config import get_settings
from .expertise import get_recommendation_addendum
from .expertise.demo_mock import get_mock_answer, get_mock_recommendation_addendum, is_demo_user
from .meta_whatsapp_webhook import router as meta_whatsapp_router
from .query import answer_query, get_user_by_phone, not_linked_message
from .sms_sender import send_sms_message
from .whatsapp_sender import send_whatsapp_message

configure_logging("wi-super-root")
logger = logging.getLogger("wi_super_root")

SOMETHING_WENT_WRONG = "Sorry, something went wrong on my end while looking that up. Please try again in a moment."
ACK_MESSAGE = "On it — give me a moment and I'll message you back with the answer."
DEMO_NOT_FOUND_MESSAGE = "I don't have anything on that. Try asking about an upcoming flight, a bill, a meeting, or an appointment."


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


async def _record_query_event(
    from_number: str, body: str, status: str, duration_ms: int, error_message: str | None,
    user_id=None,
) -> None:
    """Feeds the internal monitoring dashboard (wi_web_service/internal/) -
    the only place a WhatsApp question's outcome and timing get recorded
    anywhere. A failure here is logged, never allowed to block the reply
    itself (see the caller's try/except).
    """
    try:
        async with db_manager.session() as session:
            session.add(QueryEvent(
                user_id=user_id,
                phone_number=from_number,
                question_preview=body[:200],
                status=status,
                duration_ms=duration_ms,
                error_message=error_message[:2000] if error_message else None,
            ))
    except Exception:
        logger.error("failed to record query_event", exc_info=True)


# Every synthetic ExpertisePerson recommended in a "people" addendum
# shares this one placeholder number rather than its own fake
# ExpertisePerson.phone value (those are already +1555... strings, not
# real numbers - see wi_web_service/circle/serialize.py's _on_wi_ids
# docstring) - the 555 prefix is NANPA-reserved and never assigned to a
# real subscriber, matching that same existing synthetic-phone
# convention. Since it isn't a real WhatsApp account, tapping a link
# opens a chat but the "person" can't actually reply - a real number is
# only needed here if that matters for a given demo.
_DEMO_CONTACT_NUMBER = "15559119055"


def _attach_contact_links(addendum: str, names: List[str], question: str) -> str:
    """Inserts a wa.me link right next to each recommended person's name,
    using the exact name strings from ctx.finalists rather than parsing
    them back out of the LLM's own prose. Direct wa.me/<number>?text=...
    link, not a short redirect through our own domain - a short link and
    a personalized message can't coexist without an extra hop (WhatsApp
    always renders a link's own URL as its visible text), and a hop
    through my.getwi.app before landing on WhatsApp was explicitly
    rejected in favor of one direct link, longer or not.
    """
    for name in names:
        if name not in addendum:
            continue
        prefill = f"Hi {name}, Wi mentioned you might be able to help with: {question}"
        link = f"https://wa.me/{_DEMO_CONTACT_NUMBER}?text={quote(prefill)}"
        addendum = addendum.replace(name, f"{name} ({link})", 1)
    return addendum


async def _safe_recommendation_addendum(user_id, body: str) -> Tuple[str, str, list]:
    """Wraps get_recommendation_addendum so a bug in the (separate, newer)
    recommendation pipeline can never break the main answer - the two
    pipelines run in parallel via asyncio.gather below, and this is what
    keeps a failure on this side from propagating into that gather and
    taking the real answer down with it.

    Returns (text, kind, names) - kind is "people" or "external_fallback"
    (see expertise/context.py's addendum_kind), "" when text is "" - so the
    caller (_answer_and_reply) can word a real network match differently
    from a suggested outside platform, instead of calling both "people who
    might help." names is the exact finalist names behind a "people"
    addendum, letting the caller attach a contact link per person without
    re-parsing the LLM's prose - always [] for the improvised roster-mock
    path below, which has no structured finalist list to draw names from.

    A demo account (see config.DemoConfig) gets its people-recommendation
    from expertise_template_user_id when that's configured - the real
    classify/resolve/retrieve/rerank pipeline (expertise/steps), run
    against the one account that actually has a real Expertise* dataset,
    shared read-only across every demo-flagged account the same way
    wi_web_service/circle/demo.py shares it for Circle Intelligence.
    Deliberately independent of recommendation_mode/"improvised": the main
    answer can be an LLM mock while "who to ask" still reflects the real
    network, never a weaker fake roster just because the main answer is
    simulated. Falls back to the older roster-mock/persisted-mode behavior
    only when no template account is configured. A real, non-demo account
    is completely unaffected either way.
    """
    try:
        demo_config = get_settings().demo
        if await is_demo_user(user_id):
            if demo_config.expertise_template_user_id:
                return await get_recommendation_addendum(
                    uuid.UUID(demo_config.expertise_template_user_id), body,
                )
            if demo_config.recommendation_mode == "improvised" and demo_config.roster_user_id:
                # Single LLM call, no structured kind tag (see
                # DEMO_MOCK_RECOMMENDATION_SYSTEM_PROMPT rules 3 vs 4) -
                # defaults to "people" since that's the common case for
                # this roster-mode path, unused while expertise_template_user_id
                # is set (today's production config).
                text = await get_mock_recommendation_addendum(
                    body, uuid.UUID(demo_config.roster_user_id), demo_config.cache_similarity_threshold,
                )
                return text, ("people" if text else ""), []
            if demo_config.recommendation_mode == "persisted":
                return await get_recommendation_addendum(user_id, body)
            return "", "", []
        return await get_recommendation_addendum(user_id, body)
    except Exception:
        logger.error("recommendation pipeline failed", exc_info=True, extra={"body_preview": body[:80]})
        return "", "", []


async def _answer_or_mock(user_id, body: str) -> Tuple[str, bool]:
    """Chooses the MAIN answer's own source, mirroring the same demo/real
    branch _safe_recommendation_addendum applies to the separate
    recommendation addendum - see that function's docstring for the three
    modes. "improvised" here means the answer never reads this account's
    graph at all, only expertise/demo_mock.py's small fixed fact set - a
    genuine miss (get_mock_answer returns None) still needs a real reply
    sent back, unlike an addendum which can just be omitted, so this falls
    back to an honest "I don't have that" instead of silence.

    Returns (answer, used_improvised_mock) - the second lets
    _answer_and_reply drop a same-turn external-fallback suggestion (see
    below), since the improvised mock already claims to fully answer a
    find-a-service question with invented specific options (per
    DEMO_MOCK_ANSWER_SYSTEM_PROMPT rule 1) - suggesting an outside platform
    right after that contradicts an answer that already named someone. A
    real network match doesn't have this problem, since it's genuinely new
    information the mock couldn't have had.
    """
    demo_config = get_settings().demo
    if demo_config.recommendation_mode == "improvised" and await is_demo_user(user_id):
        mock_answer = await get_mock_answer(body, demo_config.cache_similarity_threshold)
        return (mock_answer if mock_answer is not None else DEMO_NOT_FOUND_MESSAGE), True
    return await answer_query(user_id, body), False


async def _answer_and_reply(from_number: str, body: str, send_fn) -> None:
    """Runs after the webhook has already returned to Twilio - a real
    graph+LLM answer (the LLM call goes through a relay to a paired
    desktop's local model) routinely takes well past Twilio's synchronous
    webhook window (observed: 30s-2min+ for a single answer, against a
    window commonly cited around 15s), so the only way to reliably deliver
    an answer at all is to ack the webhook immediately and send the real
    reply as its own outbound message once it's ready.

    send_fn is send_whatsapp_message or send_sms_message - the answer
    pipeline itself (lookup, the two gathered pipelines, the addendum
    wording) is identical either way; only the outbound delivery differs,
    so the webhook that received the inbound message picks which one to
    pass in rather than this function knowing about channels at all.
    """
    start = time.monotonic()
    user_id = None
    status = "SUCCESS"
    error_message = None
    try:
        user = await get_user_by_phone(from_number)
        if user is None:
            status = "NOT_LINKED"
            answer = not_linked_message()
        else:
            user_id = user.id
            # Two fully separate pipelines, run together: the existing
            # answer pipeline, and the newer people-recommendation one -
            # see expertise/__init__.py. The recommendation side is
            # wrapped so it can never affect the main answer, even on
            # its own failure.
            (answer, used_mock), (addendum, addendum_kind, addendum_names) = await asyncio.gather(
                _answer_or_mock(user.id, body),
                _safe_recommendation_addendum(user.id, body),
            )
            if used_mock and addendum_kind == "external_fallback":
                # The improvised mock already claims to fully answer a
                # find-a-service question with invented specific options
                # (see _answer_or_mock) - suggesting an outside platform
                # right after that contradicts it, and has nothing left to
                # usefully add once the mock has already "found" something.
                # A real network match doesn't have this problem.
                addendum = ""
            if addendum:
                if addendum_kind == "people":
                    # A bare "\n\n" join reads as two separately-generated
                    # messages stapled together - a bold section header
                    # reliably signals "this next part is different
                    # content," turning it into one cohesive answer.
                    addendum = _attach_contact_links(addendum, addendum_names, body)
                    answer = f"{answer}\n\n*People who might help:*\n{addendum}"
                else:
                    # An external-fallback suggestion isn't "people who
                    # might help" - it reads as a natural part of the main
                    # answer instead, no header needed.
                    answer = f"{answer}\n\n{addendum}"
    except Exception as error:
        status = "FAILED"
        error_message = f"{type(error).__name__}: {error}"
        logger.error(
            "whatsapp query failed", exc_info=True,
            extra={"from_number": from_number, "body_preview": body[:80]},
        )
        answer = SOMETHING_WENT_WRONG

    duration_ms = int((time.monotonic() - start) * 1000)
    await _record_query_event(from_number, body, status, duration_ms, error_message, user_id)
    await asyncio.to_thread(send_fn, from_number, answer)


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
