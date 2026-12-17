"""The structured retrieval + reranking half of
github.com/aibuilder-ramana/Wi-Expertise-Gen's design doc, reused here for
Circle Intelligence's topic-scoped browsing AND its natural-language "ask"
search - the same technique wi_super_root/expertise/steps/step02-04 already
use for the WhatsApp "people you might ask" addendum. Never the LLM for
scoring/choosing candidates, only for resolving ambiguous topic wording
against this user's own topic catalog (step02's job) - retrieval and
ranking below are plain SQL + arithmetic, per the doc's explicit stance.
"""
import logging
import uuid
from typing import TypedDict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from llm_gateway.usage import Feature, LLMUsage
from wi_common.db.models import (
    ExpertiseClaim,
    ExpertisePerson,
    ExpertisePersonTopicScore,
    ExpertiseTopic,
)
from wi_web_service.circle.constants import (
    CANDIDATE_LIMIT,
    MIN_CONFIDENCE,
    MULTI_TOPIC_BONUS,
    MULTI_TOPIC_BONUS_CAP,
    W_CONFIDENCE,
    W_EXPERTISE_SCORE,
    W_REACHABILITY,
    W_RECENCY,
    W_RELATIONSHIP_STRENGTH,
    W_SOURCE_DIVERSITY,
    W_TOPIC_RELEVANCE,
)
from wi_web_service.circle.llm import complete
from wi_web_service.circle.prompts import TOPIC_RESOLUTION_SYSTEM_PROMPT

logger = logging.getLogger("wi_web_service.circle.ranking")


class ResolvedTopic(TypedDict):
    topic_id: str
    weight: float  # 0.0-1.0


# One topic score a person matched on, with that topic's relevance weight.
MatchedScore = tuple[ExpertisePersonTopicScore, float]


class _PersonMatches(TypedDict):
    person: ExpertisePerson
    matched_scores: list[MatchedScore]


class RankedPerson(TypedDict):
    """One rank_people_for_topics result (ask_rows formats these)."""

    person: ExpertisePerson
    overall_score: float
    best_score: ExpertisePersonTopicScore
    matched_scores: list[MatchedScore]


async def load_topic_catalog(session: AsyncSession, user_id: uuid.UUID) -> list[ExpertiseTopic]:
    result = await session.execute(select(ExpertiseTopic).where(ExpertiseTopic.user_id == user_id))
    return list(result.scalars().all())


async def resolve_topics_for_question(
    session: AsyncSession, user_id: uuid.UUID, question: str,
) -> list[ResolvedTopic]:
    """Same call/parse shape as step02_resolve_topics.py: LLM against the
    full catalog (small - dozens of topics), never against the person/claim
    tables. Returns [] (not an error) on any resolution failure, so the
    caller can fall back to plain keyword/alias matching.
    """
    topics = await load_topic_catalog(session, user_id)
    if not topics:
        return []

    catalog = "\n".join(f"{t.id} | {t.label} | {', '.join(t.aliases or [])}" for t in topics)
    try:
        result_text = await complete(
            TOPIC_RESOLUTION_SYSTEM_PROMPT, f"Topic catalog:\n{catalog}\n\nQuestion: {question}", 300,
            usage=LLMUsage(Feature.CIRCLE_SEARCH, user_id),
        )
    except Exception:
        logger.warning("topic resolution failed; no topics", exc_info=True)
        return []

    result_text = result_text.strip()
    if not result_text or result_text.upper() == "NONE":
        return []

    valid_ids = {t.id for t in topics}
    resolved: list[ResolvedTopic] = []
    for pair in result_text.split(","):
        pair = pair.strip()
        if "=" not in pair:
            continue
        topic_id, _, weight_str = pair.partition("=")
        topic_id = topic_id.strip()
        if topic_id not in valid_ids:
            continue
        try:
            weight = float(weight_str.strip())
        except ValueError:
            continue
        resolved.append({"topic_id": topic_id, "weight": max(0.0, min(1.0, weight))})
    return resolved


async def disputed_claim_ids(session: AsyncSession, user_id: uuid.UUID) -> set[str]:
    result = await session.execute(
        select(ExpertiseClaim.id).where(
            ExpertiseClaim.user_id == user_id, ExpertiseClaim.status == "disputed",
        )
    )
    return set(result.scalars().all())


def score_is_disputed(score: ExpertisePersonTopicScore, disputed_claim_ids: set[str]) -> bool:
    """A person's match on a topic is disputed only once EVERY claim
    backing that rolled-up score has been marked disputed - one surviving
    undisputed claim is still enough evidence to keep the match live.
    """
    claim_ids = score.claim_ids or []
    return bool(claim_ids) and all(cid in disputed_claim_ids for cid in claim_ids)


async def rank_people_for_topics(
    session: AsyncSession,
    user_id: uuid.UUID,
    topic_weights: dict[str, float],
    *,
    exclude_disputed: bool = True,
) -> list[RankedPerson]:
    """Merges step03_retrieve_candidates.py (structured SQL against the
    precomputed score table, never raw claims) and
    step04_rerank_candidates.py (the weighted formula) into one call, since
    Circle Intelligence always wants the final ranked list, never the
    intermediate broad candidate pool the WhatsApp pipeline keeps separate
    for its own evidence-fetch step.
    """
    if not topic_weights:
        return []
    topic_ids = list(topic_weights.keys())
    disputed = await disputed_claim_ids(session, user_id) if exclude_disputed else set()

    result = await session.execute(
        select(ExpertisePersonTopicScore, ExpertisePerson)
        .join(ExpertisePerson, ExpertisePerson.id == ExpertisePersonTopicScore.person_id)
        .where(
            ExpertisePersonTopicScore.user_id == user_id,
            ExpertisePersonTopicScore.topic_id.in_(topic_ids),
            ExpertisePersonTopicScore.confidence >= MIN_CONFIDENCE,
            ExpertisePersonTopicScore.evidence_count > 0,
        )
    )
    rows = result.all()

    by_person: dict[str, _PersonMatches] = {}
    for score, person in rows:
        if exclude_disputed and score_is_disputed(score, disputed):
            continue
        relevance = topic_weights.get(score.topic_id, 0.0)
        entry = by_person.setdefault(person.id, {"person": person, "matched_scores": []})
        entry["matched_scores"].append((score, relevance))

    scored: list[RankedPerson] = []
    for entry in by_person.values():
        person = entry["person"]
        best_score, best_relevance = max(
            entry["matched_scores"], key=lambda pair: pair[1] * pair[0].expertise_score,
        )
        relationship = person.relationship or {}
        multi_topic_bonus = min(
            MULTI_TOPIC_BONUS * (len(entry["matched_scores"]) - 1), MULTI_TOPIC_BONUS_CAP,
        )
        overall_score = (
            W_TOPIC_RELEVANCE * best_relevance
            + W_EXPERTISE_SCORE * best_score.expertise_score
            + W_CONFIDENCE * best_score.confidence
            + W_RELATIONSHIP_STRENGTH * relationship.get("relationship_strength", 0.0)
            + W_REACHABILITY * relationship.get("reachability", 0.0)
            + W_RECENCY * best_score.recency_score
            + W_SOURCE_DIVERSITY * best_score.source_diversity_score
            + multi_topic_bonus
        )
        scored.append({
            "person": person,
            "overall_score": overall_score,
            "best_score": best_score,
            "matched_scores": entry["matched_scores"],
        })

    scored.sort(key=lambda e: e["overall_score"], reverse=True)
    return scored[:CANDIDATE_LIMIT]


async def rank_people_for_topic(
    session: AsyncSession, user_id: uuid.UUID, topic_id: str,
) -> list[RankedPerson]:
    return await rank_people_for_topics(session, user_id, {topic_id: 1.0})
