"""Request and response types of /api/me/expert/twin (X04).

Everything the training UI needs; the model-facing grounding values are the
same strings the engine emits ("sources", "teaching", "general").
"""
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Grounding = Literal["sources", "teaching", "general"]
CorrectionOrigin = Literal["train_pick", "train_challenge", "chat_correct"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class QuestionOut(BaseModel):
    id: str
    text: str


class QuestionsOut(BaseModel):
    questions: list[QuestionOut]
    # The "What it knows" counter: rules + examples + kept points.
    count: int = 0


class AnswersIn(_In):
    question_id: str = Field(min_length=1, max_length=64)


class AnswerOut(BaseModel):
    id: str
    text: str
    grounding: Grounding


class AnswersOut(BaseModel):
    answers: list[AnswerOut]


class PickIn(_In):
    question_id: str = Field(min_length=1, max_length=64)
    # Empty when every answer is wrong (the expert then tells the right one).
    correct: list[str] = Field(default_factory=list, max_length=3)
    best: str | None = Field(default=None, max_length=64)


class PickOut(BaseModel):
    example_id: str | None
    needs_correction: bool


class ChallengeIn(_In):
    question: str = Field(min_length=1, max_length=2_000)
    client_id: str = Field(min_length=1, max_length=64)


class ChallengeOut(BaseModel):
    challenge_id: str
    question: str
    text: str
    grounding: Grounding
    used_source_ids: list[str]


class VerdictIn(_In):
    challenge_id: str = Field(min_length=1, max_length=8_000)
    client_id: str = Field(min_length=1, max_length=64)
    ok: bool
    stars: int | None = Field(default=None, ge=1, le=5)


class VerdictOut(BaseModel):
    example_id: str | None
    needs_correction: bool


class CorrectIn(_In):
    question: str = Field(min_length=1, max_length=2_000)
    wrong_answer: str | None = Field(default=None, max_length=4_000)
    right_answer: str = Field(min_length=1, max_length=4_000)
    why: str | None = Field(default=None, max_length=4_000)
    origin: CorrectionOrigin
    client_id: str = Field(min_length=1, max_length=64)
    chat_message_id: str | None = None
    question_id: str | None = Field(default=None, max_length=64)
    # When the correction comes from a drifted fixed-test card.
    test_run_id: str | None = Field(default=None, max_length=64)


class ConflictOut(BaseModel):
    source_id: str
    title: str | None
    snippet: str


class CorrectOut(BaseModel):
    example_id: str
    proposed_rule: str | None
    conflicts: list[ConflictOut]


class SourceCreateIn(_In):
    url: str = Field(min_length=1, max_length=2_048)
    role: Literal["own", "reference"]


class SourceReviewIn(_In):
    kept: list[str] = Field(default_factory=list, max_length=20)
    dropped: list[str] = Field(default_factory=list, max_length=20)


class RuleIn(_In):
    text: str = Field(min_length=1, max_length=300)
    example_id: str | None = None


class RulePatch(_In):
    text: str = Field(min_length=1, max_length=300)


class RuleOut(BaseModel):
    id: str
    text: str
    origin: str
    example_id: str | None


class LearnedOut(BaseModel):
    id: str
    text: str
    status: str
    position: int


class SourceOut(BaseModel):
    id: str
    kind: str
    role: str
    url: str | None
    title: str | None
    status: str
    error: str | None = None
    learned: list[LearnedOut]


class ExampleOut(BaseModel):
    id: str
    kind: str
    question: str
    answer: str
    explanation: str | None
    stars: int | None
    origin: str


class KnowledgeOut(BaseModel):
    rules: list[RuleOut]
    examples: list[ExampleOut]
    sources: list[SourceOut]
    profile: dict[str, Any]
    count: int


class TestRunOut(BaseModel):
    id: str
    example_id: str
    question: str
    approved_answer: str
    answer: str
    ran_at: datetime


class TestRunsOut(BaseModel):
    runs: list[TestRunOut]
