"""Request and response bodies of /api/me/expert (the Wi Experts API
contract, §5). `In` models forbid unknown fields; in a PATCH, an omitted
field is unchanged and `null` clears a nullable one (handlers read
model_fields_set to tell them apart).
"""
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Lifecycle = Literal["onboarding", "registered", "silver", "gold"]
NextAction = Literal[
    "connect_google", "add_source", "about_you", "main_expertise", "review_profile", "set_offerings",
    "complete", "verify_identity", "wait_identity", "add_payout", "wait_payout", "none",
    # v3 (the sign-up canvas): name and city, CV or not, links, expertise, terms
    "linkedin", "add_cv", "enrich_about_you", "review_about_you", "confirm_identity", "review_links",
    "choose_expertise", "accept_terms", "add_websites",
]
Market = Literal["IN", "US"]
Currency = Literal["INR", "USD"]
ConsentKind = Literal["terms", "privacy_notice", "id_check", "voice"]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class ExpertSummaryOut(BaseModel):
    """Added to GET /api/me as `expert` (null if none)."""
    id: uuid.UUID
    lifecycle: Lifecycle
    bookable: bool
    next_action: NextAction


class IdentityOut(BaseModel):
    first_name: str
    last_name: str | None
    email: str
    avatar_url: str | None


class IdentityIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    first_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    last_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] | None = None


class SourceOut(BaseModel):
    kind: Literal["linkedin", "resume"]
    linkedin_url: str | None
    file_name: str | None
    text_chars: int
    updated_at: datetime


class SourceIn(BaseModel):
    """PUT /api/me/expert/source. The résumé has its own multipart route."""
    model_config = ConfigDict(extra="forbid")
    kind: Literal["linkedin"]
    linkedin_url: str = Field(max_length=512)


class AboutYouOut(BaseModel):
    ideas: list[str]
    answer: str
    input_mode: Literal["voice", "text"] | None
    skipped: bool
    main_expertise: list[str] = Field(default_factory=list)   # v2: named after skipping About you
    details: dict[str, Any] | None = None
    reviewed: bool = False


class AboutYouIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str = Field(max_length=6000)
    input_mode: Literal["voice", "text"] | None = None
    skipped: bool = False


class LinkedInChoiceIn(BaseModel):
    """The optional LinkedIn step in v3. A person may say yes and still skip the URL.
    `source`: how the URL came - read from the CV, picked from our guesses, or pasted."""
    model_config = ConfigDict(extra="forbid")
    has_linkedin: bool
    linkedin_url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=512)] = ""
    source: Literal["cv", "picked", "pasted"] = "pasted"



AboutYouItem = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class AboutYouLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=512,
                                          pattern=r"^https?://[^\s/$.?#].[^\s]*$")]
    label: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] = ""
    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""


class EnrichedAboutYouIn(BaseModel):
    """Structured, editable evidence gathered during the v3 enrichment step."""
    model_config = ConfigDict(extra="forbid")
    summary: Annotated[str, StringConstraints(strip_whitespace=True, max_length=6000)] = ""
    headline: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    location: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    experience: Annotated[list[AboutYouItem], Field(max_length=20)] = Field(default_factory=list)
    education: Annotated[list[AboutYouItem], Field(max_length=20)] = Field(default_factory=list)
    skills: Annotated[list[AboutYouItem], Field(max_length=50)] = Field(default_factory=list)
    certifications: Annotated[list[AboutYouItem], Field(max_length=20)] = Field(default_factory=list)
    public_profiles: Annotated[list[AboutYouLinkIn], Field(max_length=10)] = Field(default_factory=list)


MainExpertiseItem = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class MainExpertiseIn(BaseModel):
    """PUT /api/me/expert/main-expertise (D42): one to five short items, no
    blanks and no repeats (case-insensitive)."""
    model_config = ConfigDict(extra="forbid")
    items: Annotated[list[MainExpertiseItem], Field(min_length=1, max_length=5)]

    @field_validator("items")
    @classmethod
    def _no_repeats(cls, items: list[str]) -> list[str]:
        folded = [item.casefold() for item in items]
        if len(folded) != len(set(folded)):
            raise ValueError("main expertise items must be unique")
        return items


class OwnExpertiseIn(BaseModel):
    """An area the expert types in themselves (owner, 2026-12-18)."""
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=2, max_length=60)


class ExpertiseStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["confirmed", "not_me"]


class ProfileOut(BaseModel):
    headline: str
    about: str
    city: str
    years_experience: int | None
    expertise: list[str]
    extras: list[str]
    generated_at: datetime | None
    edited_at: datetime | None


class ProfileIn(BaseModel):
    """Same limits as a complete profile (contract §5.5)."""
    model_config = ConfigDict(extra="forbid")
    headline: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)] | None = None
    about: Annotated[str, StringConstraints(strip_whitespace=True, min_length=40, max_length=2000)] | None = None
    city: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] | None = None
    years_experience: Annotated[int, Field(ge=0, le=70)] | None = None
    expertise: Annotated[list[Tag], Field(min_length=1, max_length=10)] | None = None
    extras: Annotated[list[Tag], Field(max_length=8)] | None = None


class OfferingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    duration_minutes: int = Field(ge=10, le=240)
    price_minor: int
    currency: Currency


class OfferingOut(OfferingIn):
    id: uuid.UUID


class PriceSuggestion(BaseModel):
    duration_minutes: int
    price_minor: int


class PricingOut(BaseModel):
    currency: Currency
    hourly_minor: int
    suggestions: list[PriceSuggestion]


class IdentityCheckOut(BaseModel):
    status: Literal["none", "pending", "verified", "failed"]
    document: str | None
    failure: str | None
    attempts_left: int
    checked_at: datetime | None


class ConsentOut(BaseModel):
    kind: ConsentKind
    version: str
    accepted_at: datetime
    revoked_at: datetime | None


class ConsentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: ConsentKind
    version: str = Field(max_length=32)


class ConsentChangeIn(BaseModel):
    """POST /api/me/expert/consents: accept a text (`version`) or revoke one."""
    model_config = ConfigDict(extra="forbid")
    kind: ConsentKind
    version: str | None = Field(default=None, max_length=32)
    revoke: bool = False


CredentialStatus = Literal["not_required", "missing", "pending", "verified", "rejected", "unclassified"]


class CredentialRule(BaseModel):
    """What proves an expertise's credential in one market (contract §5.11)."""
    model_config = ConfigDict(extra="forbid")
    registers: Annotated[list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]],
                         Field(min_length=1, max_length=10)]
    number_label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)]
    what: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=300)]
    # The register can't be looked up online, so the expert may upload the
    # certificate (decision log D15). False for every launch rule.
    file_accepted: bool = False


class CredentialIn(BaseModel):
    """PUT .../expertises/{expertise}/credential (decision log D15): the
    register and the public registration number, not a personal ID."""
    model_config = ConfigDict(extra="forbid")
    register_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    registration_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    name_on_register: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None


class CredentialOut(BaseModel):
    """What the expert sent for the current check, so the front can show it."""
    register_name: str
    registration_number: str
    name_on_register: str | None
    has_file: bool
    submitted_at: datetime


class ExpertiseOut(BaseModel):
    domain: str
    expertise: str
    taxonomy_status: Literal["known", "new"]
    title: str
    covers: list[str]
    status: Literal["proposed", "confirmed", "not_me"]
    credential: CredentialStatus
    credential_note: str | None
    credential_rule: CredentialRule | None = None   # what proves it in the expert's market
    submitted: CredentialOut | None = None


class LinkOut(BaseModel):
    url: str
    label: str
    title: str = ""


class LinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=512,
                                          pattern=r"^https?://[^\s/$.?#].[^\s]*$")]
    label: Annotated[str, StringConstraints(strip_whitespace=True, max_length=40)] = ""
    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""


class LinksIn(BaseModel):
    """PUT /api/me/expert/links: the links the expert keeps (v3)."""
    model_config = ConfigDict(extra="forbid")
    links: Annotated[list[LinkIn], Field(max_length=10)]


class WebsitesIn(BaseModel):
    """PUT /api/me/expert/websites: the expert's own sites (clinic page, personal site), before the search."""
    model_config = ConfigDict(extra="forbid")
    links: Annotated[list[LinkIn], Field(max_length=10)]


class IdentityConfirmIn(BaseModel):
    """PUT /api/me/expert/identity: "Nice to meet you, <name>" confirmed or edited (v3)."""
    model_config = ConfigDict(extra="forbid")
    first_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    last_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] = ""
    city: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]


class LinkedInCandidateOut(BaseModel):
    url: str
    name: str = ""
    headline: str = ""
    source: str = "search"      # "cv": written in the CV; "search": the LinkedIn-only search
    match: str = "possible"     # "strong" | "possible"


class OnboardingOut(BaseModel):
    """The sign-up's own steps (v3)."""
    city: str
    identity_confirmed: bool
    linkedin_answered: bool
    has_linkedin: bool
    linkedin_url: str
    cv_skipped: bool
    enrichment_attempted: bool
    about_you_reviewed: bool
    links_found: list[LinkOut]
    links: list[LinkOut]
    links_reviewed: bool
    # The LinkedIn guess (2026-12-18): read from the CV, else one LinkedIn-only search, ranked
    # against the CV. Empty until asked; the expert confirms, picks, pastes or skips.
    linkedin_guessed: bool = False
    linkedin_candidates: list[LinkedInCandidateOut] = Field(default_factory=list)
    linkedin_source: str = ""
    websites: list[LinkOut] = Field(default_factory=list)
    websites_answered: bool = False


class FeaturesOut(BaseModel):
    """The flags the front needs to place the optional screens (X10)."""
    onboarding_v2: bool     # EXPERT_ONBOARDING_V2_ENABLED: the short, Google-only onboarding (D42)
    onboarding_v3: bool = False  # EXPERT_ONBOARDING_V3_ENABLED: the sign-up canvas (owner, 2026-12-16)
    twin_training: bool
    calendar: bool          # EXPERT_CALENDAR_ENABLED: the four-tab bar and Calendar (D29/D30)
    sources: bool           # EXPERT_TWIN_SOURCES_ENABLED: "Add a source" in the Twin menu
    google_calendar: bool   # EXPERT_GOOGLE_CALENDAR_ENABLED and FEATURE_GOOGLE_CONNECTORS_ENABLED: offer Google Calendar


class ExpertOut(BaseModel):
    id: uuid.UUID
    market: Market
    lifecycle: Lifecycle
    bookable: bool
    blocked: bool
    next_action: NextAction
    features: FeaturesOut
    identity: IdentityOut | None
    source: SourceOut | None
    about_you: AboutYouOut | None
    profile: ProfileOut | None
    offerings: list[OfferingOut]
    pricing: PricingOut
    identity_check: IdentityCheckOut
    payout_account: None = None   # reserved: payouts are arranged by hand in v1
    created_at: datetime
    registered_at: datetime | None
    silver_at: datetime | None
    gold_at: datetime | None
    consents: list[ConsentOut]
    expertises: list[ExpertiseOut]
    linkedin_guesses: list[str] = Field(default_factory=list)   # v2, only while add_source
    # The public page by name, /experts/p/<public_slug> (2026-12-18); None until signed up.
    public_slug: str | None = None
    onboarding: OnboardingOut | None = None


class CreateExpertIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consents: list[ConsentIn]


class ExpertSigninIn(BaseModel):
    """POST /internal/experts/signin: the Google callback in wi-web-service
    creates the expert side (D42). The caller is authenticated with the
    service token; `user_id` is the account it resolved."""
    model_config = ConfigDict(extra="forbid")
    user_id: uuid.UUID
    google_connection_id: uuid.UUID
    tz: str | None = Field(default=None, max_length=64)
    # None in v3: the terms are accepted at the end of the sign-up, not here.
    terms_version: str | None = Field(default=None, max_length=32)
    first_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    last_name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] | None = None
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=320)]
    avatar_url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
    google_sub: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class UpdateExpertIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    identity: IdentityIn | None = None
    profile: ProfileIn | None = None
    offerings: Annotated[list[OfferingIn], Field(max_length=6)] | None = None


# --- Internal (our team, X-Service-Token) -----------------------------------

class TaxonomyExpertiseOut(BaseModel):
    id: str
    domain: str
    name: str
    describe: str
    status: Literal["known", "new"]
    recruiting: bool
    credential_rules: dict[str, CredentialRule] | None
    merged_into: str | None
    experts: int                  # how many experts have it (any status but not_me)


class TaxonomyExpertiseIn(BaseModel):
    """PUT /internal/taxonomy/expertises/{expertise}: the review (decision
    log D14). Omitted = unchanged. `credential_rules` replaces the whole map;
    a market left out (or null for all) needs no credential there."""
    model_config = ConfigDict(extra="forbid")
    status: Literal["known", "new"] | None = None
    domain: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=64)] | None = None
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)] | None = None
    describe: Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)] | None = None
    recruiting: bool | None = None
    credential_rules: dict[Market, CredentialRule] | None = None


class MergeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    into: str = Field(min_length=2, max_length=64)


class CredentialResultIn(BaseModel):
    """POST /internal/experts/{id}/expertises/{expertise}/credential."""
    model_config = ConfigDict(extra="forbid")
    result: Literal["verified", "rejected"]
    checked_by: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
    checked_register_url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=512)] | None = None


class CredentialReviewOut(BaseModel):
    """One row of the review queue: what our team needs to look it up."""
    expert_id: uuid.UUID
    expert_name: str | None
    market: Market
    expertise: str
    title: str
    register_name: str
    registration_number: str
    name_on_register: str | None
    has_file: bool
    submitted_at: datetime
    rule: CredentialRule | None
