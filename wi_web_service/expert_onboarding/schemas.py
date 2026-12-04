"""Request and response bodies of /api/me/expert (the Wi Experts API
contract, §5). `In` models forbid unknown fields; in a PATCH, an omitted
field is unchanged and `null` clears a nullable one (handlers read
model_fields_set to tell them apart).
"""
import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Lifecycle = Literal["onboarding", "registered", "silver", "gold"]
NextAction = Literal[
    "connect_google", "add_source", "about_you", "review_profile", "set_offerings",
    "complete", "verify_identity", "wait_identity", "add_payout", "wait_payout", "none",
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


class AboutYouIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str = Field(max_length=6000)
    input_mode: Literal["voice", "text"] | None = None
    skipped: bool = False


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


class ExpertiseOut(BaseModel):
    domain: str
    expertise: str
    taxonomy_status: Literal["known", "new"]
    title: str
    covers: list[str]
    status: Literal["proposed", "confirmed", "not_me"]
    credential: CredentialStatus
    credential_note: str | None


class ExpertOut(BaseModel):
    id: uuid.UUID
    market: Market
    lifecycle: Lifecycle
    bookable: bool
    blocked: bool
    next_action: NextAction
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


class CreateExpertIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    consents: list[ConsentIn]


class UpdateExpertIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    identity: IdentityIn | None = None
    profile: ProfileIn | None = None
    offerings: Annotated[list[OfferingIn], Field(max_length=6)] | None = None
