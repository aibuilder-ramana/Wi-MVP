from wi_common.pipeline import Step
from wi_super_root.demo.circle.context import ExpertiseContext


class BuildContextPack(Step[ExpertiseContext]):
    """Compact, structured input for the LLM to write from - finalists
    only, never the raw candidate pool or database rows directly (see the
    design doc's step 7: "The LLM should receive structured finalists,
    not thousands of contacts").
    """

    async def run(self, ctx: ExpertiseContext) -> None:
        recommendations = []
        for finalist in ctx.finalists:
            person = finalist["person"]
            relationship = person.relationship or {}
            recommendations.append({
                "name": person.name,
                "relationship": relationship.get("type"),
                "location": (person.location or {}).get("city"),
                "overall_score": round(finalist["overall_score"], 3),
                "matched_topics": [
                    {
                        "topic_id": score.topic_id,
                        "kind": score.expertise_kind,
                        "expertise_score": round(score.expertise_score, 3),
                        "confidence": round(score.confidence, 3),
                    }
                    for score, _relevance in finalist["matched_scores"]
                ],
                "evidence": finalist.get("evidence", []),
            })

        ctx.context_pack = {
            "original_query": ctx.question,
            "resolved_topics": [t["topic_id"] for t in ctx.resolved_topics],
            "recommendations": recommendations,
        }
