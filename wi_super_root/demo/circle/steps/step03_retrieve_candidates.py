from typing import Any

from sqlalchemy import select

from wi_common.db.models import ExpertisePerson, ExpertisePersonTopicScore
from wi_common.db.session import db_manager
from wi_common.pipeline import Step
from wi_super_root.demo.circle.context import ExpertiseContext

# Retrieve a broad set before reranking narrows it - see step04.
_MIN_CONFIDENCE = 0.55
_CANDIDATE_LIMIT = 100


class RetrieveCandidates(Step[ExpertiseContext]):
    """Structured SQL retrieval against the precomputed score table - never
    the LLM, never the raw claims (see the design doc's explicit stance:
    "Do not use the LLM for searching all N people / calculating
    expertise / choosing candidates without structured scores"). A person
    matching several resolved topics is aggregated into one candidate
    score here, not one row per topic, so they don't appear multiple times.

    Leaves ctx.addendum unset when nothing comes back (empty topic_ids or
    zero matching rows) - step04b_suggest_external_fallback.py is what
    decides what that emptiness means, not this step.
    """

    async def run(self, ctx: ExpertiseContext) -> None:
        topic_weight = {t["topic_id"]: t["weight"] for t in ctx.resolved_topics}
        topic_ids = list(topic_weight.keys())
        if not topic_ids:
            return

        async with db_manager.session() as session:
            result = await session.execute(
                select(ExpertisePersonTopicScore, ExpertisePerson)
                .join(ExpertisePerson, ExpertisePerson.id == ExpertisePersonTopicScore.person_id)
                .where(
                    ExpertisePersonTopicScore.user_id == ctx.user_id,
                    ExpertisePersonTopicScore.topic_id.in_(topic_ids),
                    ExpertisePersonTopicScore.confidence >= _MIN_CONFIDENCE,
                    ExpertisePersonTopicScore.evidence_count > 0,
                )
            )
            rows = result.all()

        by_person: dict[str, dict[str, Any]] = {}
        for score, person in rows:
            relevance = topic_weight.get(score.topic_id, 0.0)
            weighted = relevance * score.expertise_score
            entry = by_person.setdefault(person.id, {
                "person": person,
                "matched_scores": [],
                "topic_score_sum": 0.0,
            })
            entry["matched_scores"].append((score, relevance))
            entry["topic_score_sum"] += weighted

        ranked = sorted(by_person.values(), key=lambda e: e["topic_score_sum"], reverse=True)
        ctx.candidates = ranked[:_CANDIDATE_LIMIT]
