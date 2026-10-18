"""The simple, non-agent WhatsApp demo pipeline - deliberately NOT the
LangGraph agent in wi_super_root/agent/. Same deterministic flow this
whole project ran on before the agent existed: look up the user, answer
via wi_answer_query's answer_query, and (if warranted) gather in a
people recommendation from wi_people_recommendation's Circle + Social.

Adapted from wi_super_root's original answer_pipeline.py (recovered from
git history, 2026-10, when wi_super_root became agent-only) - trimmed of
the recommendation-carousel-specific plumbing (send_carousel_fn/
send_social_carousel_fn/contact-link injection) for a plain-text demo;
the core two-pipeline-gather logic is otherwise unchanged.
"""
import asyncio
import json
import logging
import time
import uuid
from typing import List, Tuple

from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import QueryEvent
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.demo import has_connected_google
from wi_answer_query import answer_query, get_user_by_phone, google_not_connected_message, not_linked_message
from wi_people_recommendation.circle import get_recommendation_addendum
from wi_people_recommendation.circle.llm import complete
from wi_people_recommendation.social import _safe_social_addendum

from .config import get_settings

logger = logging.getLogger("wi_demo")

SOMETHING_WENT_WRONG = "Sorry, something went wrong on my end while looking that up. Please try again in a moment."
ACK_MESSAGE = "On it — give me a moment and I'll message you back with the answer."

_SHOULD_RECOMMEND_SYSTEM_PROMPT = """A personal assistant is deciding whether a question would benefit from recommending specific people - either from the user's own network, or new people outside it - rather than just answering the question directly.

Default to YES for any real-world need, decision, or problem - a service, a provider, a purchase, a place to go, a life situation to plan or decide on, a skill/technical problem. Judge by the underlying need, never by the phrasing.

Reply NO only in two cases: (1) the question is purely a lookup of the user's own private data - an email, a bill, an account balance, a specific past transaction, or something already on their calendar - with no one to recommend for it, or (2) it's small talk or trivia with no real-world need behind it at all.

A bare role or place name usually means the user wants to FIND one - YES. That same role paired with an appointment/meeting/booking/schedule word usually means they're checking something already scheduled, not searching for a provider - NO, unless the question also explicitly asks to find/need/look for one.

Reply NO regardless of fit when the question involves: security/credentials specifics (passwords, account access, 2FA, PINs), medical/legal/financial specifics tied to the user's own situation, or an urgent/emergency situation (a safety risk, a crisis, something needing action "right now") - recommending a person is never the right response to these, even when a real-world need is genuinely present.

Your reason must name the actual word(s) in THIS question that drove your decision and state which general rule above applied - never a vague restatement like "this is a lookup" with no words quoted.

Reply with a JSON object: {"decision": "YES" or "NO", "reason": "..."}. Nothing else.
"""

_SHOULD_RECOMMEND_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "should_recommend_people",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "decision": {"type": "string", "enum": ["YES", "NO"]},
                "reason": {"type": "string"},
            },
            "required": ["decision", "reason"],
            "additionalProperties": False,
        },
    },
}


async def _should_recommend_people(body: str) -> bool:
    """Returns False on any failure - a people-recommendation is a
    nice-to-have addition to the main answer, never worth risking a
    broken reply over."""
    try:
        result = await complete(_SHOULD_RECOMMEND_SYSTEM_PROMPT, body, 150, response_format=_SHOULD_RECOMMEND_RESPONSE_FORMAT)
        return json.loads(result)["decision"] == "YES"
    except Exception:
        logger.error("should-recommend-people check failed", exc_info=True, extra={"body_preview": body[:80]})
        return False


async def _safe_recommendation_addendum(user_id, body: str) -> Tuple[str, str, list, list]:
    """Wraps get_recommendation_addendum so a bug there can never break
    the main answer."""
    try:
        if not get_data_access_settings().feature_flags.circle_recommendations_enabled:
            return "", "", [], []
        return await get_recommendation_addendum(user_id, body)
    except Exception:
        logger.error("recommendation pipeline failed", exc_info=True, extra={"body_preview": body[:80]})
        return "", "", [], []


async def _safe_social_addendum_wrapped(body: str) -> Tuple[object, list]:
    try:
        if not get_data_access_settings().feature_flags.social_recommendations_enabled:
            return None, []
        return await _safe_social_addendum(body)
    except Exception:
        logger.error("social recommendation pipeline failed", exc_info=True, extra={"body_preview": body[:80]})
        return None, []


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


async def compute_answer(user_id: uuid.UUID, body: str) -> str:
    """The answer-computation core of the demo flow: answer_query +
    should-recommend gathered together -> if warranted, Circle + Social
    gathered together -> merge any recommendation text plainly into the
    answer. No lookup, no Google-connected check, no send/logging - those
    are the caller's job (see _answer_and_reply below for wi_demo's own
    standalone webhook path, and wi_super_root/agent/pipeline.py's
    _answer_via_agent for the early-branch call that routes a demo user's
    WhatsApp message here instead of into the agent loop).

    expertise_template_user_id substitution happens here, not inside
    answer_query - wi_answer_query itself has no demo-specific logic at
    all; every demo decision (whether to come here instead of the agent,
    and which account's data to actually read) is this package's job.
    Only the answer_query call is substituted - the recommendation
    addenda below still use the real user_id, same as before this moved.
    """
    template_user_id = get_settings().demo.expertise_template_user_id
    answer_user_id = uuid.UUID(template_user_id) if template_user_id else user_id
    answer, should_recommend = await asyncio.gather(
        answer_query(answer_user_id, body),
        _should_recommend_people(body),
    )
    if should_recommend:
        (addendum, _kind, _names, _finalists), (category, candidates) = await asyncio.gather(
            _safe_recommendation_addendum(user_id, body),
            _safe_social_addendum_wrapped(body),
        )
    else:
        addendum, category, candidates = "", None, []

    if addendum:
        answer = f"{answer}\n\n*People who might help:*\n{addendum}"
    if category and candidates:
        lines = [f"- {c['name']} ({c['category']}, {c['location_label']}): {c['bio']}" for c in candidates]
        answer = f"{answer}\n\n*Outside your network, for {category}:*\n" + "\n".join(lines)
    return answer


async def _answer_and_reply(from_number: str, body: str, send_fn) -> None:
    """The simple demo flow: lookup -> compute_answer -> reply. No
    carousels, no confirmation-tracking, no agent - just the
    deterministic pipeline.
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
            answer = await compute_answer(user.id, body)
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
