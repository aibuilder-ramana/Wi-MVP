"""Reads an expert and everything the API returns about them, and derives
what the server owns: next_action, bookable, the credential status of each
expertise and the identity-check summary (contract §4, §5). Nothing here is
ever taken from the client.
"""
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import (
    Expert,
    ExpertConsent,
    ExpertCredential,
    ExpertCredentialFile,
    ExpertExpertise,
    ExpertIdentityCheck,
    ExpertOffering,
    ExpertSource,
    TaxonomyExpertise,
)
from wi_expert.config import get_settings

from . import rules
from .schemas import (
    AboutYouOut,
    ConsentOut,
    CredentialOut,
    CredentialRule,
    ExpertiseOut,
    ExpertOut,
    ExpertSummaryOut,
    FeaturesOut,
    IdentityCheckOut,
    IdentityOut,
    LinkedInCandidateOut,
    LinkOut,
    OfferingOut,
    OnboardingOut,
    PriceSuggestion,
    PricingOut,
    ProfileOut,
    SourceOut,
)

ID_CHECK_ATTEMPTS_PER_DAY = 3
logger = logging.getLogger("wi_expert.expert_onboarding.state")


@dataclass
class ExpertBundle:
    expert: Expert
    source: ExpertSource | None
    offerings: list[ExpertOffering]
    consents: list[ExpertConsent]
    checks: list[ExpertIdentityCheck]                 # newest first
    expertises: list[tuple[ExpertExpertise, TaxonomyExpertise, ExpertCredential | None]]
    # Current credentials that carry a certificate file (decision log D15).
    credential_files: frozenset[uuid.UUID] = frozenset()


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
    files: frozenset[uuid.UUID] = frozenset()
    if latest:
        files = frozenset((await session.execute(
            select(ExpertCredentialFile.credential_id)
            .where(ExpertCredentialFile.credential_id.in_([c.id for c in latest.values()]))
        )).scalars().all())
    return ExpertBundle(
        expert=expert,
        source=await session.get(ExpertSource, expert.id),
        offerings=list(offerings),
        consents=list(consents),
        checks=list(checks),
        expertises=[(e, t, latest.get(e.id)) for e, t in rows],
        credential_files=files,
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


def _next_action_v2(b: ExpertBundle) -> str:
    """The short, Google-only flow (D42): no twin, no identity, no payouts.
    Any lifecycle other than onboarding is done: never verify/add_payout."""
    e = b.expert
    if e.lifecycle != "onboarding":
        return "none"
    if b.source is None:
        return "add_source"
    about = e.about_you or {}
    # v2 no longer asks "Tell us about you": the expert names their main
    # expertise instead. An answer given before the change still counts.
    if not about.get("answer") and not (about.get("skipped") and about.get("main_expertise")):
        return "main_expertise"
    if e.profile is None:
        return "review_profile"
    if not b.offerings:
        return "set_offerings"
    return "complete"


def v3_on() -> bool:
    app = get_settings().app
    return app.expert_onboarding_v2_enabled and app.expert_onboarding_v3_enabled


def terms_accepted(b: ExpertBundle) -> bool:
    accepted = active_consents(b)
    return all(
        (c := accepted.get(kind)) is not None and c.version == rules.CURRENT_CONSENTS[b.expert.market][kind]
        for kind in ("terms", "privacy_notice"))


# What the one search (the enrichment) left behind: cleared when an input to it changes.
SEARCH_RESULT_FLAGS = ("enrichment_attempted_at", "about_you_reviewed_at", "links_reviewed_at")


def without_search(onboarding: dict[str, Any] | None) -> dict[str, Any]:
    """The onboarding with the search to run again (owner, 2026-12-18: an expert can go Back
    and change their CV, LinkedIn or websites; what the search found must follow)."""
    return {k: v for k, v in (onboarding or {}).items() if k not in SEARCH_RESULT_FLAGS}


def _next_action_v3(b: ExpertBundle) -> str:
    """The sign-up after Google (owner, 2026-12-18): name and city, the CV, LinkedIn
    (guessed from the CV, then confirmed, picked, pasted or skipped), the expert's own
    websites, then ONE search with all of it (the enrichment), the review of what it
    found, the links it found, expertise and terms. Prices come later, in the dashboard.
    Each step is a flag, so a sign-up that stopped carries on where it stopped."""
    e = b.expert
    if e.lifecycle != "onboarding":
        return "none"
    ob = e.onboarding or {}
    steps: list[tuple[bool, str]] = [
        (bool(ob.get("identity_confirmed_at")), "confirm_identity"),
        (b.source is not None or bool(ob.get("cv_skipped")), "add_cv"),
        (bool(ob.get("linkedin_answered_at")), "linkedin"),
        (bool(ob.get("websites_answered_at")), "add_websites"),
        (bool(ob.get("enrichment_attempted_at")), "enrich_about_you"),
        (bool(ob.get("about_you_reviewed_at")), "review_about_you"),
        (bool(ob.get("links_reviewed_at")), "review_links"),
        (any(row.status == "confirmed" for row, _, _ in b.expertises), "choose_expertise"),
        (terms_accepted(b), "accept_terms"),
    ]
    return next((action for done, action in steps if not done), "complete")


def next_action(b: ExpertBundle) -> str:
    """The next step, in onboarding order. The front routes with it."""
    if v3_on():
        return _next_action_v3(b)
    if get_settings().app.expert_onboarding_v2_enabled:
        return _next_action_v2(b)
    return _next_action_v1(b)


def _next_action_v1(b: ExpertBundle) -> str:
    """The first onboarding (phone, identity check, payouts)."""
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
    if get_settings().app.expert_onboarding_v2_enabled:
        # D42: finishing v2 verifies the expert for every expertise; the
        # taxonomy review and the credentials keep existing outside the flow.
        return "not_required"
    if taxonomy.status == "new" and taxonomy.credential_rules is None:
        return "unclassified"
    if not (taxonomy.credential_rules or {}).get(b.expert.market):
        return "not_required"
    return credential.status if credential else "missing"


# Credential statuses that let Wi put an expert forward for an expertise
# (user-to-experts R12): nothing to prove, or proven and checked by our team.
OFFERABLE_CREDENTIALS = frozenset({"not_required", "verified"})


def offerable(b: ExpertBundle, expertise_id: str) -> bool:
    """R12: the expert has confirmed this expertise and it needs no credential
    or has a verified one. Reads the same derived status the API shows."""
    return any(
        x.expertise_id == expertise_id and x.status == "confirmed"
        and credential_status(b, t, c) in OFFERABLE_CREDENTIALS
        for x, t, c in b.expertises
    )


def credential_rule(market: str, taxonomy: TaxonomyExpertise) -> CredentialRule | None:
    """The rule shown to the expert. Rules are written through the internal
    taxonomy API (validated); a malformed hand-edited row is logged and left
    out rather than breaking every GET of its experts. The credential status
    still reads it as required."""
    rule = (taxonomy.credential_rules or {}).get(market)
    if not rule:
        return None
    try:
        return CredentialRule.model_validate(rule)
    except ValidationError:
        logger.warning("malformed credential rule", extra={"expertise": taxonomy.id, "market": market})
        return None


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


def _links(raw: Any) -> list[LinkOut]:
    return [LinkOut(url=str(x.get("url", "")), label=str(x.get("label", "")), title=str(x.get("title", "")))
            for x in raw or [] if isinstance(x, dict) and x.get("url")]


def _onboarding_out(ob: dict[str, Any] | None) -> OnboardingOut:
    ob = ob or {}
    return OnboardingOut(city=str(ob.get("city") or ""), identity_confirmed=bool(ob.get("identity_confirmed_at")),
                         linkedin_answered=bool(ob.get("linkedin_answered_at")),
                         has_linkedin=bool(ob.get("has_linkedin")),
                         linkedin_url=str(ob.get("linkedin_url") or ""),
                         cv_skipped=bool(ob.get("cv_skipped")), links_found=_links(ob.get("links_found")),
                         enrichment_attempted=bool(ob.get("enrichment_attempted_at")),
                         about_you_reviewed=bool(ob.get("about_you_reviewed_at")),
                         links=_links(ob.get("links")), links_reviewed=bool(ob.get("links_reviewed_at")),
                         linkedin_guessed=bool(ob.get("linkedin_guessed_at")),
                         linkedin_candidates=[LinkedInCandidateOut.model_validate(c)
                                              for c in ob.get("linkedin_candidates") or [] if isinstance(c, dict)],
                         linkedin_source=str(ob.get("linkedin_source") or ""),
                         websites=_links(ob.get("websites")), websites_answered=bool(ob.get("websites_answered_at")))


def to_out(b: ExpertBundle) -> ExpertOut:
    e = b.expert
    profile = e.profile
    action = next_action(b)
    v2 = get_settings().app.expert_onboarding_v2_enabled
    return ExpertOut(
        id=e.id,
        market=e.market,  # type: ignore[arg-type]  # check constraint
        lifecycle=e.lifecycle,  # type: ignore[arg-type]
        bookable=bookable(b),
        blocked=e.blocked_reason is not None,
        next_action=action,  # type: ignore[arg-type]
        onboarding=_onboarding_out(e.onboarding) if v3_on() else None,
        public_slug=e.public_slug,
        features=FeaturesOut(
            onboarding_v2=v2,
            onboarding_v3=v3_on(),
            twin_training=get_settings().app.expert_twin_training_enabled,
            calendar=get_settings().app.expert_calendar_enabled,
            sources=get_settings().app.expert_twin_sources_enabled,
            google_calendar=(get_settings().app.expert_google_calendar_enabled
                             and get_data_access_settings().feature_flags.google_connectors_enabled),
        ),
        identity=IdentityOut(first_name=e.first_name, last_name=e.last_name, email=e.email, avatar_url=e.avatar_url)
        if e.first_name and e.email else None,
        source=SourceOut(
            kind=b.source.kind,  # type: ignore[arg-type]
            linkedin_url=b.source.linkedin_url,
            file_name=b.source.file_name,
            text_chars=len(b.source.text),
            updated_at=b.source.updated_at,
        ) if b.source else None,
        about_you=AboutYouOut(
            ideas=[str(idea) for idea in e.about_you.get("ideas", [])],
            answer=str(e.about_you.get("answer", "")),
            input_mode=e.about_you.get("input_mode"),
            skipped=bool(e.about_you.get("skipped", False)),
            main_expertise=[str(item) for item in e.about_you.get("main_expertise", [])],
            details=e.about_you.get("details") if isinstance(e.about_you.get("details"), dict) else None,
            reviewed=bool((e.onboarding or {}).get("about_you_reviewed_at")),
        ) if e.about_you else None,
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
                credential_rule=credential_rule(e.market, t),
                submitted=CredentialOut(
                    register_name=c.register, registration_number=c.registration_number,
                    name_on_register=c.name_on_register, has_file=c.id in b.credential_files,
                    submitted_at=c.created_at,
                ) if c else None,
            )
            for x, t, c in b.expertises
        ],
        linkedin_guesses=(rules.linkedin_guesses(e.first_name, e.last_name)
                          if v2 and action == "add_source" else []),
    )


def active_consents(b: ExpertBundle) -> dict[str, ExpertConsent]:
    """The accepted, not revoked consent of each kind (newest)."""
    out: dict[str, ExpertConsent] = {}
    for c in b.consents:
        if c.revoked_at is None:
            out[c.kind] = c
    return out
