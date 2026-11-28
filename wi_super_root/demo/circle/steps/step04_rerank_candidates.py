from wi_common.pipeline import Step
from wi_super_root.demo.circle.context import ExpertiseContext

# Weights per the design doc's suggested formula, minus "locality" (no
# signal for the querying user's own location yet - a documented gap,
# not an oversight) - the remaining weights are used as given, so this
# intentionally sums to 0.95, not 1.0; it's a ranking score, not a
# probability, so that's fine.
_W_TOPIC_RELEVANCE = 0.30
_W_EXPERTISE_SCORE = 0.23
_W_CONFIDENCE = 0.12
_W_RELATIONSHIP_STRENGTH = 0.11
_W_REACHABILITY = 0.07
_W_RECENCY = 0.07
_W_SOURCE_DIVERSITY = 0.05

# Extra credit for matching several resolved topics at once, capped so
# breadth never fully substitutes for depth on the single best match.
_MULTI_TOPIC_BONUS = 0.05
_MULTI_TOPIC_BONUS_CAP = 0.15

# The WhatsApp carousel caps display at 3 people now that Circle and
# Wi Expert carousels can both show up for the same question (see
# answer_pipeline.py's 3-way gather) - keeping each one shorter leaves
# room for both without the reply feeling overloaded. Capping here too
# instead of just truncating at display time, since this count also
# drives how many people get the expensive per-person evidence fetch
# (step05) and LLM reasoning (step07) downstream, not just how many
# cards get shown.
_FINALIST_COUNT = 3


class RerankCandidates(Step[ExpertiseContext]):
    """Applies the weighted scoring formula to the broad candidate set
    retrieved in step03, keeping only the top finalists evidence gets
    fetched for in step05 - reranking, still no LLM involved.

    Deliberately leaves ctx.addendum unset (not "") when ctx.finalists ends
    up empty - step04b_suggest_external_fallback.py is what decides what an
    empty finalist list actually means (nobody in the network, but suggest
    an outside resource for a genuine need) right after this step, still
    without any LLM call happening in THIS step.
    """

    async def run(self, ctx: ExpertiseContext) -> None:
        scored = []
        for entry in ctx.candidates:
            person = entry["person"]
            best_score, best_relevance = max(
                entry["matched_scores"], key=lambda pair: pair[1] * pair[0].expertise_score,
            )
            relationship = person.relationship or {}
            relationship_strength = relationship.get("relationship_strength", 0.0)
            reachability = relationship.get("reachability", 0.0)

            multi_topic_bonus = min(
                _MULTI_TOPIC_BONUS * (len(entry["matched_scores"]) - 1), _MULTI_TOPIC_BONUS_CAP,
            )
            overall_score = (
                _W_TOPIC_RELEVANCE * best_relevance
                + _W_EXPERTISE_SCORE * best_score.expertise_score
                + _W_CONFIDENCE * best_score.confidence
                + _W_RELATIONSHIP_STRENGTH * relationship_strength
                + _W_REACHABILITY * reachability
                + _W_RECENCY * best_score.recency_score
                + _W_SOURCE_DIVERSITY * best_score.source_diversity_score
                + multi_topic_bonus
            )
            scored.append({
                "person": person,
                "overall_score": overall_score,
                "matched_scores": entry["matched_scores"],
            })

        scored.sort(key=lambda e: e["overall_score"], reverse=True)

        # Two different ExpertisePerson rows can carry the exact same name
        # (e.g. a data-quality duplicate from step04c's synthetic-match
        # path before it checked for one) - candidates are deduped by
        # person.id upstream in step03, which can't catch that, so the
        # highest-scoring row wins here and the rest are dropped before the
        # LLM ever sees them. Without this, WriteRecommendation and
        # main.py's _attach_contact_links both treat the duplicate as two
        # separate, differently-described people (found 2026-09-30: the
        # same name recommended twice in one WhatsApp reply).
        deduped = []
        seen_names = set()
        for entry in scored:
            name_key = entry["person"].name.strip().lower()
            if name_key in seen_names:
                continue
            seen_names.add(name_key)
            deduped.append(entry)

        ctx.finalists = deduped[:_FINALIST_COUNT]
