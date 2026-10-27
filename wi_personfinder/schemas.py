"""Stable agent-facing request/response contract for PersonFinder."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class FindPeopleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request: str = Field(min_length=1, max_length=2000)
    conversation_context: dict[str, Any] | None = None
    max_results: int = Field(default=3, ge=1, le=3)


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: Literal["gmail", "calendar"]
    reference_id: str
    observed_at: datetime | None = None


class Relationship(BaseModel):
    model_config = ConfigDict(extra="forbid")

    last_interaction: datetime | None = None
    frequency: Literal["low", "medium", "high"]


class PersonMatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str
    match_score: float = Field(ge=0.0, le=1.0)
    reasons: list[str] = Field(default_factory=list, max_length=3)
    relationship: Relationship
    evidence: list[Evidence] = Field(default_factory=list, max_length=5)


class FindPeopleResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["matched", "no_match", "no_data", "temporarily_unavailable"]
    matches: list[PersonMatch] = Field(default_factory=list)
