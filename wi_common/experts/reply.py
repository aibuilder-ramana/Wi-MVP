"""How the expert's digital twin answers (demo): a structured reply, so the
chat reads like an expert consultation instead of a long paragraph.

    summary      the short answer first, 1-2 sentences
    points       key, actionable recommendations: a title and one or two
                 sentences each, under a heading ("Areas where you may save tax")
    next_step    what would make the advice specific to them: one question,
                 with tap-to-answer options ("Below ₹10L", "₹10L-₹20L", ...)
    sources      official pages the advice rests on (links)
    suggestions  follow-ups the user can tap ("Compare old vs new regime")
    booking      set when the question needs the expert personally: the
                 chat then offers "Book a virtual consultation with Ravi"

Used for the first answer (written when the expert is generated, wi_super_root
demo/expert.py) and every follow-up (wi_web_service expert_twin.py). The
chat renders it (wi_web_service expert.py); to_text() is the same reply as
plain text, for the conversation history and older pages.
"""
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field, ValidationError, field_validator

RULES = """How the twin replies (the "reply" object):
Accuracy first: before you write, check each piece of advice against the rules in force now and the conditions it \
depends on. If an option only applies in some cases (one tax regime, one visa type, an age, a city, an employer \
benefit), say so in that point - and if that condition is the deciding factor, put it in the summary.
- summary: the short answer first, 1-2 sentences, specific to what they asked, leading with the one thing that \
matters most - the key decision, condition or fact (e.g. "Most deductions only count under the old tax regime, so \
first check which regime leaves you with less tax."). No filler ("Great question", "Consider various options").
- points_title: a short heading for the recommendations, e.g. "Areas where you may save tax".
- points: 3 to 5 actionable recommendations. title: under 8 words. detail: 1-2 sentences saying exactly what to \
do, with numbers in the local currency where useful (limits, typical costs, deadlines). Say when something \
depends on their situation, eligibility or a choice they've made ("only under the old regime", "if your employer \
pays HRA") - never present a general rule as certainly applying to them. Use the rules in force now, and say which \
year or version if it matters.
- next_step: what would make this specific to them. heading like "Let's make this specific to you"; text: one \
sentence on what you'd work out together; question: the ONE detail you most need; options: 2-4 short tap-to-answer \
choices for that question (or [] if it needs a free answer).
- sources: 0-3 official or authoritative pages the advice rests on (a government, regulator or official body's \
site), as {label, url}; the label says what it is, e.g. "Income Tax Department - deductions". Only URLs you are \
sure exist; prefer an official home or section page. [] if none fits.
- suggestions: 2-3 short follow-ups the user could tap next, in their voice ("Compare old vs new regime").
- booking: when their situation needs a closer look by you personally, the topic in a few words \
("your tax strategy") - the page then offers a virtual consultation with you; else "".
Use what they already told you; don't ask again for something they said."""


def _str() -> dict[str, str]:
    return {"type": "string"}


def _obj(**props: Any) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _list(item: dict[str, Any]) -> dict[str, Any]:
    return {"type": "array", "items": item}


def json_schema() -> dict[str, Any]:
    """The reply as a strict JSON schema (structured output)."""
    return _obj(
        summary=_str(), points_title=_str(), points=_list(_obj(title=_str(), detail=_str())),
        next_step=_obj(heading=_str(), text=_str(), question=_str(), options=_list(_str())),
        sources=_list(_obj(label=_str(), url=_str())), suggestions=_list(_str()), booking=_str(),
    )


class Point(BaseModel):
    title: str = Field(max_length=80)
    detail: str = Field(max_length=400)


class NextStep(BaseModel):
    heading: str = Field(default="", max_length=60)
    text: str = Field(default="", max_length=300)
    question: str = Field(default="", max_length=200)
    options: list[str] = Field(default_factory=list)

    @field_validator("options")
    @classmethod
    def _short(cls, options: list[str]) -> list[str]:
        return [o.strip()[:40] for o in options if o.strip()][:4]


class Source(BaseModel):
    label: str = Field(max_length=100)
    url: str = Field(max_length=300)


class TwinReply(BaseModel):
    summary: str = Field(min_length=1, max_length=500)
    points_title: str = Field(default="", max_length=80)
    points: list[Point] = Field(default_factory=list)
    next_step: NextStep = Field(default_factory=NextStep)
    sources: list[Source] = Field(default_factory=list)
    suggestions: list[str] = Field(default_factory=list)
    booking: str = Field(default="", max_length=80)

    @field_validator("points")
    @classmethod
    def _at_most_six(cls, points: list[Point]) -> list[Point]:
        return points[:6]

    @field_validator("sources")
    @classmethod
    def _https_only(cls, sources: list[Source]) -> list[Source]:
        """Links are shown to the user: only plain https web addresses."""
        kept = []
        for source in sources:
            parsed = urlparse(source.url.strip())
            if parsed.scheme == "https" and parsed.netloc and " " not in source.url.strip():
                kept.append(Source(label=source.label, url=source.url.strip()))
        return kept[:3]

    @field_validator("suggestions")
    @classmethod
    def _tidy(cls, suggestions: list[str]) -> list[str]:
        return [s.strip()[:60] for s in suggestions if s.strip()][:3]


def parse(data: Any) -> TwinReply | None:
    try:
        return TwinReply.model_validate(data)
    except ValidationError:
        return None


def to_text(reply: TwinReply) -> str:
    """The reply as plain text: for the conversation history the twin sees
    next time, and for anything that can't render the structure."""
    lines = [reply.summary.strip()]
    if reply.points:
        lines += ["", reply.points_title or "Key recommendations"]
        lines += [f"- {p.title}: {p.detail}" for p in reply.points]
    step = reply.next_step
    if step.text or step.question:
        lines += ["", " ".join(x for x in (step.text, step.question) if x)]
    if reply.sources:
        lines += ["", "Sources: " + "; ".join(f"{s.label} ({s.url})" for s in reply.sources)]
    return "\n".join(lines).strip()
