"""Wi Experts: the expert side of a user - the professionals Wi connects
people with - and the taxonomy that names what they do.

Not to be confused with:
- expertise.py: the people-recommendation graph ("who in MY network has dealt
  with this"), contacts of a user, not Wi accounts;
- operational.ExpertRecommendation: the client-side Wi Expert demo cards.

    taxonomy_domains ──< taxonomy_expertises
    users ──1:1── experts
                    ├── expert_sources          1:1, LinkedIn or résumé text snapshot
                    ├──< expert_offerings       duration + price
                    ├──< expert_consents        append-only
                    ├──< expert_identity_checks one row per attempt
                    └──< expert_expertises >── taxonomy_expertises
                           └──< expert_credentials  one row per submission
                                  └── expert_credential_files  0..1, deleted once checked

Everything owned by an expert cascades from users.id, so account deletion
needs no extra code. Minimal personal data by design: no ID numbers, ID
photos, résumé files, voice recordings, bank/UPI numbers, SSN or PAN - only
results, masked labels and provider references. The one file kept is a
credential certificate, and only while our team checks it (decision log D15).

The taxonomy only NAMES experts consistently so matching can use them; it
doesn't decide who gets recommended for what. `recruiting` says whether Wi
goes out looking for those experts (operations only). `credential_rules` says,
per market, what proves the credential an expertise needs (null: none).
"""
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin

MARKETS = ("IN", "US")
CURRENCIES = ("INR", "USD")
TAXONOMY_STATUSES = ("known", "new")
EXPERT_LIFECYCLES = ("onboarding", "registered", "silver", "gold")
SOURCE_KINDS = ("linkedin", "resume")
CONSENT_KINDS = ("terms", "privacy_notice", "id_check", "voice")
ID_DOCUMENTS = ("aadhaar", "pan", "passport", "driving_licence", "state_id")
CHECK_STATUSES = ("pending", "verified", "failed")
ID_CHECK_FAILURES = ("unreadable", "not_genuine", "name_mismatch", "expired", "other")
EXPERTISE_STATUSES = ("proposed", "confirmed", "not_me")
CREDENTIAL_STATUSES = ("pending", "verified", "rejected")


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class TaxonomyDomain(Base, TimestampMixin):
    __tablename__ = "taxonomy_domains"

    # Slug: "education", "pet_care"; a new one the AI named: "health".
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="known", nullable=False)

    __table_args__ = (CheckConstraint(_one_of("status", TAXONOMY_STATUSES), name="ck_taxonomy_domains_status"),)


class TaxonomyExpertise(Base, TimestampMixin):
    __tablename__ = "taxonomy_expertises"

    # Slug: "veterinarian", "early_childhood"; a new one: "maths_tutor".
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    domain_id: Mapped[str] = mapped_column(ForeignKey("taxonomy_domains.id", ondelete="RESTRICT"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # What belongs here and what doesn't - part of the AI prompt.
    describe: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # "new": the AI named it because nothing known fit; waits for our review.
    status: Mapped[str] = mapped_column(String(16), default="known", nullable=False)
    # Do we go out looking for these experts. Operations only.
    recruiting: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # Per market, what proves the credential; null = none needed (or, for a
    # "new" row, not decided yet):
    # {"IN": {"registers": [...], "number_label": "...", "what": "..."}, "US": {...}}
    credential_rules: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    # A "new" slug folded into another one; expert rows are repointed.
    merged_into_id: Mapped[str | None] = mapped_column(
        ForeignKey("taxonomy_expertises.id", ondelete="SET NULL"), nullable=True,
    )

    __table_args__ = (
        CheckConstraint(_one_of("status", TAXONOMY_STATUSES), name="ck_taxonomy_expertises_status"),
        Index("ix_taxonomy_expertises_domain", "domain_id"),
    )


class Expert(Base, UUIDMixin, TimestampMixin):
    """One per user. Lifecycle: onboarding → registered (finished the
    onboarding) → silver (real person verified: bookable) → gold (payout
    details verified). Internal names; clients only ever see "Verified by Wi".
    """
    __tablename__ = "experts"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True,
    )
    # From the login phone, set once: IN (+91) or US (+1). Sets currency,
    # ID documents, consent texts and credential rules.
    market: Mapped[str] = mapped_column(String(2), nullable=False)
    lifecycle: Mapped[str] = mapped_column(String(16), default="onboarding", nullable=False)
    # Synthetic experts used to exercise matching, chats and booking. Real
    # experts created by onboarding always keep the default false.
    is_dummy: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=sql_text("false"), nullable=False,
    )
    # The public page's address by name (owner, 2026-12-18): /experts/p/<public_slug>, e.g.
    # gourav-singal, or gourav-singal-2 when the name is taken. Set when the sign-up finishes
    # and kept when the name changes, so shared links keep working; the id works too.
    public_slug: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True)
    # Set = blocked (fraud / abuse): never bookable, left out of matching.
    blocked_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # From Google (basic scopes). Editable until the identity check passes.
    first_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Google account id: one Google account per expert.
    google_sub: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True)
    # The name the identity check matched. Set = the name is locked.
    verified_name: Mapped[str | None] = mapped_column(String(160), nullable=True)

    # "Tell us about you": {ideas: [...], answer, input_mode, skipped}; the
    # short v2 onboarding also keeps {main_expertise: [1-5 short texts]} and
    # v3 stores the reviewed enrichment in {details: {...}, reviewed_at}.
    about_you: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    # {headline, about, city, years_experience, expertise: [...], extras: [...]}.
    # Read and written whole by one screen; fields become columns only if
    # matching needs to filter by them.
    # The sign-up's own steps (onboarding v3, owner 2026-12-16) include
    # LinkedIn choices, enrichment/review timestamps, identity, CV and public
    # link state. See wi_expert/expert_onboarding/v3.py.
    onboarding: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    profile: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    # Hash of source + answer at the last generation: regenerating with the
    # same inputs returns the stored profile without calling the model.
    profile_inputs_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Last AI generation, and the expert's last edit of any profile field.
    profile_generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    profile_edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    silver_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gold_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # The Google account the expert connected for Calendar (block C): the only
    # one used to read busy times and write consultation events. NULL = no
    # Google. Other connections of the same user (the Wi agent's) are ignored.
    calendar_google_connection_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("google_connections.id", ondelete="SET NULL"), nullable=True,
    )

    __table_args__ = (
        CheckConstraint(_one_of("market", MARKETS), name="ck_experts_market"),
        CheckConstraint(_one_of("lifecycle", EXPERT_LIFECYCLES), name="ck_experts_lifecycle"),
        Index("ix_experts_market_lifecycle", "market", "lifecycle"),
        Index("ix_experts_updated_at", "updated_at"),
    )


class ExpertSource(Base, TimestampMixin):
    """What the AI reads to build the profile. A snapshot: disconnecting
    LinkedIn in Workspace doesn't take it away. The résumé file itself is
    never kept, only its text."""
    __tablename__ = "expert_sources"

    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experts.id", ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    linkedin_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Normalised text, at most 8,000 characters (the AI input cap).
    text: Mapped[str] = mapped_column(Text, nullable=False)
    extracted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (CheckConstraint(_one_of("kind", SOURCE_KINDS), name="ck_expert_sources_kind"),)


class ExpertOffering(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "expert_offerings"

    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experts.id", ondelete="CASCADE"), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    # Minor units: paise or cents. The currency must be the expert's market's.
    price_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)

    __table_args__ = (
        UniqueConstraint("expert_id", "duration_minutes", name="uq_expert_offerings_duration"),
        CheckConstraint("duration_minutes BETWEEN 10 AND 240", name="ck_expert_offerings_duration"),
        CheckConstraint("price_minor > 0", name="ck_expert_offerings_price"),
        CheckConstraint(_one_of("currency", CURRENCIES), name="ck_expert_offerings_currency"),
    )


class ExpertPhoto(Base):
    """The photo the expert uploaded for their page (owner, 2026-12-19): one
    per expert, replaced on each upload. A profile picture the expert chose to
    show, not an ID photo. Its own table so the bytes are never loaded with the
    expert. Served at /api/public/experts/{id}/photo; experts.avatar_url
    points there while it exists."""
    __tablename__ = "expert_photos"

    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experts.id", ondelete="CASCADE"), primary_key=True)
    # "image/jpeg", "image/png" or "image/webp", detected from the bytes.
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("now()"), nullable=False,
    )


class ExpertConsent(Base, UUIDMixin):
    """Append-only: a revocation sets revoked_at once; accepting again is a
    new row. Texts are per market, so the version is too."""
    __tablename__ = "expert_consents"

    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experts.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    market: Mapped[str] = mapped_column(String(2), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(_one_of("kind", CONSENT_KINDS), name="ck_expert_consents_kind"),
        CheckConstraint(_one_of("market", MARKETS), name="ck_expert_consents_market"),
        Index("ix_expert_consents_expert_kind", "expert_id", "kind"),
    )


class ExpertIdentityCheck(Base, UUIDMixin):
    """One row per attempt of the real-person check. Never the document
    number, photo, date of birth or address."""
    __tablename__ = "expert_identity_checks"

    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experts.id", ondelete="CASCADE"), nullable=False)
    # "ai_document", a vendor's name, or "mock" locally.
    method: Mapped[str] = mapped_column(String(32), nullable=False)
    # The vendor's reference, for its webhooks.
    provider_ref: Mapped[str | None] = mapped_column(String(128), nullable=True)
    document_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    failure: Mapped[str | None] = mapped_column(String(32), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    # The name read on the document, to audit the fuzzy match.
    matched_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("now()"), nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(_one_of("document_type", ID_DOCUMENTS), name="ck_expert_identity_checks_document"),
        CheckConstraint(_one_of("status", CHECK_STATUSES), name="ck_expert_identity_checks_status"),
        CheckConstraint(
            f"failure IS NULL OR {_one_of('failure', ID_CHECK_FAILURES)}", name="ck_expert_identity_checks_failure",
        ),
        UniqueConstraint("method", "provider_ref", name="uq_expert_identity_checks_provider_ref"),
        Index("ix_expert_identity_checks_expert_created", "expert_id", "created_at"),
    )


class ExpertExpertise(Base, UUIDMixin, TimestampMixin):
    """An expertise the AI found in the expert's profile. The credential
    status the API shows is derived from the taxonomy rule for the expert's
    market and the newest expert_credentials row."""
    __tablename__ = "expert_expertises"

    expert_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("experts.id", ondelete="CASCADE"), nullable=False)
    expertise_id: Mapped[str] = mapped_column(ForeignKey("taxonomy_expertises.id", ondelete="RESTRICT"), nullable=False)
    # How the AI names them: "Small-animal vet".
    title: Mapped[str] = mapped_column(String(60), nullable=False)
    # The profile's expertise tags this one backs.
    covers: Mapped[list[str]] = mapped_column(default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="proposed", nullable=False)
    # 1 = most important, in the order the AI gave.
    rank: Mapped[int] = mapped_column(SmallInteger, default=1, nullable=False)

    __table_args__ = (
        UniqueConstraint("expert_id", "expertise_id", name="uq_expert_expertises_expert_expertise"),
        CheckConstraint(_one_of("status", EXPERTISE_STATUSES), name="ck_expert_expertises_status"),
    )


class ExpertCredential(Base, UUIDMixin):
    """One row per submission of a registration (vet council, SEBI, CPA
    board...). The newest row is the current one; older rows are the audit
    trail. Public register data, not a personal ID number."""
    __tablename__ = "expert_credentials"

    expert_expertise_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("expert_expertises.id", ondelete="CASCADE"), nullable=False,
    )
    register: Mapped[str] = mapped_column(String(120), nullable=False)
    registration_number: Mapped[str] = mapped_column(String(60), nullable=False)
    name_on_register: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    # Why it was rejected, in plain words for the expert.
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    checked_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    checked_register_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Yearly, or when the registration expires.
    recheck_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("now()"), nullable=False,
    )

    __table_args__ = (
        CheckConstraint(_one_of("status", CREDENTIAL_STATUSES), name="ck_expert_credentials_status"),
        Index("ix_expert_credentials_expertise_created", "expert_expertise_id", "created_at"),
    )


class ExpertCredentialFile(Base):
    """A photo or PDF of the certificate, for registers our team can't look
    up online (decision log D15). Kept only while the check is pending: the
    internal result endpoint deletes it. Its own table so the bytes are never
    loaded with the credential rows."""
    __tablename__ = "expert_credential_files"

    credential_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("expert_credentials.id", ondelete="CASCADE"), primary_key=True,
    )
    # "application/pdf", "image/jpeg" or "image/png", detected from the bytes.
    content_type: Mapped[str] = mapped_column(String(64), nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=sql_text("now()"), nullable=False,
    )
