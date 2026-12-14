"""The labelled examples the classifier is judged and tuned on: JSON lines in
data/examples/*.jsonl. See data/README.md for how to label them.

Examples are written by a person or generated. A real conversation is only
ever added as a person's anonymised rewrite, never copied from logs.
"""
import hashlib
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .bundle import Bundle
from .contract import (
    MAX_ABOUT_USER_CHARS,
    MAX_CONTEXT_CHARS,
    MAX_CONTEXT_MESSAGES,
    MAX_CONVERSATION_MESSAGES,
    MAX_PROMPT_CHARS,
    MAX_SUMMARY_CHARS,
    ConversationMessage,
)
from .redact import redact

EXAMPLES_DIR = Path(__file__).resolve().parent / "data" / "examples"
HOLDOUT_PERCENT = 30
# Shorter holdout prompts ("hi", "thank you") would match ordinary wording.
_LEAK_MIN_WORDS = 3

Label = Literal["critical", "non_critical", "ambiguous"]
Split = Literal["dev", "holdout"]
Source = Literal["handwritten", "synthetic", "rewritten"]
_Slug = Annotated[str, Field(pattern=r"^[a-z0-9]+(?:[_-][a-z0-9]+)*$")]


class Example(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: _Slug
    group: _Slug      # near-duplicates share a group, and so a split
    prompt: str = Field(min_length=1, max_length=MAX_PROMPT_CHARS)
    context: list[Annotated[str, Field(min_length=1, max_length=MAX_CONTEXT_CHARS)]] = Field(
        default_factory=list, max_length=MAX_CONTEXT_MESSAGES,
    )
    # What a bundle with "inputs": "conversation" also sees (criticality/v1.2):
    # the latest messages between the sender and Wi, the older-turns summary,
    # and what the sender told Wi about themselves. Empty for older examples.
    conversation: list[ConversationMessage] = Field(default_factory=list, max_length=MAX_CONVERSATION_MESSAGES)
    summary: str = Field(default="", max_length=MAX_SUMMARY_CHARS)
    about_user: str = Field(default="", max_length=MAX_ABOUT_USER_CHARS)
    label: Label
    category: _Slug
    split: Split
    source: Source
    note: str = ""


def _normalised(text: str) -> str:
    return " ".join("".join(c if c.isalnum() else " " for c in text.casefold()).split())


def load_examples(directory: Path = EXAMPLES_DIR) -> list[Example]:
    """Every example, in file and line order. Raises ValueError naming the
    file and line of a malformed one."""
    examples = []
    for path in sorted(directory.glob("*.jsonl")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                examples.append(Example.model_validate(json.loads(line)))
            except (json.JSONDecodeError, ValidationError) as error:
                raise ValueError(f"{path.name}:{number}: {error}") from error
    return examples


def personal_data(example: Example) -> bool:
    """True if redaction would change any of the example's text. Names are
    not detected: reviewers must watch for them."""
    return any(redact(text) != text for text in example_texts(example))


def example_texts(example: Example) -> list[str]:
    """Every piece of text in an example."""
    return [example.prompt, *example.context, *(m.text for m in example.conversation), example.summary,
            example.about_user, example.note]


def problems(examples: Iterable[Example]) -> list[str]:
    """What makes the dataset unfit to use: duplicate ids or text, a group
    split across dev and holdout, or detected personal data."""
    found: list[str] = []
    ids: set[str] = set()
    texts: dict[tuple[str, ...], str] = {}
    splits: dict[str, str] = {}
    for example in examples:
        if example.id in ids:
            found.append(f"{example.id}: id used twice")
        ids.add(example.id)
        key = tuple(_normalised(text) for text in [
            example.about_user, example.summary, *(m.text for m in example.conversation), *example.context, example.prompt,
        ])
        if key in texts:
            found.append(f"{example.id}: same text as {texts[key]}")
        texts.setdefault(key, example.id)
        if splits.setdefault(example.group, example.split) != example.split:
            found.append(f"{example.id}: group {example.group!r} is in both dev and holdout")
        if personal_data(example):
            found.append(f"{example.id}: contains an email address, link or long number")
    return found


def leaks(examples: Iterable[Example], bundles: Iterable[Bundle]) -> list[str]:
    """Holdout prompts quoted in a bundle's wording: the holdout would then no
    longer measure anything."""
    wording = [(bundle.version, _normalised(" ".join(bundle.texts()))) for bundle in bundles]
    found = []
    for example in examples:
        needle = _normalised(example.prompt)
        if example.split != "holdout" or len(needle.split()) < _LEAK_MIN_WORDS:
            continue
        found += [f"{example.id}: holdout prompt appears in {version}" for version, text in wording if needle in text]
    return found


def split_for_group(group: str, examples: Iterable[Example]) -> Split:
    """The group's existing split; a new group is assigned by hash, about
    HOLDOUT_PERCENT to holdout, so nobody picks which examples are held out."""
    for example in examples:
        if example.group == group:
            return example.split
    bucket = int(hashlib.sha256(group.encode()).hexdigest()[:8], 16) % 100
    return "holdout" if bucket < HOLDOUT_PERCENT else "dev"


def append_example(example: Example, directory: Path = EXAMPLES_DIR) -> Path:
    path = directory / f"{example.category}.jsonl"
    directory.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    if existing and not existing.endswith("\n"):
        existing += "\n"
    line = json.dumps(example.model_dump(), ensure_ascii=False)
    path.write_text(existing + line + "\n", encoding="utf-8")
    return path
