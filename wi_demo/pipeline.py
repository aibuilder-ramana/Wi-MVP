"""The simple, non-agent WhatsApp demo pipeline - deliberately NOT the
LangGraph agent in wi_super_root/agent/. Same deterministic flow this
whole project ran on before the agent existed: look up the user, answer
via this package's own answer/ (a fully independent copy of the RAG
pipeline, not imported from wi_answer_query - see answer/__init__.py's
docstring), and (if warranted) gather in a people recommendation from
this package's own circle/ and social.py (also moved in-house, 2026-10 -
wi_people_recommendation was deleted; the real agent has no
recommend_people tool anymore rather than pointing it at this synthetic
data). Everything demo-related now lives under this one package.

compute_answer() and compute_recommendation() below are each one piece
of the final reply - wi_super_root/agent/pipeline.py's early demo
branch calls both directly and does its own gather+merge, rather than
going through a single wi_demo entry point that already has everything
baked in. _answer_and_reply below (wi_demo's own standalone webhook
path, not routed through wi_super_root at all) does the same
gather+merge itself, independently. Both callers rely on
RecommendationResult (recommendation.py) being a predefined, fixed
shape - circle.py/social.py's internals can be rewritten freely without
either caller ever needing to change.
"""
import asyncio
import logging
import time
import uuid
from typing import List

from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import QueryEvent
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.demo import has_connected_google

from .answer import answer_query, get_user_by_phone, google_not_connected_message, not_linked_message
from .circle import get_recommendation_result
from .config import get_settings
from .recommendation import RecommendationResult
from .social import get_social_result

logger = logging.getLogger("wi_demo")

SOMETHING_WENT_WRONG = "Sorry, something went wrong on my end while looking that up. Please try again in a moment."
ACK_MESSAGE = "On it — give me a moment and I'll message you back with the answer."


async def compute_answer(user_id: uuid.UUID, body: str) -> str:
    """The RAG answer, on its own - no recommendation merging. See this
    module's docstring for why that's a separate function.

    expertise_template_user_id substitution happens here: which
    account's data to actually read is this package's job, not
    answer/'s - answer/'s PIPELINE has no demo-specific logic at all.
    """
    template_user_id = get_settings().demo.expertise_template_user_id
    answer_user_id = uuid.UUID(template_user_id) if template_user_id else user_id
    return await answer_query(answer_user_id, body)


async def compute_recommendation(user_id: uuid.UUID, body: str) -> List[RecommendationResult]:
    """Circle + Social gathered together, each wrapped so a bug in
    either can never break the main answer. Returns a list (0-2 entries,
    one per source that actually produced something) rather than a
    single merged result, kept deliberately as two separate
    RecommendationResults, not one merged - a carousel-aware caller
    (wi_super_root/agent/meta_webhook.py) needs each source's raw
    finalists/candidates kept apart to build a separate carousel per
    source; merging them into one addendum string the way this used to
    would have thrown that data away. Both self-gate on relevance
    internally (ClassifyRelevance, classify_social_query) - no separate
    "should we recommend at all" check needed here.
    """
    circle_result, social_result = await asyncio.gather(
        _safe_circle_result(user_id, body),
        _safe_social_result(body),
    )
    return [r for r in (circle_result, social_result) if r.addendum]


async def _safe_circle_result(user_id: uuid.UUID, body: str) -> RecommendationResult:
    try:
        if not get_data_access_settings().feature_flags.circle_recommendations_enabled:
            return RecommendationResult()
        return await get_recommendation_result(user_id, body)
    except Exception:
        logger.error("circle recommendation failed", exc_info=True, extra={"body_preview": body[:80]})
        return RecommendationResult()


async def _safe_social_result(body: str) -> RecommendationResult:
    try:
        if not get_data_access_settings().feature_flags.social_recommendations_enabled:
            return RecommendationResult()
        return await get_social_result(body)
    except Exception:
        logger.error("social recommendation failed", exc_info=True, extra={"body_preview": body[:80]})
        return RecommendationResult()


def merge_answer_and_recommendation(answer: str, recommendations: List[RecommendationResult]) -> str:
    """Appends every recommendation's addendum onto an already-computed
    answer, plainly (no carousel) - this is wi_demo's own standalone
    flow's merge (see _answer_and_reply below); wi_super_root's
    orchestration does its own carousel-vs-text split instead of calling
    this, since it can render some of these as carousels rather than text.
    """
    parts = [answer] + [r.addendum for r in recommendations if r.addendum]
    return "\n\n".join(parts)


_MAX_ANSWER_CHUNKS = 3
_CHUNK_SEND_DELAY_SECONDS = 1.0


def _split_into_chunks(text: str, max_chunks: int) -> List[str]:
    paragraphs = [p for p in text.split("\n\n") if p.strip()]
    if not paragraphs:
        return [text] if text else []
    while len(paragraphs) > max_chunks:
        paragraphs[-2] = paragraphs[-2] + "\n\n" + paragraphs[-1]
        paragraphs.pop()
    return paragraphs


async def _send_chunked(send_fn, from_number: str, text: str) -> None:
    if not get_data_access_settings().feature_flags.chunked_delivery_enabled:
        await asyncio.to_thread(send_fn, from_number, text)
        return
    for chunk in _split_into_chunks(text, _MAX_ANSWER_CHUNKS):
        await asyncio.to_thread(send_fn, from_number, chunk)
        await asyncio.sleep(_CHUNK_SEND_DELAY_SECONDS)


async def _record_query_event(
    from_number: str, body: str, status: str, duration_ms: int, error_message: str | None,
    user_id=None,
) -> None:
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


async def _answer_and_reply(from_number: str, body: str, send_fn) -> None:
    """The simple demo flow: lookup -> compute_answer + compute_recommendation
    gathered together -> merge -> reply. No carousels, no confirmation-
    tracking, no agent - just the deterministic pipeline. This is
    wi_demo's own standalone webhook path (see server.py), not routed
    through wi_super_root - that path does its own, separate
    gather+merge in agent/pipeline.py.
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
        elif not await has_connected_google(user.id):
            user_id = user.id
            status = "GOOGLE_NOT_CONNECTED"
            answer = google_not_connected_message()
        else:
            user_id = user.id
            answer, recommendations = await asyncio.gather(
                compute_answer(user.id, body),
                compute_recommendation(user.id, body),
            )
            answer = merge_answer_and_recommendation(answer, recommendations)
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
    await _send_chunked(send_fn, from_number, answer)
