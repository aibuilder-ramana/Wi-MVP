"""Reads an expert and everything the API returns about them, and derives
what the server owns: next_action, bookable, the credential status of each
expertise and the identity-check summary (contract §4, §5). Nothing here is
ever taken from the client.
"""
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import (
    Expert,
    ExpertConsent,
    ExpertCredential,
    ExpertExpertise,
    ExpertIdentityCheck,
    ExpertOffering,
    ExpertSource,
    TaxonomyExpertise,
)

from . import rules
from .schemas import (
    AboutYouOut,
    ConsentOut,
    ExpertiseOut,
    ExpertOut,
    ExpertSummaryOut,
    IdentityCheckOut,
    IdentityOut,
    OfferingOut,
    PriceSuggestion,
    PricingOut,
    ProfileOut,
    SourceOut,
)

ID_CHECK_ATTEMPTS_PER_DAY = 3


@dataclass
class ExpertBundle:
    expert: Expert
    source: ExpertSource | None
    offerings: list[ExpertOffering]
    consents: list[ExpertConsent]
    checks: list[ExpertIdentityCheck]                 # newest first
    expertises: list[tuple[ExpertExpertise, TaxonomyExpertise, ExpertCredential | None]]


async def load(session: AsyncSession, expert: Expert) -> ExpertBundle:
    offerings = (await session.execute(
        select(ExpertOffering).where(ExpertOffering.expert_id == expert.id).order_by(ExpertOffering.duration_minutes)
    )).scalars().all()
    consents = (await session.execute(
        select(ExpertConsent).where(ExpertConsent.expert_id == expert.id).order_by(ExpertConsent.accepted_at)
    )).scalars().all()
    checks = (await session.execute(
        select(ExpertIdentityCheck).where(ExpertIdentityCheck.expert_id == expert.id)
        .order_by(ExpertIdentityCheck.created_at.desc())
    )).scalars().all()
    rows = (await session.execute(
        select(ExpertExpertise, TaxonomyExpertise)
        .join(TaxonomyExpertise, TaxonomyExpertise.id == ExpertExpertise.expertise_id)
        .where(ExpertExpertise.expert_id == expert.id)
        .order_by(ExpertExpertise.rank)
    )).all()
    latest: dict[uuid.UUID, ExpertCredential] = {}
    if rows:
        credentials = (await session.execute(
            select(ExpertCredential)
            .where(ExpertCredential.expert_expertise_id.in_([row[0].id for row in rows]))
            .order_by(ExpertCredential.created_at)
        )).scalars().all()
        latest = {c.expert_expertise_id: c for c in credentials}   # newest wins
    return ExpertBundle(
        expert=expert,
        source=await session.get(ExpertSource, expert.id),
        offerings=list(offerings),
        consents=list(consents),
        checks=list(checks),
        expertises=[(e, t, latest.get(e.id)) for e, t in rows],
    )


# --- Derived state ----------------------------------------------------------

def profile_complete(profile: dict[str, Any] | None) -> bool:
    """Every ProfileOut limit holds (contract §5.5)."""
    if not profile:
        return False
    try:
        tags_ok = all(1 <= len(str(t).strip()) <= 40 for t in [*profile["expertise"], *profile.get("extras", [])])
        years = profile.get("years_experience")
        return (
            2 <= len(profile["headline"].strip()) <= 80
            and 40 <= len(profile["about"].strip()) <= 2000
            and 1 <= len(profile["city"].strip()) <= 80
            and (years is None or 0 <= years <= 70)
            and 1 <= len(profile["expertise"]) <= 10
            and len(profile.get("extras", [])) <= 8
            and tags_ok
        )
    except (KeyError, AttributeError, TypeError):
        return False


def bookable(b: ExpertBundle) -> bool:
    e = b.expert
    return (
        e.lifecycle in ("silver", "gold")
        and e.blocked_reason is None
        and profile_complete(e.profile)
        and bool(b.offerings)
    )


def next_action(b: ExpertBundle) -> str:
    """The next step, in onboarding order. The front routes with it."""
    e = b.expert
    if e.lifecycle == "onboarding":
        if not (e.first_name and e.email):
            return "connect_google"
        if b.source is None:
            return "add_source"
        # Ideas alone don't finish the step: an answer, or skipping it, does.
        if not e.about_you or not (e.about_you.get("answer") or e.about_you.get("skipped")):
            return "about_you"
        if e.profile is None:
            return "review_profile"
        if not b.offerings:
            return "set_offerings"
        return "complete"
    if e.lifecycle == "registered":
        return "wait_identity" if b.checks and b.checks[0].status == "pending" else "verify_identity"
    if e.lifecycle == "silver":
        # Payouts are arranged by hand in v1 (decision log D9); the payout
        # account API comes later.
        return "add_payout"
    return "none"


def credential_status(b: ExpertBundle, taxonomy: TaxonomyExpertise, credential: ExpertCredential | None) -> str:
    if taxonomy.status == "new" and taxonomy.credential_rules is None:
        return "unclassified"
    if not (taxonomy.credential_rules or {}).get(b.expert.market):
        return "not_required"
    return credential.status if credential else "missing"


def identity_check(b: ExpertBundle) -> IdentityCheckOut:
    since = datetime.now(UTC) - timedelta(hours=24)
    failed = sum(1 for c in b.checks if c.status == "failed" and c.created_at >= since)
    latest = b.checks[0] if b.checks else None
    return IdentityCheckOut(
        status=latest.status if latest else "none",  # type: ignore[arg-type]  # check constraint
        document=latest.document_type if latest else None,
        failure=latest.failure if latest else None,
        attempts_left=max(0, ID_CHECK_ATTEMPTS_PER_DAY - failed),
        checked_at=latest.completed_at if latest else None,
    )


def pricing(market: str) -> PricingOut:
    currency = rules.CURRENCY[market]
    return PricingOut(
        currency=currency,   # type: ignore[arg-type]  # INR / USD by construction
        hourly_minor=rules.HOURLY_MINOR[currency],
        suggestions=[
            PriceSuggestion(duration_minutes=m, price_minor=rules.suggested_price_minor(m, currency))
            for m in rules.SUGGESTED_DURATIONS
        ],
    )


# --- Serialization ------------------------------------------------------------

def summary(b: ExpertBundle) -> ExpertSummaryOut:
    return ExpertSummaryOut(
        id=b.expert.id, lifecycle=b.expert.lifecycle,  # type: ignore[arg-type]  # check constraint
        bookable=bookable(b), next_action=next_action(b),  # type: ignore[arg-type]
    )


def to_out(b: ExpertBundle) -> ExpertOut:
    e = b.expert
    profile = e.profile
    return ExpertOut(
        id=e.id,
        market=e.market,  # type: ignore[arg-type]  # check constraint
        lifecycle=e.lifecycle,  # type: ignore[arg-type]
        bookable=bookable(b),
        blocked=e.blocked_reason is not None,
        next_action=next_action(b),  # type: ignore[arg-type]
        identity=IdentityOut(first_name=e.first_name, last_name=e.last_name, email=e.email, avatar_url=e.avatar_url)
        if e.first_name and e.email else None,
        source=SourceOut(
            kind=b.source.kind,  # type: ignore[arg-type]
            linkedin_url=b.source.linkedin_url,
            file_name=b.source.file_name,
            text_chars=len(b.source.text),
            updated_at=b.source.updated_at,
        ) if b.source else None,
        about_you=AboutYouOut(**e.about_you) if e.about_you else None,
        profile=ProfileOut(
            headline=profile["headline"], about=profile["about"], city=profile["city"],
            years_experience=profile.get("years_experience"), expertise=profile["expertise"],
            extras=profile.get("extras", []), generated_at=e.profile_generated_at, edited_at=e.profile_edited_at,
        ) if profile else None,
        offerings=[
            OfferingOut(id=o.id, duration_minutes=o.duration_minutes, price_minor=o.price_minor,
                        currency=o.currency)  # type: ignore[arg-type]
            for o in b.offerings
        ],
        pricing=pricing(e.market),
        identity_check=identity_check(b),
        created_at=e.created_at,
        registered_at=e.registered_at,
        silver_at=e.silver_at,
        gold_at=e.gold_at,
        consents=[
            ConsentOut(kind=c.kind, version=c.version, accepted_at=c.accepted_at,  # type: ignore[arg-type]
                       revoked_at=c.revoked_at)
            for c in b.consents
        ],
        expertises=[
            ExpertiseOut(
                domain=t.domain_id, expertise=t.id, taxonomy_status=t.status,  # type: ignore[arg-type]
                title=x.title, covers=x.covers, status=x.status,  # type: ignore[arg-type]
                credential=credential_status(b, t, c),  # type: ignore[arg-type]
                credential_note=c.note if c and c.status == "rejected" else None,
            )
            for x, t, c in b.expertises
        ],
    )


def active_consents(b: ExpertBundle) -> dict[str, ExpertConsent]:
    """The accepted, not revoked consent of each kind (newest)."""
    out: dict[str, ExpertConsent] = {}
    for c in b.consents:
        if c.revoked_at is None:
            out[c.kind] = c
    return out
