import re
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from wi_data_access.models import (
    ExpertiseClaim,
    ExpertiseClaimEvidence,
    ExpertisePerson,
    ExpertisePersonTopicScore,
    ExpertiseSourceObject,
    ExpertiseTopic,
)
from wi_data_access.pipeline import Step
from wi_data_access.utils.database import db_manager

from ..context import ExpertiseContext
from ..llm import complete
from ..prompts import SYNTHESIZE_PERSON_MATCH_SYSTEM_PROMPT

_ROSTER_SAMPLE_SIZE = 20

# Matches this dataset's existing predicate/kind conventions (see the real
# rows: claim.predicate in {recently_experienced, has_expertise,
# has_experience, attended, planning, recommended}; score.expertise_kind
# in {durable, situational, mixed}) - the LLM only picks DURABLE/SITUATIONAL,
# this maps that onto the matching predicate.
_PREDICATE_FOR_KIND = {
    "durable": "has_expertise",
    "situational": "has_experience",
}


def _slugify_topic_id(label: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", label.strip().lower()).strip("_")
    return f"topic_{slug}" or f"topic_{uuid.uuid4().hex[:8]}"


def _parse_reply(text: str) -> dict:
    fields = {}
    for line in text.strip().splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        fields[key.strip().upper()] = value.strip()
    return fields


class GenerateSyntheticMatch(Step[ExpertiseContext]):
    """Fills a genuine "nobody in the network matches this" gap the same
    way get_mock_answer fills a missing fact - by having the LLM invent a
    plausible one - except this writes the result into the real
    ExpertisePerson/ExpertiseTopic/ExpertisePersonTopicScore tables instead
    of a cache, so it persists: the same person (or a newly-tagged existing
    one) answers this same need again next time, and the network grows
    organically from real usage instead of only ever suggesting an outside
    platform. Every table in this dataset is already synthetic (see
    expertise_demo_data/), so there is no separate "is this real" flag to
    maintain here.

    Only runs when RerankCandidates found zero finalists. On any failure,
    leaves ctx.finalists empty so step04b_suggest_external_fallback.py
    still runs as the last-resort path.
    """

    async def run(self, ctx: ExpertiseContext) -> None:
        if ctx.finalists:
            return
        try:
            async with db_manager.session() as session:
                roster = (await session.execute(
                    select(ExpertisePerson.id, ExpertisePerson.name)
                    .where(ExpertisePerson.user_id == ctx.user_id)
                    .order_by(ExpertisePerson.created_at.desc())
                    .limit(_ROSTER_SAMPLE_SIZE)
                )).all()
            roster_text = "\n".join(f"{pid} | {name}" for pid, name in roster) or "(no one in the network yet)"

            result = await complete(
                SYNTHESIZE_PERSON_MATCH_SYSTEM_PROMPT,
                f"Sample of the network:\n{roster_text}\n\nQuestion: {ctx.question}",
                300,
            )
            fields = _parse_reply(result)
            mode = fields.get("MODE", "").strip().upper()
            person_field = fields.get("PERSON", "").strip()
            kind = fields.get("KIND", "").strip().lower()
            reason = fields.get("REASON", "").strip()
            if kind not in _PREDICATE_FOR_KIND or not person_field or not reason:
                return

            roster_ids = {pid for pid, _ in roster}
            use_existing = mode == "EXISTING" and person_field in roster_ids

            now = datetime.now(timezone.utc)

            async with db_manager.session() as session:
                # Reuse the already-resolved topic when one exists (a real
                # topic with zero matching people is rarer than no topic at
                # all, but handled the same way); otherwise create one from
                # the LLM's suggested label, reusing an existing topic of
                # the same label if this exact gap was already filled before.
                if ctx.resolved_topics:
                    topic_id = ctx.resolved_topics[0]["topic_id"]
                    topic_label = fields.get("TOPIC_LABEL", "").strip() or topic_id
                else:
                    topic_label = fields.get("TOPIC_LABEL", "").strip()
                    if not topic_label:
                        return
                    existing_topic = (await session.execute(
                        select(ExpertiseTopic).where(
                            ExpertiseTopic.user_id == ctx.user_id,
                            ExpertiseTopic.label.ilike(topic_label),
                        )
                    )).scalars().first()
                    if existing_topic:
                        topic_id = existing_topic.id
                    else:
                        topic_id = _slugify_topic_id(topic_label)
                        aliases = [
                            a.strip() for a in fields.get("TOPIC_ALIASES", "").split(",") if a.strip()
                        ]
                        session.add(ExpertiseTopic(
                            id=topic_id, user_id=ctx.user_id, label=topic_label, aliases=aliases,
                        ))
                    ctx.resolved_topics = [{"topic_id": topic_id, "weight": 1.0}]

                if use_existing:
                    person = await session.get(ExpertisePerson, person_field)
                    if person is None:
                        # Already validated person_field against the exact
                        # roster just queried, so this shouldn't happen -
                        # but person_field is an id here, not a plausible
                        # name, so falling through to the NEW branch below
                        # would create someone literally named "per_00001".
                        # Bail instead of risking that.
                        return
                else:
                    person = ExpertisePerson(
                        id=f"per_live_{uuid.uuid4().hex[:12]}",
                        user_id=ctx.user_id,
                        name=person_field,
                        relationship={
                            "type": "community_contact",
                            "relationship_strength": 0.5,
                            "reachability": 0.5,
                        },
                    )
                    session.add(person)

                claim_id = f"claim_live_{uuid.uuid4().hex[:12]}"
                source_id = f"src_live_{uuid.uuid4().hex[:12]}"
                evidence_id = f"ce_live_{uuid.uuid4().hex[:12]}"
                score_id = f"pts_live_{uuid.uuid4().hex[:12]}"

                # Without a declared ORM relationship() between these mapper
                # classes, SQLAlchemy's flush batches inserts by class in an
                # order unrelated to their actual FK dependencies - a plain
                # single flush at the end of this block was observed
                # inserting ExpertiseClaim before ExpertisePerson even
                # existed yet (ForeignKeyViolationError, confirmed via a
                # live reproduction). Explicit flushes between each
                # dependency layer force the real insert order while the
                # single commit at this "async with" block's exit still
                # keeps the whole write atomic - a failure anywhere rolls
                # back everything, not just what came after it.
                await session.flush()
                session.add(ExpertiseSourceObject(
                    id=source_id, user_id=ctx.user_id, source_type="conversation",
                    object_type="message", content=reason, synthetic=True, occurred_at=now,
                ))
                await session.flush()
                session.add(ExpertiseClaim(
                    id=claim_id, user_id=ctx.user_id, subject_type="person", subject_id=person.id,
                    predicate=_PREDICATE_FOR_KIND[kind], object_type="topic", object_id=topic_id,
                    object_value=topic_label, claim_role="direct", contribution_weight=1.0,
                    confidence=0.85, observed_at=now, status="active",
                    extractor_model="wi-live-synthesis", extractor_version="1.0",
                    prompt_version="live-gap-fill-v1",
                ))
                await session.flush()
                session.add(ExpertiseClaimEvidence(
                    id=evidence_id, user_id=ctx.user_id, claim_id=claim_id, source_object_id=source_id,
                    evidence_type="first_person_experience", evidence_strength=0.8,
                    evidence_strength_label="strong",
                    evidence_span={"start": 0, "end": len(reason), "text": reason},
                ))
                score = ExpertisePersonTopicScore(
                    id=score_id, user_id=ctx.user_id, person_id=person.id, topic_id=topic_id,
                    expertise_kind=kind, claim_ids=[claim_id], expertise_score=0.75, confidence=0.85,
                    direct_evidence_score=0.8, peer_evidence_score=0.0, public_evidence_score=0.0,
                    source_diversity_score=0.3, recency_score=0.9, evidence_count=1,
                    first_seen_at=now, last_seen_at=now,
                )
                session.add(score)

            ctx.finalists = [{
                "person": person,
                "overall_score": 0.7,
                "matched_scores": [(score, 1.0)],
            }]
        except Exception:
            ctx.finalists = []
