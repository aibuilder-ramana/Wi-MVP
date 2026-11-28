"""The service's HTTP contract. Callers depend on this JSON shape only; they
do not import this package (tests_e2e checks the agent's client against it).

The request carries no user id and no phone number. A classification that
fails is still a 200 response, with a status other than "ok" and the band
"unknown".
"""
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_PROMPT_CHARS = 2000
MAX_CONTEXT_MESSAGES = 2
MAX_CONTEXT_CHARS = 500

Status = Literal["ok", "timeout", "provider_error", "invalid_output", "breaker_open"]
Band = Literal["critical", "uncertain", "non_critical", "unknown"]


class ContextMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user"]
    text: str = Field(min_length=1, max_length=MAX_CONTEXT_CHARS)


class ClassifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: uuid.UUID
    classifier: Literal["criticality"] = "criticality"
    prompt: str = Field(min_length=1, max_length=MAX_PROMPT_CHARS)
    # Earlier user-written messages, oldest first.
    context: list[ContextMessage] = Field(default_factory=list, max_length=MAX_CONTEXT_MESSAGES)


class ClassifyResponse(BaseModel):
    # "model" is a plain field here, not pydantic's own model_* namespace.
    model_config = ConfigDict(protected_namespaces=())

    request_id: uuid.UUID
    status: Status
    band: Band
    score: float | None = None
    signals: dict[str, float] = Field(default_factory=dict)
    config_version: str
    model: str | None = None
    latency_ms: int
