"""Turns raw expertise_* rows into the JSON shapes wi_web_service/api/circle.py
returns and app_ui.py's Circle Intelligence page renders. Every number here
comes straight off a real column (ExpertisePersonTopicScore's five
sub-signal scores, ExpertiseClaim's predicate/observed_at, ...) - nothing
here is LLM-phrased narrative; see constants.py's PREDICATE_PHRASE comment
for why.
"""
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import (
    ExpertiseClaim,
    ExpertiseClaimEvidence,
    ExpertisePerson,
    ExpertisePersonTopicScore,
    ExpertiseSourceObject,
    ExpertiseTopic,
    User,
)
from wi_web_service.circle.constants import (
    CIRCLE_META,
    CIRCLE_ORDER,
    EXPERTISE_KIND_LABEL,
    PREDICATE_PHRASE,
    RELATIONSHIP_TYPE_LABEL,
    circle_for_person,
)
from wi_web_service.circle.ranking import RankedPerson, disputed_claim_ids, score_is_disputed

# A JSON object returned as-is by api/circle.py and read by app_ui.py's page.
JSONObject = dict[str, Any]
# A person's topic score and that topic's label.
LabelledScore = tuple[ExpertisePersonTopicScore, str]


def _days_since(iso_ts: str | None) -> int | None:
    if not iso_ts:
        return None
    try:
        then = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (datetime.now(UTC) - then).days


def relative_time(iso_ts: str | None) -> str:
    days = _days_since(iso_ts)
    if days is None:
        return "Unknown"
    if days <= 0:
        return "Today"
    if days == 1:
        return "Yesterday"
    if days < 14:
        return f"{days} days ago"
    if days < 60:
        return f"{days // 7} weeks ago"
    if days < 365:
        return f"{days // 30} months ago"
    return "Over a year ago"


def tie_label(strength: float) -> str:
    if strength >= 0.8:
        return "Very close"
    if strength >= 0.6:
        return "Close"
    if strength >= 0.4:
        return "Regular"
    return "Occasional"


def _initial(name: str) -> str:
    return name.strip()[:1].upper() if name.strip() else "?"


async def _on_wi_ids(session: AsyncSession, people: list[ExpertisePerson]) -> set[str]:
    """Email-only for now, per explicit instruction - ExpertisePerson.phone
    values in the current dataset are synthetic placeholders (+1555...),
    not real numbers, so phone matching would only ever produce false
    negatives here. Revisit once real per-source ingestion populates phone
    numbers that could plausibly match a real User.phone_number.
    """
    emails = {p.email for p in people if p.email}
    if not emails:
        return set()
    result = await session.execute(select(User.email).where(User.email.in_(emails)))
    real_emails = {email for (email,) in result.all() if email}
    return {p.id for p in people if p.email and p.email in real_emails}


async def build_overview(session: AsyncSession, user_id: uuid.UUID) -> JSONObject:
    people_result = await session.execute(select(ExpertisePerson).where(ExpertisePerson.user_id == user_id))
    people = list(people_result.scalars().all())
    on_wi_ids = await _on_wi_ids(session, people)

    scores_result = await session.execute(
        select(ExpertisePersonTopicScore, ExpertiseTopic.label)
        .join(ExpertiseTopic, ExpertiseTopic.id == ExpertisePersonTopicScore.topic_id)
        .where(ExpertisePersonTopicScore.user_id == user_id, ExpertisePersonTopicScore.expertise_score >= 0.6)
    )
    disputed = await disputed_claim_ids(session, user_id)
    topic_hits_by_person: dict[str, list[str]] = {}
    for score, label in scores_result.all():
        if score_is_disputed(score, disputed):
            continue
        topic_hits_by_person.setdefault(score.person_id, []).append(label)

    by_circle: dict[str, list[ExpertisePerson]] = {key: [] for key in CIRCLE_ORDER}
    for p in people:
        by_circle[circle_for_person(p.relationship or {}, p.circle_override)].append(p)

    circles: list[JSONObject] = []
    for key in CIRCLE_ORDER:
        members = by_circle[key]
        topic_counts: dict[str, int] = {}
        for m in members:
            for label in topic_hits_by_person.get(m.id, []):
                topic_counts[label] = topic_counts.get(label, 0) + 1
        top_topics = sorted(topic_counts, key=lambda t: topic_counts[t], reverse=True)[:2]
        # At least one dormant member is always included (not just the
        # strongest ties) so the bubble's face row can actually show the
        # dotted/dashed "not contacted recently" treatment - plain top-3-
        # by-tie-strength almost never surfaced one, since tie strength
        # and recency are correlated in practice (requested live,
        # 2026-11-02, after the first 3 faces per bubble all turned out
        # to be recent contacts).
        by_tie = sorted(members, key=lambda m: (m.relationship or {}).get("relationship_strength", 0), reverse=True)
        dormant_member = next(
            (
                m for m in sorted(
                    members,
                    key=lambda m: _days_since((m.relationship or {}).get("last_interaction_at")) or 0,
                    reverse=True,
                )
                if (_days_since((m.relationship or {}).get("last_interaction_at")) or 0) > 180
            ),
            None,
        )
        slots = 2 if dormant_member else 3
        sample = [m for m in by_tie if m is not dormant_member][:slots]
        if dormant_member:
            sample.append(dormant_member)
        avg_tie = (
            sum((m.relationship or {}).get("relationship_strength", 0.0) for m in members) / len(members)
            if members else 0.0
        )
        circles.append({
            "key": key,
            "label": CIRCLE_META[key]["label"],
            "color": CIRCLE_META[key]["color"],
            "tint": CIRCLE_META[key]["tint"],
            "count": len(members),
            "avg_tie": round(avg_tie, 2),
            "top_topics": top_topics,
            "sample_people": [
                {
                    "initial": _initial(m.name),
                    "dormant": (_days_since((m.relationship or {}).get("last_interaction_at")) or 0) > 180,
                }
                for m in sample
            ],
        })

    return {
        "total_people": len(people),
        "on_wi_count": len(on_wi_ids),
        "circles": circles,
    }


def _person_summary(p: ExpertisePerson, on_wi_ids: set[str], top_scores: list[LabelledScore]) -> JSONObject:
    relationship = p.relationship or {}
    circle = circle_for_person(relationship, p.circle_override)
    days = _days_since(relationship.get("last_interaction_at"))
    return {
        "id": p.id,
        "name": p.name,
        "initial": _initial(p.name),
        "role": RELATIONSHIP_TYPE_LABEL.get(relationship.get("type") or "", "Contact"),
        "circle": circle,
        "circle_label": CIRCLE_META[circle]["label"],
        "circle_source": "user_set" if p.circle_override else "detected",
        "tie": round(relationship.get("relationship_strength", 0.0), 2),
        "tie_label": tie_label(relationship.get("relationship_strength", 0.0)),
        "last_contact": relative_time(relationship.get("last_interaction_at")),
        "dormant": (days or 0) > 180,
        "on_wi": p.id in on_wi_ids,
        "channels": ", ".join(c.title() for c in relationship.get("channels_used", [])),
        "top_topics": [
            {"topic_id": s.topic_id, "label": label, "score": round(s.expertise_score, 2),
             "kind": EXPERTISE_KIND_LABEL.get(s.expertise_kind, s.expertise_kind)}
            for s, label in top_scores
        ],
    }


@dataclass(frozen=True)
class PeopleQuery:
    """Which people the list shows (circle, topic, filter, free text), in
    which order, and which page of them."""
    circle: str | None = None
    topic_id: str | None = None
    filter_key: str | None = None
    query: str | None = None
    sort: str = "tie"
    limit: int = 40
    offset: int = 0


async def _scores_by_person(session: AsyncSession, user_id: uuid.UUID) -> dict[str, list[LabelledScore]]:
    """Each person's undisputed topic scores with the topic label, best first."""
    scores_result = await session.execute(
        select(ExpertisePersonTopicScore, ExpertiseTopic.label)
        .join(ExpertiseTopic, ExpertiseTopic.id == ExpertisePersonTopicScore.topic_id)
        .where(ExpertisePersonTopicScore.user_id == user_id)
    )
    disputed = await disputed_claim_ids(session, user_id)
    scores_by_person: dict[str, list[LabelledScore]] = {}
    for score, label in scores_result.all():
        if score_is_disputed(score, disputed):
            continue
        scores_by_person.setdefault(score.person_id, []).append((score, label))
    for pid in scores_by_person:
        scores_by_person[pid].sort(key=lambda pair: pair[0].expertise_score, reverse=True)
    return scores_by_person


def _filter_matches(filter_key: str | None, p: ExpertisePerson, on_wi_ids: set[str]) -> bool:
    relationship = p.relationship or {}
    if filter_key == "dormant" and (_days_since(relationship.get("last_interaction_at")) or 0) <= 180:
        return False
    if filter_key == "active" and (_days_since(relationship.get("last_interaction_at")) or 9999) > 30:
        return False
    return not (filter_key == "onwi" and p.id not in on_wi_ids)


def _matches(
    p: ExpertisePerson, wanted: PeopleQuery, scores_by_person: dict[str, list[LabelledScore]], on_wi_ids: set[str],
) -> bool:
    relationship = p.relationship or {}
    q = (wanted.query or "").strip().lower()
    if wanted.circle and circle_for_person(relationship, p.circle_override) != wanted.circle:
        return False
    if wanted.topic_id and not any(s.topic_id == wanted.topic_id for s, _ in scores_by_person.get(p.id, [])):
        return False
    if not _filter_matches(wanted.filter_key, p, on_wi_ids):
        return False
    if q and q not in p.name.lower() and q not in RELATIONSHIP_TYPE_LABEL.get(relationship.get("type") or "", "").lower():  # noqa: SIM103 - keeps the filter chain uniform
        return False
    return True


def _sort_key(sort: str, p: ExpertisePerson, scores_by_person: dict[str, list[LabelledScore]]) -> float:
    relationship = p.relationship or {}
    if sort == "recent":
        # Fewest days since contact first (the sort is reversed); no
        # known contact at all goes last.
        days = _days_since(relationship.get("last_interaction_at"))
        return -(days if days is not None else 9999)
    if sort == "expertise":
        top = scores_by_person.get(p.id, [])
        return top[0][0].expertise_score if top else 0.0
    strength: float = relationship.get("relationship_strength", 0.0)
    return strength


async def list_people(  # noqa: PLR0913 - keyword-only list options (the API's query string); tests pass them by name
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    circle: str | None = None,
    topic_id: str | None = None,
    filter_key: str | None = None,
    query: str | None = None,
    sort: str = "tie",
    limit: int = 40,
    offset: int = 0,
) -> JSONObject:
    wanted = PeopleQuery(circle, topic_id, filter_key, query, sort, limit, offset)
    people_result = await session.execute(select(ExpertisePerson).where(ExpertisePerson.user_id == user_id))
    people = list(people_result.scalars().all())
    on_wi_ids = await _on_wi_ids(session, people)
    scores_by_person = await _scores_by_person(session, user_id)

    filtered = [p for p in people if _matches(p, wanted, scores_by_person, on_wi_ids)]
    filtered.sort(key=lambda p: _sort_key(wanted.sort, p, scores_by_person), reverse=True)
    total = len(filtered)
    page = filtered[wanted.offset:wanted.offset + wanted.limit]

    return {
        "total": total,
        "people": [_person_summary(p, on_wi_ids, scores_by_person.get(p.id, [])[:2]) for p in page],
    }


async def _claim_sentence(session: AsyncSession, person_name: str, topic_label: str, claim_ids: list[str]) -> tuple[str, float]:
    if not claim_ids:
        return "", 0.0
    result = await session.execute(select(ExpertiseClaim).where(ExpertiseClaim.id.in_(claim_ids)))
    claims = list(result.scalars().all())
    if not claims:
        return "", 0.0
    best = max(claims, key=lambda c: c.contribution_weight)
    phrase = PREDICATE_PHRASE.get(best.predicate, best.predicate.replace("_", " "))
    first_name = person_name.split(" ")[0]
    when = f" (around {best.observed_at.strftime('%b %Y')})" if best.observed_at else ""
    return f"{first_name} {phrase} {topic_label}{when}.", best.confidence


async def _evidence_for_claims(session: AsyncSession, claim_ids: list[str], limit: int = 4) -> list[JSONObject]:
    if not claim_ids:
        return []
    result = await session.execute(
        select(ExpertiseClaimEvidence, ExpertiseSourceObject)
        .join(ExpertiseSourceObject, ExpertiseSourceObject.id == ExpertiseClaimEvidence.source_object_id)
        .where(ExpertiseClaimEvidence.claim_id.in_(claim_ids))
        .order_by(ExpertiseClaimEvidence.evidence_strength.desc(), ExpertiseSourceObject.occurred_at.desc())
    )
    rows = result.all()
    seen_sources: set[str] = set()
    out: list[JSONObject] = []
    for evidence, source in rows:
        if source.id in seen_sources:
            continue
        seen_sources.add(source.id)
        out.append({
            "source_type": source.source_type,
            "occurred_at": source.occurred_at.strftime("%b %Y") if source.occurred_at else "Unknown",
            "evidence_type": evidence.evidence_type.replace("_", " "),
            "strength": evidence.evidence_strength_label or "",
            "text": (evidence.evidence_span or {}).get("text", ""),
        })
        if len(out) >= limit:
            break
    return out


async def person_detail(session: AsyncSession, user_id: uuid.UUID, person_id: str) -> JSONObject | None:
    person = await session.get(ExpertisePerson, person_id)
    if person is None or person.user_id != user_id:
        return None
    relationship = person.relationship or {}
    circle = circle_for_person(relationship, person.circle_override)
    on_wi_ids = await _on_wi_ids(session, [person])
    disputed = await disputed_claim_ids(session, user_id)

    scores_result = await session.execute(
        select(ExpertisePersonTopicScore, ExpertiseTopic.label)
        .join(ExpertiseTopic, ExpertiseTopic.id == ExpertisePersonTopicScore.topic_id)
        .where(ExpertisePersonTopicScore.user_id == user_id, ExpertisePersonTopicScore.person_id == person_id)
        .order_by(ExpertisePersonTopicScore.expertise_score.desc())
    )
    topics: list[JSONObject] = []
    for score, label in scores_result.all():
        is_disputed = score_is_disputed(score, disputed)
        sentence, confidence = ("", 0.0) if is_disputed else await _claim_sentence(
            session, person.name, label, score.claim_ids or [],
        )
        topics.append({
            "topic_id": score.topic_id,
            "topic": label,
            "kind": EXPERTISE_KIND_LABEL.get(score.expertise_kind, score.expertise_kind),
            "score": round(score.expertise_score, 2) if not is_disputed else None,
            "disputed": is_disputed,
            "claim": sentence,
            "confidence": round(confidence or score.confidence, 2),
            "signals": [
                {"label": "Direct evidence", "value": round(score.direct_evidence_score, 2)},
                {"label": "Peer evidence", "value": round(score.peer_evidence_score, 2)},
                {"label": "Public evidence", "value": round(score.public_evidence_score, 2)},
                {"label": "Source diversity", "value": round(score.source_diversity_score, 2)},
                {"label": "Recency", "value": round(score.recency_score, 2)},
            ],
            "evidence": await _evidence_for_claims(session, score.claim_ids or []),
            "evidence_count": score.evidence_count,
        })

    known_ids = person.known_person_ids or []
    knows: list[JSONObject] = []
    if known_ids:
        result = await session.execute(
            select(ExpertisePerson).where(ExpertisePerson.id.in_(known_ids), ExpertisePerson.user_id == user_id)
        )
        knows = [
            {"id": k.id, "name": k.name, "initial": _initial(k.name),
             "circle": circle_for_person(k.relationship or {}, k.circle_override)}
            for k in result.scalars().all()
        ]

    return {
        "id": person.id,
        "name": person.name,
        "initial": _initial(person.name),
        "role": RELATIONSHIP_TYPE_LABEL.get(relationship.get("type") or "", "Contact"),
        "circle": circle,
        "circle_label": CIRCLE_META[circle]["label"],
        "circle_source": "Set by you" if person.circle_override else "Detected by Wi from your conversations",
        "on_wi": person.id in on_wi_ids,
        "dormant": (_days_since(relationship.get("last_interaction_at")) or 0) > 180,
        "tie": round(relationship.get("relationship_strength", 0.0), 2),
        "tie_label": tie_label(relationship.get("relationship_strength", 0.0)),
        "last_contact": relative_time(relationship.get("last_interaction_at")),
        "channels": ", ".join(c.title() for c in relationship.get("channels_used", [])),
        "topics": topics,
        "knows": knows,
    }


def ask_rows(entries: list[RankedPerson], topic_label_by_id: dict[str, str], limit: int = 8) -> list[JSONObject]:
    """Formats rank_people_for_topics' output for the "ask" search panel -
    a factual, evidence-grounded reason line built straight from the
    reranker's own inputs, not an LLM-phrased narrative (see constants.py's
    PREDICATE_PHRASE comment for why that distinction matters here).
    """
    rows: list[JSONObject] = []
    for i, entry in enumerate(entries[:limit]):
        person = entry["person"]
        best_score = entry["best_score"]
        relationship = person.relationship or {}
        circle = circle_for_person(relationship, person.circle_override)
        topic_label = topic_label_by_id.get(best_score.topic_id, best_score.topic_id)
        kind_label = EXPERTISE_KIND_LABEL.get(best_score.expertise_kind, best_score.expertise_kind)
        rows.append({
            "rank": i + 1,
            "id": person.id,
            "name": person.name,
            "initial": _initial(person.name),
            "circle": circle,
            "circle_label": CIRCLE_META[circle]["label"],
            "topic": topic_label,
            "line": f"{kind_label} in {topic_label} · {round(best_score.expertise_score, 2)} · "
                    f"{tie_label(relationship.get('relationship_strength', 0.0)).lower()} relationship",
        })
    return rows
