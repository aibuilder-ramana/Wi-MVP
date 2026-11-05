"""People-recommendation graph: "who in my network has dealt with this
before" - a separate concept from the Neo4j knowledge graph in
wi_consumers/wi_rag/graph, which answers questions from the user's own
data. This is about other PEOPLE and what they've been through, not the
user's own facts.

Schema and design come from github.com/aibuilder-ramana/Wi-Expertise-Gen
(RAG_INGESTION_AND_PEOPLE_RECOMMENDATIONS.md): a hybrid pipeline - lexical/
vector topic resolution, then structured SQL retrieval and ranking, never
"embed everything and let the LLM pick." Six tables, loaded in this order
(each references the ones before it):
    ExpertiseTopic -> ExpertisePerson -> ExpertiseSourceObject ->
    ExpertiseClaim -> ExpertiseClaimEvidence -> ExpertisePersonTopicScore

Every table carries user_id (whose network this is) so multiple users'
people-graphs never mix, same principle as group_id_for_user for the
Neo4j graph. IDs are kept as the plain strings the source dataset already
uses (e.g. "per_00001", "topic_travel") rather than remapped to UUIDs -
simpler for a dataset whose rows already cross-reference each other by
these exact strings.

How these tables get populated from real ingested data (instead of the
synthetic generator's fictional dataset) is a separate problem, solved
later - this module only defines where the data lives once it exists.
"""
from datetime import datetime
from typing import Optional
import uuid

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin


class ExpertiseTopic(Base, TimestampMixin):
    """One entry in the topic catalog (e.g. "Day Camp", "Kafka") a query
    gets resolved to before searching for people - see
    resolve_topics.py's alias/lexical matching.
    """
    __tablename__ = "expertise_topics"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    parent_topic_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    aliases: Mapped[list] = mapped_column(default=list, nullable=False)
    related_topic_ids: Mapped[list] = mapped_column(default=list, nullable=False)
    default_expertise_kind: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)


class ExpertisePerson(Base, TimestampMixin):
    """One contact in the user's network - not a Wi account, just someone
    they know. `relationship` carries the reachability/strength/recency
    signals the reranker (rerank_candidates.py) weighs alongside topic
    match. The `expertise` list some source datasets attach to a person
    is a convenience index only per the design doc - not stored here,
    since ExpertisePersonTopicScore is the authoritative source.

    `circle_override` is a first-class column, not another key inside
    `relationship`, because the Circle Intelligence UI (wi_web_service's
    /circle page) filters and groups people BY circle - a JSONB-nested
    value would need casts on every such query. It is nullable, and only
    ever set by the user re-bucketing themselves (e.g. `relationship`
    computed "former_colleague" but the user says "actually a close
    friend now"); when unset, the UI derives the circle straight from
    `relationship["type"]` (see wi_web_service/circle/serialize.py's
    CIRCLE_FOR_TYPE map).

    `known_person_ids` is a mutual-connection edge list, following this
    file's existing convention for denormalized ID-list columns
    (`ExpertiseTopic.aliases`/`.related_topic_ids`,
    `ExpertiseSourceObject.participant_person_ids`) rather than a new
    join table. It is precomputed once (see
    wi_consumers/wi_rag/wi_rag_testing/expertise_demo_data/scripts/backfill_known_person_ids.py) from
    `ExpertiseSourceObject.participant_person_ids` co-occurrence - two
    people who appear together in the same email thread/meeting/WhatsApp
    group are inferred to know each other. Real per-source ingestion
    should populate this going forward the same way it populates
    `participant_person_ids` itself; backfilling is only needed because
    the synthetic dataset predates this column.
    """
    __tablename__ = "expertise_persons"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(320), nullable=True)
    location: Mapped[Optional[dict]] = mapped_column(nullable=True)
    relationship: Mapped[dict] = mapped_column(default=dict, nullable=False)
    circle_override: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    known_person_ids: Mapped[list] = mapped_column(default=list, nullable=False)


class ExpertiseSourceObject(Base, TimestampMixin):
    """A single real interaction record (an email, a WhatsApp message) -
    the raw evidence source. Distinct from wi_common.db.models.
    IngestionDocument, which is the user's OWN ingested mail; this is
    content ABOUT/FROM other people, feeding claim_evidence's exact-span
    quotes, not the user's personal knowledge graph.
    """
    __tablename__ = "expertise_source_objects"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    object_type: Mapped[str] = mapped_column(String(32), nullable=False)
    thread_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    author_person_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("expertise_persons.id", ondelete="SET NULL"), nullable=True
    )
    participant_person_ids: Mapped[list] = mapped_column(default=list, nullable=False)
    subject: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    event_title: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    location: Mapped[Optional[dict]] = mapped_column(nullable=True)
    occurred_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    ingested_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    content_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    synthetic: Mapped[bool] = mapped_column(default=False, nullable=False)
    shared: Mapped[bool] = mapped_column(default=False, nullable=False)

    __table_args__ = (
        Index("ix_expertise_source_objects_user_occurred", "user_id", "occurred_at"),
    )


class ExpertiseClaim(Base, TimestampMixin):
    """One extracted assertion linking a person to a topic (e.g. "per_00001
    recently_experienced Day Camp") - see claim_evidence for what backs it
    up, and ExpertisePersonTopicScore for the rolled-up score this feeds.
    """
    __tablename__ = "expertise_claims"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    subject_type: Mapped[str] = mapped_column(String(32), nullable=False)
    subject_id: Mapped[str] = mapped_column(ForeignKey("expertise_persons.id", ondelete="CASCADE"), nullable=False)
    predicate: Mapped[str] = mapped_column(String(64), nullable=False)
    object_type: Mapped[str] = mapped_column(String(32), nullable=False)
    object_id: Mapped[str] = mapped_column(ForeignKey("expertise_topics.id", ondelete="CASCADE"), nullable=False)
    object_value: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    claim_role: Mapped[str] = mapped_column(String(32), nullable=False)
    contribution_weight: Mapped[float] = mapped_column(Float, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    observed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_from: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    extractor_model: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    extractor_version: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    prompt_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        Index("ix_expertise_claims_subject_object", "user_id", "subject_id", "object_id"),
    )


class ExpertiseClaimEvidence(Base, TimestampMixin):
    """Links a claim back to the exact source message and text span that
    supports it - what candidate_evidence.py surfaces for the finalists
    only (never for the whole candidate pool - see the design doc's step 6).
    """
    __tablename__ = "expertise_claim_evidence"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    claim_id: Mapped[str] = mapped_column(ForeignKey("expertise_claims.id", ondelete="CASCADE"), nullable=False, index=True)
    source_object_id: Mapped[str] = mapped_column(
        ForeignKey("expertise_source_objects.id", ondelete="CASCADE"), nullable=False
    )
    evidence_type: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_strength: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_strength_label: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    evidence_span: Mapped[dict] = mapped_column(default=dict, nullable=False)


class ExpertisePersonTopicScore(Base, TimestampMixin):
    """The authoritative, precomputed rollup: one row per (person, topic)
    with a single expertise_score/confidence - this is the table
    retrieve_candidates.py actually queries, never the raw claims
    directly (see the design doc's explicit "structured retrieval, not
    LLM search" stance).
    """
    __tablename__ = "expertise_person_topic_scores"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    person_id: Mapped[str] = mapped_column(ForeignKey("expertise_persons.id", ondelete="CASCADE"), nullable=False)
    topic_id: Mapped[str] = mapped_column(ForeignKey("expertise_topics.id", ondelete="CASCADE"), nullable=False)
    expertise_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    claim_ids: Mapped[list] = mapped_column(default=list, nullable=False)
    expertise_score: Mapped[float] = mapped_column(Float, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    direct_evidence_score: Mapped[float] = mapped_column(Float, nullable=False)
    peer_evidence_score: Mapped[float] = mapped_column(Float, nullable=False)
    public_evidence_score: Mapped[float] = mapped_column(Float, nullable=False)
    source_diversity_score: Mapped[float] = mapped_column(Float, nullable=False)
    recency_score: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_count: Mapped[int] = mapped_column(Integer, nullable=False)
    first_seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index(
            "ix_expertise_scores_topic", "user_id", "topic_id", "expertise_score",
        ),
        Index("ix_expertise_scores_person", "user_id", "person_id"),
    )
