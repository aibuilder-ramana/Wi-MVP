from sqlalchemy import select

from wi_common.db.models import ExpertiseClaimEvidence, ExpertiseSourceObject
from wi_common.db.session import db_manager
from wi_common.pipeline import Step
from wi_super_root.demo.circle.context import ExpertiseContext

# Per finalist, per the design doc's step 6 - only the finalists get this,
# never the whole candidate pool.
_MAX_EVIDENCE_PER_PERSON = 4


class FetchEvidence(Step[ExpertiseContext]):
    """Pulls the strongest evidence for the finalists only - the doc is
    explicit that evidence retrieval is expensive enough to reserve for
    the ~5-10 people who survived reranking, not the full candidate pool.
    """

    async def run(self, ctx: ExpertiseContext) -> None:
        all_claim_ids: set[str] = set()
        for finalist in ctx.finalists:
            for score, _relevance in finalist["matched_scores"]:
                all_claim_ids.update(score.claim_ids or [])

        if not all_claim_ids:
            return

        async with db_manager.session() as session:
            result = await session.execute(
                select(ExpertiseClaimEvidence, ExpertiseSourceObject)
                .join(ExpertiseSourceObject, ExpertiseSourceObject.id == ExpertiseClaimEvidence.source_object_id)
                .where(ExpertiseClaimEvidence.claim_id.in_(all_claim_ids))
                .order_by(ExpertiseClaimEvidence.evidence_strength.desc(), ExpertiseSourceObject.occurred_at.desc())
            )
            rows = result.all()

        evidence_by_claim: dict[str, list[tuple[ExpertiseClaimEvidence, ExpertiseSourceObject]]] = {}
        for evidence, source in rows:
            evidence_by_claim.setdefault(evidence.claim_id, []).append((evidence, source))

        for finalist in ctx.finalists:
            person_claim_ids = {
                claim_id
                for score, _ in finalist["matched_scores"]
                for claim_id in (score.claim_ids or [])
            }
            seen_source_ids = set()
            collected = []
            for claim_id in person_claim_ids:
                for evidence, source in evidence_by_claim.get(claim_id, []):
                    if source.id in seen_source_ids:
                        continue
                    seen_source_ids.add(source.id)
                    collected.append({
                        "evidence_type": evidence.evidence_type,
                        "evidence_strength": evidence.evidence_strength,
                        "text": (evidence.evidence_span or {}).get("text", ""),
                        "source_type": source.source_type,
                        "occurred_at": source.occurred_at.isoformat() if source.occurred_at else None,
                    })
            collected.sort(key=lambda e: e["evidence_strength"], reverse=True)
            finalist["evidence"] = collected[:_MAX_EVIDENCE_PER_PERSON]
