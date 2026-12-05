import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timezone
from typing import Any, TypedDict

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from llm_gateway.usage import Feature, LLMUsage
from wi_common.db.models import (
    ExpertiseClaim,
    ExpertiseClaimEvidence,
    ExpertisePerson,
    ExpertisePersonTopicScore,
    ExpertiseSourceObject,
    ExpertiseTopic,
)
from wi_common.db.session import db_manager
from wi_common.pipeline import Step
from wi_super_root.demo.circle.context import ExpertiseContext
from wi_super_root.demo.circle.llm import complete
from wi_super_root.demo.circle.prompts import SYNTHESIZE_PERSON_MATCH_SYSTEM_PROMPT

logger = logging.getLogger("wi_super_root.circle")

_ROSTER_SAMPLE_SIZE = 20
# Matches step04_rerank_candidates.py's _FINALIST_COUNT (3) - no point
# generating/evidencing/reasoning about a 4th person who'd just get
# truncated at carousel-display time anyway.
_TARGET_PEOPLE = 3

# Matches this dataset's existing predicate/kind conventions (see the real
# rows: claim.predicate in {recently_experienced, has_expertise,
# has_experience, attended, planning, recommended}; score.expertise_kind
# in {durable, situational, mixed}) - the LLM only picks DURABLE/SITUATIONAL,
# this maps that onto the matching predicate.
_PREDICATE_FOR_KIND = {
    "durable": "has_expertise",
    "situational": "has_experience",
}

# Strict JSON-schema response_format (same pattern as step07_write_
# recommendation.py's _RECOMMENDATION_RESPONSE_FORMAT) - replaces a prior
# hand-rolled "PERSON_1_MODE: ..." text-line format whose parser
# (_parse_reply, since removed) failed silently on any format drift: a
# bare `except Exception: ctx.finalists = []` at the bottom of run() below
# swallowed every such failure with no log line at all, so a real question
# that should always produce a synthetic match (this step's whole purpose)
# could silently produce nothing with zero visibility into why - confirmed
# live (2026-10-06) on "planning trip to Bali".
_SYNTHETIC_MATCH_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "synthetic_match",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "topic_label": {"type": "string"},
                "topic_aliases": {"type": "array", "items": {"type": "string"}},
                "people": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "mode": {"type": "string", "enum": ["NEW", "EXISTING"]},
                            "person": {"type": "string"},
                            "kind": {"type": "string", "enum": ["DURABLE", "SITUATIONAL"]},
                            "reason": {"type": "string"},
                        },
                        "required": ["mode", "person", "kind", "reason"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["topic_label", "topic_aliases", "people"],
            "additionalProperties": False,
        },
    },
}


def _slugify_topic_id(label: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", label.strip().lower()).strip("_")
    # A label with no ASCII letters/digits (e.g. Hindi) slugs to "" - fall
    # back to a random id rather than "topic_", which every such label would share.
    return f"topic_{slug}" if slug else f"topic_{uuid.uuid4().hex[:8]}"


@dataclass(frozen=True)
class _TopicWrite:
    """Where each generated person's evidence is written: whose network, which topic, and when."""
    user_id: uuid.UUID
    topic_id: str
    topic_label: str
    now: datetime


class _UsablePerson(TypedDict):
    """One validated person from the model's reply (see _usable_people)."""
    use_existing: bool
    person_field: str  # an ExpertisePerson id when use_existing, else a name
    kind: str  # a _PREDICATE_FOR_KIND key
    reason: str


async def _load_roster(user_id: uuid.UUID) -> list[tuple[str, str]]:
    """The most recently created people in the network, (id, name), for the prompt."""
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(ExpertisePerson.id, ExpertisePerson.name)
            .where(ExpertisePerson.user_id == user_id)
            .order_by(ExpertisePerson.created_at.desc())
            .limit(_ROSTER_SAMPLE_SIZE)
        )).all()
        return [(person_id, name) for person_id, name in rows]


def _usable_people(data: dict[str, Any], roster_ids: set[str]) -> list[_UsablePerson]:
    """The model's people, validated and deduplicated by name (at most _TARGET_PEOPLE)."""
    people: list[_UsablePerson] = []
    seen_names: set[str] = set()
    for entry in data.get("people", [])[:_TARGET_PEOPLE]:
        mode = entry.get("mode", "").strip().upper()
        person_field = entry.get("person", "").strip()
        kind = entry.get("kind", "").strip().lower()
        reason = entry.get("reason", "").strip()
        if kind not in _PREDICATE_FOR_KIND or not person_field or not reason:
            continue
        use_existing = mode == "EXISTING" and person_field in roster_ids
        if mode == "EXISTING" and not use_existing:
            # EXISTING carries an id, not a name - one the roster
            # doesn't have is hallucinated and would otherwise
            # create a person literally named "per_00042".
            continue
        if not use_existing and ("|" in person_field or person_field in roster_ids):
            # A malformed reply can echo back a raw "id | name"
            # roster line, or a bare existing id under mode NEW -
            # either would create a person literally named that
            # garbage string. Skip rather than use it as a name.
            continue
        dedupe_key = person_field.strip().lower()
        if dedupe_key in seen_names:
            continue
        seen_names.add(dedupe_key)
        people.append({
            "use_existing": use_existing,
            "person_field": person_field,
            "kind": kind,
            "reason": reason,
        })
    return people


async def _create_topic(session: AsyncSession, user_id: uuid.UUID, topic_label: str, data: dict[str, Any]) -> str:
    """A new topic for `topic_label` (or the one a concurrent request just created); its id."""
    topic_id = _slugify_topic_id(topic_label)
    aliases = [a.strip() for a in data.get("topic_aliases", []) if a.strip()]
    try:
        session.add(ExpertiseTopic(
            id=topic_id, user_id=user_id, label=topic_label, aliases=aliases,
        ))
        # New topic needs to exist before any claim
        # below references it as object_id (see the
        # flush-ordering note in _write_evidence).
        await session.flush()
    except IntegrityError:
        # The label-based lookup above can still miss
        # an existing topic created moments earlier -
        # confirmed live (2026-10-06): "planning trip
        # to bali" then "...to vietnam" both generated
        # the same reusable "Travel Planning" label/id,
        # but the second request's ilike() lookup
        # didn't find the first's already-committed
        # row, and the plain insert then hit
        # expertise_topics' unique constraint and
        # crashed the whole step. This is the first
        # write in this session block, so rolling back
        # loses nothing - re-fetch the real row by its
        # (deterministic) id instead of giving up.
        await session.rollback()
        existing_topic = await session.get(ExpertiseTopic, topic_id)
        if existing_topic is None:
            raise
        topic_id = existing_topic.id
    return topic_id


async def _resolve_topic(session: AsyncSession, ctx: ExpertiseContext, data: dict[str, Any]) -> tuple[str, str] | None:
    """(topic_id, topic_label) to file the people under, or None (logged) when there is none.

    Reuse the already-resolved topic when one exists (a real
    topic with zero matching people is rarer than no topic at
    all, but handled the same way); otherwise create one from
    the LLM's suggested label, reusing an existing topic of
    the same label if this exact gap was already filled before."""
    if ctx.resolved_topics:
        topic_id = ctx.resolved_topics[0]["topic_id"]
        return topic_id, data.get("topic_label", "").strip() or topic_id
    topic_label = data.get("topic_label", "").strip()
    if not topic_label:
        logger.warning(
            "generate_synthetic_match had no topic_label and no resolved topic",
            extra={"user_id": str(ctx.user_id), "question_preview": ctx.question[:80]},
        )
        return None
    existing_topic = (await session.execute(
        select(ExpertiseTopic).where(
            ExpertiseTopic.user_id == ctx.user_id,
            ExpertiseTopic.label.ilike(topic_label),
        )
    )).scalars().first()
    if existing_topic:
        topic_id = existing_topic.id
    else:
        topic_id = await _create_topic(session, ctx.user_id, topic_label, data)
    ctx.resolved_topics = [{"topic_id": topic_id, "weight": 1.0}]
    return topic_id, topic_label


async def _person_for(session: AsyncSession, user_id: uuid.UUID, entry: _UsablePerson) -> ExpertisePerson | None:
    """The existing person the entry names, an existing person of the same
    name, or a new one; None when an EXISTING id is not found."""
    if entry["use_existing"]:
        # Already validated against the exact roster
        # just queried, so None shouldn't happen - but
        # person_field is an id here, not a plausible
        # name, so falling through to the NEW branch
        # would create someone literally named
        # "per_00001". The caller skips this entry instead.
        return await session.get(ExpertisePerson, entry["person_field"])
    # The 20-person roster sample (most recently
    # created) is what the LLM saw when deciding
    # MODE: NEW vs EXISTING, but this account has 2000+
    # people - an earlier synthetic-match call's person
    # easily falls out of that sample, so the LLM has no
    # way to know they already exist and invents the
    # same plausible name again. Checked here, against
    # every synthetic person ever created for this user,
    # not just the sample - reusing one on an exact name
    # match is what actually prevents "Priya Sharma"
    # from being two different people with two different
    # ids (found 2026-09-30: the same name recommended
    # twice in one reply, once per duplicate row).
    existing = (await session.execute(
        select(ExpertisePerson).where(
            ExpertisePerson.user_id == user_id,
            ExpertisePerson.name.ilike(entry["person_field"]),
        )
    )).scalars().first()
    if existing is not None:
        return existing
    person = ExpertisePerson(
        id=f"per_live_{uuid.uuid4().hex[:12]}",
        user_id=user_id,
        name=entry["person_field"],
        relationship={
            "type": "community_contact",
            "relationship_strength": 0.5,
            "reachability": 0.5,
        },
    )
    session.add(person)
    return person


async def _write_evidence(
    session: AsyncSession, target: _TopicWrite, person: ExpertisePerson, entry: _UsablePerson,
) -> ExpertisePersonTopicScore:
    """The source, claim, evidence and topic score that make `person` an expert on the topic."""
    user_id, topic_id, now = target.user_id, target.topic_id, target.now
    claim_id = f"claim_live_{uuid.uuid4().hex[:12]}"
    source_id = f"src_live_{uuid.uuid4().hex[:12]}"
    evidence_id = f"ce_live_{uuid.uuid4().hex[:12]}"
    score_id = f"pts_live_{uuid.uuid4().hex[:12]}"
    reason = entry["reason"]
    kind = entry["kind"]

    # Without a declared ORM relationship() between these
    # mapper classes, SQLAlchemy's flush batches inserts by
    # class in an order unrelated to their actual FK
    # dependencies, so a single flush at the end can insert
    # a Claim before its Person exists. Explicit flushes
    # between each dependency layer force the real insert
    # order while the single commit at the caller's block exit
    # still keeps the whole write atomic.
    await session.flush()
    session.add(ExpertiseSourceObject(
        id=source_id, user_id=user_id, source_type="conversation",
        object_type="message", content=reason, synthetic=True, occurred_at=now,
    ))
    await session.flush()
    session.add(ExpertiseClaim(
        id=claim_id, user_id=user_id, subject_type="person", subject_id=person.id,
        predicate=_PREDICATE_FOR_KIND[kind], object_type="topic", object_id=topic_id,
        object_value=target.topic_label, claim_role="direct", contribution_weight=1.0,
        confidence=0.85, observed_at=now, status="active",
        extractor_model="wi-live-synthesis", extractor_version="1.0",
        prompt_version="live-gap-fill-v1",
    ))
    await session.flush()
    session.add(ExpertiseClaimEvidence(
        id=evidence_id, user_id=user_id, claim_id=claim_id, source_object_id=source_id,
        evidence_type="first_person_experience", evidence_strength=0.8,
        evidence_strength_label="strong",
        evidence_span={"start": 0, "end": len(reason), "text": reason},
    ))
    score = ExpertisePersonTopicScore(
        id=score_id, user_id=user_id, person_id=person.id, topic_id=topic_id,
        expertise_kind=kind, claim_ids=[claim_id], expertise_score=0.75, confidence=0.85,
        direct_evidence_score=0.8, peer_evidence_score=0.0, public_evidence_score=0.0,
        source_diversity_score=0.3, recency_score=0.9, evidence_count=1,
        first_seen_at=now, last_seen_at=now,
    )
    session.add(score)
    return score


class GenerateSyntheticMatch(Step[ExpertiseContext]):
    """Fills a genuine "nobody in the network matches this" gap by having
    the LLM invent plausible ones - except this writes the result into
    the real ExpertisePerson/ExpertiseTopic/ExpertisePersonTopicScore
    tables instead
    of a cache, so it persists: the same people (or newly-tagged existing
    ones) answer this same need again next time, and the network grows
    organically from real usage instead of only ever suggesting an outside
    platform. Every table in this dataset is already synthetic (see
    wi_consumers/wi_rag/wi_rag_testing/expertise_demo_data/), so there is no separate "is this real" flag to
    maintain here.

    Only runs when RerankCandidates found zero finalists. On any failure,
    leaves ctx.finalists empty (logged, not silent - see the three
    logger.warning/error calls) so step04b_suggest_external_
    fallback.py still runs as the last-resort path.
    """

    async def run(self, ctx: ExpertiseContext) -> None:
        if ctx.finalists:
            return
        try:
            await self._generate(ctx)
        except Exception:
            logger.error(
                "generate_synthetic_match failed", exc_info=True,
                extra={"user_id": str(ctx.user_id), "question_preview": ctx.question[:80]},
            )
            ctx.finalists = []

    async def _generate(self, ctx: ExpertiseContext) -> None:
        roster = await _load_roster(ctx.user_id)
        roster_text = "\n".join(f"{pid} | {name}" for pid, name in roster) or "(no one in the network yet)"

        result = await complete(
            SYNTHESIZE_PERSON_MATCH_SYSTEM_PROMPT,
            f"Sample of the network:\n{roster_text}\n\nQuestion: {ctx.question}",
            900,
            _SYNTHETIC_MATCH_RESPONSE_FORMAT,
            usage=LLMUsage(Feature.CIRCLE_SEARCH, ctx.user_id),
        )
        data = json.loads(result)
        people = _usable_people(data, {pid for pid, _ in roster})
        if not people:
            logger.warning(
                "generate_synthetic_match produced no usable people",
                extra={"user_id": str(ctx.user_id), "question_preview": ctx.question[:80], "raw_people_count": len(data.get("people", []))},
            )
            return

        now = datetime.now(UTC)

        async with db_manager.session() as session:
            topic = await _resolve_topic(session, ctx, data)
            if topic is None:
                return
            target = _TopicWrite(ctx.user_id, topic[0], topic[1], now)
            finalists = []
            for entry in people:
                person = await _person_for(session, ctx.user_id, entry)
                if person is None:
                    continue
                score = await _write_evidence(session, target, person, entry)
                finalists.append({"person": person, "score": score})

        if not finalists:
            return
        # Descending overall_score so WriteRecommendation's "already
        # ranked, do not re-order" list keeps them in the order the LLM
        # generated them.
        ctx.finalists = [
            {
                "person": f["person"],
                "overall_score": 0.75 - (0.03 * i),
                "matched_scores": [(f["score"], 1.0)],
            }
            for i, f in enumerate(finalists)
        ]
