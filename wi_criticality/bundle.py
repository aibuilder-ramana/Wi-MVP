"""A bundle is one released version of a classifier: the Jev model, the
yes/no questions and their criteria, how their scores combine, and the
thresholds. It lives in bundles/<classifier>/v<major>.<minor>/bundle.json.

A released bundle is never edited: a change is a new folder, so any score in
the logs can be traced to the exact wording that produced it.
"""
import json
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .redact import redact

BUNDLES_DIR = Path(__file__).resolve().parent / "bundles"
_NAME_PATTERN = r"[a-z_]+/v\d+\.\d+"
_NAME = re.compile(_NAME_PATTERN)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Criteria(_Strict):
    true: str = Field(min_length=1)
    false: str = Field(min_length=1)


class Question(_Strict):
    instructions: str = Field(min_length=1)
    criteria: Criteria | None = None


class SingleScoring(_Strict):
    """The score is one question's probability."""

    type: Literal["single"]
    question: str


class LogisticScoring(_Strict):
    """The score is a logistic combination of several questions'
    probabilities, with weights fitted on our own examples (tools/tune.py)."""

    type: Literal["logistic"]
    intercept: float
    weights: dict[str, float] = Field(min_length=1)


class Thresholds(_Strict):
    # Below this the request is non-critical (the only line that changes
    # what the agent does today).
    suppress_below: float = Field(gt=0, le=1)
    # At or above this it is critical; in between, uncertain.
    critical: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def _ordered(self) -> "Thresholds":
        if self.suppress_below >= self.critical:
            raise ValueError("suppress_below must be lower than critical")
        return self


class Bundle(_Strict):
    version: str = Field(pattern=f"^{_NAME_PATTERN}$")
    model: str
    # Optional reference text sent alongside the request.
    rubric: str | None = None
    # What Jev is given besides the prompt: "recent_user_messages" (the
    # user's last messages, as `earlier_messages` - v1.0, v1.1) or
    # "conversation" (Wi's own window: `conversation`, `summary` and
    # `about_user` - v1.2).
    inputs: Literal["recent_user_messages", "conversation"] = "recent_user_messages"
    questions: dict[str, Question] = Field(min_length=1)
    scoring: Annotated[SingleScoring | LogisticScoring, Field(discriminator="type")]
    thresholds: Thresholds
    notes: str = ""

    @model_validator(mode="after")
    def _consistent(self) -> "Bundle":
        if "latest" in self.model or "preview" in self.model:
            raise ValueError("pin a model version: an alias moves between releases")
        used = [self.scoring.question] if isinstance(self.scoring, SingleScoring) else list(self.scoring.weights)
        unknown = [name for name in used if name not in self.questions]
        if unknown:
            raise ValueError(f"scoring refers to unknown questions: {unknown}")
        return self

    def build_request(  # noqa: PLR0913 - the request's parts
        self, prompt: str, context: Sequence[str], *, conversation: Sequence[tuple[str, str]] = (),
        summary: str = "", about_user: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """(state, questions) for Jev. All user text is redacted here, so the
        live service and the offline evaluation send exactly the same thing.
        `conversation` is (role, text) pairs, role "user" or "wi"."""
        state: dict[str, Any] = {"prompt": redact(prompt)}
        if self.inputs == "conversation":
            # A caller that sends only the earlier user messages (and the
            # older examples, labelled with them) still gives their context.
            pairs = list(conversation) or [("user", text) for text in context]
            state["conversation"] = [{"from": role, "text": redact(text)} for role, text in pairs]
            state["summary"] = redact(summary)
            state["about_user"] = redact(about_user)
        else:
            state["earlier_messages"] = [redact(text) for text in context]
        if self.rubric:
            state["rubric"] = self.rubric
        questions = {
            name: {"type": "noul", **question.model_dump(exclude_none=True)} for name, question in self.questions.items()
        }
        return state, questions

    def texts(self) -> list[str]:
        """Every piece of wording in the bundle (for the holdout leak check)."""
        found = [self.rubric or ""]
        for question in self.questions.values():
            found.append(question.instructions)
            if question.criteria:
                found += [question.criteria.true, question.criteria.false]
        return [text for text in found if text]


def load_bundle(name: str, root: Path = BUNDLES_DIR) -> Bundle:
    """The bundle called e.g. "criticality/v1.0". Raises if it is missing or invalid."""
    if not _NAME.fullmatch(name):
        raise ValueError(f"not a bundle name (expected <classifier>/v<major>.<minor>): {name!r}")
    bundle = Bundle.model_validate(json.loads((root / name / "bundle.json").read_text(encoding="utf-8")))
    if bundle.version != name:
        raise ValueError(f"bundle in folder {name!r} calls itself {bundle.version!r}")
    return bundle


def bundle_names(root: Path = BUNDLES_DIR) -> list[str]:
    return sorted(path.parent.relative_to(root).as_posix() for path in root.glob("*/*/bundle.json"))
