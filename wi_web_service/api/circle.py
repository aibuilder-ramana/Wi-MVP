"""/circle mockup's endpoints ("Circle Intelligence"): browse the real
expertise_* tables (wi_common.db.models.expertise) - the network graph
wi_super_root/expertise/ builds for the WhatsApp "people you might ask"
addendum - directly, plus a natural-language "ask" search using the same
resolve/retrieve/rerank technique that pipeline uses (see
wi_web_service/circle/ranking.py's module docstring). Every endpoint queries
an "effective" user_id (see circle/demo.py) rather than the signed-in
user's own id directly - almost always the same thing, except a demo-
flagged account, which shares the one demo template account's real data
instead of seeing its own empty network.
"""
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select

from wi_common.db.models import (
    ExpertiseClaim,
    ExpertisePerson,
    ExpertisePersonTopicScore,
    ExpertiseTopic,
    User,
)
from wi_common.db.session import db_manager
from wi_web_service.auth.session import CurrentUser
from wi_web_service.circle import search as circle_search
from wi_web_service.circle.constants import CIRCLE_META
from wi_web_service.circle.demo import resolve_circle_user_id
from wi_web_service.circle.ranking import rank_people_for_topic, rank_people_for_topics, resolve_topics_for_question
from wi_web_service.circle.serialize import ask_rows, build_overview, list_people, person_detail

router = APIRouter(prefix="/api/circle", tags=["circle"])
logger = logging.getLogger("wi_web_service")


@router.get("/overview", response_model=None)
async def get_overview(user: User = CurrentUser) -> dict[str, Any]:
    async with db_manager.session() as session:
        effective_user_id = await resolve_circle_user_id(session, user.id)
        return await build_overview(session, effective_user_id)


@router.get("/topic/{topic_id}/best", response_model=None)
async def get_topic_best(
    topic_id: str, limit: int = Query(3, ge=1, le=20), user: User = CurrentUser,
) -> dict[str, Any]:
    """Backs the "Best people to ask about X" strip shown once a topic is
    scoped from search - the same rank_people_for_topic/ask_rows the
    natural-language /ask endpoint uses, just for a topic already resolved
    by id instead of a free-text question, so the strip's ranking always
    matches what /ask itself would have said.
    """
    async with db_manager.session() as session:
        effective_user_id = await resolve_circle_user_id(session, user.id)
        result = await session.execute(
            select(ExpertiseTopic).where(
                ExpertiseTopic.id == topic_id, ExpertiseTopic.user_id == effective_user_id,
            )
        )
        topic = result.scalars().first()
        if topic is None:
            raise HTTPException(status_code=404, detail="Topic not found")
        ranked = await rank_people_for_topic(session, effective_user_id, topic_id)
        return {
            "topic_label": topic.label,
            "results": ask_rows(ranked, {topic_id: topic.label}, limit=limit),
        }


@router.get("/people")
async def get_people(  # noqa: PLR0913 - FastAPI route: each parameter is a query-string field
    user: User = CurrentUser,
    # Every query field has a type, a length or range, and where it is a
    # choice, the allowed values (CASA 5.1.1). Out of range is a 422.
    circle: str | None = Query(None, max_length=20),
    topic: str | None = Query(None, max_length=64),
    filter: str | None = Query(None, pattern="^(dormant|active|onwi)$"),
    q: str | None = Query(None, max_length=100),
    sort: str = Query("tie", pattern="^(tie|recent|expertise)$"),
    limit: int = Query(40, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100_000),
) -> dict[str, Any]:
    if circle and circle not in CIRCLE_META:
        raise HTTPException(status_code=400, detail=f"circle must be one of {list(CIRCLE_META)}")
    async with db_manager.session() as session:
        effective_user_id = await resolve_circle_user_id(session, user.id)
        return await list_people(
            session, effective_user_id, circle=circle, topic_id=topic, filter_key=filter,
            query=q, sort=sort, limit=min(limit, 100), offset=max(offset, 0),
        )


@router.get("/search", response_model=None)
async def search(q: str = Query("", max_length=100), user: User = CurrentUser) -> dict[str, Any]:
    async with db_manager.session() as session:
        effective_user_id = await resolve_circle_user_id(session, user.id)
        groups = await circle_search.search_suggestions(session, effective_user_id, q)
    return {"groups": groups}


class AskRequest(BaseModel):
    question: str


@router.post("/ask", response_model=None)
async def ask(body: AskRequest, user: User = CurrentUser) -> dict[str, Any]:
    """The natural-language path: LLM topic resolution (step02's technique)
    against this user's own topic catalog, then the same structured
    retrieve+rerank the WhatsApp pipeline uses - never the LLM for scoring
    or picking people. Falls back to plain alias/label matching when
    resolution finds nothing, so a typo or a very literal phrase still
    works instead of just coming back empty.
    """
    question = body.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="question is required")

    async with db_manager.session() as session:
        effective_user_id = await resolve_circle_user_id(session, user.id)
        resolved = await resolve_topics_for_question(session, effective_user_id, question)
        if not resolved:
            q_lower = question.lower()
            result = await session.execute(
                select(ExpertiseTopic).where(ExpertiseTopic.user_id == effective_user_id)
            )
            topics = list(result.scalars().all())
            resolved = [
                {"topic_id": t.id, "weight": 1.0}
                for t in topics
                if t.label.lower() in q_lower
                or any(alias.lower() in q_lower for alias in (t.aliases or []))
            ]

        if not resolved:
            return {"matched": False, "topics": [], "results": []}

        topic_weights = {r["topic_id"]: r["weight"] for r in resolved}
        result = await session.execute(
            select(ExpertiseTopic).where(ExpertiseTopic.id.in_(topic_weights.keys()))
        )
        topic_label_by_id = {t.id: t.label for t in result.scalars().all()}

        ranked = await rank_people_for_topics(session, effective_user_id, topic_weights)
        return {
            "matched": True,
            "topics": list(topic_label_by_id.values()),
            "results": ask_rows(ranked, topic_label_by_id),
        }


@router.get("/person/{person_id}", response_model=None)
async def get_person(person_id: str, user: User = CurrentUser) -> dict[str, Any]:
    async with db_manager.session() as session:
        effective_user_id = await resolve_circle_user_id(session, user.id)
        detail = await person_detail(session, effective_user_id, person_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Person not found")
    return detail


class SetCircleRequest(BaseModel):
    circle: str


@router.post("/person/{person_id}/circle", response_model=None)
async def set_circle(person_id: str, body: SetCircleRequest, user: User = CurrentUser) -> dict[str, Any] | None:
    if body.circle not in CIRCLE_META:
        raise HTTPException(status_code=400, detail=f"circle must be one of {list(CIRCLE_META)}")
    async with db_manager.session() as session:
        effective_user_id = await resolve_circle_user_id(session, user.id)
        person = await session.get(ExpertisePerson, person_id)
        if person is None or person.user_id != effective_user_id:
            raise HTTPException(status_code=404, detail="Person not found")
        person.circle_override = body.circle
        await session.flush()
        detail = await person_detail(session, effective_user_id, person_id)
    return detail


class DisputeRequest(BaseModel):
    disputed: bool


@router.post("/person/{person_id}/topic/{topic_id}/dispute", response_model=None)
async def dispute_topic(
    person_id: str, topic_id: str, body: DisputeRequest, user: User = CurrentUser,
) -> dict[str, Any] | None:
    """Flips ExpertiseClaim.status between "active" and "disputed" for
    every claim backing this person's rolled-up score on this topic - the
    precomputed score row itself is left untouched (see
    circle/ranking.py's score_is_disputed for how disputed claims get
    excluded from ranking/matching at read time instead).
    """
    async with db_manager.session() as session:
        effective_user_id = await resolve_circle_user_id(session, user.id)
        person = await session.get(ExpertisePerson, person_id)
        if person is None or person.user_id != effective_user_id:
            raise HTTPException(status_code=404, detail="Person not found")

        result = await session.execute(
            select(ExpertisePersonTopicScore).where(
                ExpertisePersonTopicScore.user_id == effective_user_id,
                ExpertisePersonTopicScore.person_id == person_id,
                ExpertisePersonTopicScore.topic_id == topic_id,
            )
        )
        score = result.scalars().first()
        if score is None:
            raise HTTPException(status_code=404, detail="No score for this person/topic")

        claim_ids = score.claim_ids or []
        claims = await session.execute(select(ExpertiseClaim).where(ExpertiseClaim.id.in_(claim_ids)))
        for claim in claims.scalars().all():
            claim.status = "disputed" if body.disputed else "active"
        await session.flush()
        detail = await person_detail(session, effective_user_id, person_id)
    return detail
