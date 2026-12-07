"""What the assistant (ChatGPT, Claude) tells Wi with an expert search, as
two structured arguments of find_wi_expert:

    Persona   who the person is, from the assistant's memory and all past
              chats: role, seniority, what they work on most, goals, gaps,
              how they like to be helped. Never this chat's topic.
    Need      this request: what they want, what they already tried, what
              "solved" looks like, how urgent, its constraints.

Why structured: a free-text "about the user" drifted into summarising the
chat (live 2026-12-08). A field per persona question makes the assistant
answer each one, and empty is allowed - a guessed persona is worse than
none.

Every field is optional and loosely typed on purpose: a value the schema
would refuse (a long list, an unexpected word) must never fail the search,
so limits are applied here, by trimming. Wi turns both into plain text
(render) for the expert model and the link's stored context
(wi_super_root/claude_connector.py), never sending names or contacts on.
"""
from pydantic import BaseModel, Field

FIELD_CHARS = 240
LIST_ITEMS = 8
SENIORITY = ("student", "early", "mid", "senior", "lead", "founder", "other")
BUDGET = ("low", "medium", "high", "unknown")
URGENCY = ("today", "this week", "this month", "no rush")
PERSONA_LABELS = {
    "role": "Role", "seniority": "Seniority", "domain": "Field", "skills": "Skills",
    "working_on_most": "Working on most", "goals_near": "Goals (next 1-3 months)",
    "goals_long": "Goals (1-3 years)", "gaps": "Gaps / wants to get better at", "background": "Background",
    "location": "Location", "languages": "Languages", "how_they_like_help": "How they like to be helped",
    "budget_sensitivity": "Budget sensitivity", "availability": "Availability",
}
NEED_LABELS = {
    "summary": "What they want", "already_tried": "Already tried or decided", "desired_outcome": "Solved looks like",
    "urgency": "Urgency", "constraints": "Constraints",
}


class Persona(BaseModel):
    """Who this person is - from your memory and all your past chats, not this chat. Only what you actually
    know: leave a field empty rather than guess. Never their name, employer's name, phone, email or address;
    never health, family, money or religion here."""
    role: str = Field(default="", description='Their role, e.g. "Senior backend engineer", "Founder, pre-seed fintech"')
    seniority: str = Field(default="", description="One of: " + ", ".join(SENIORITY))
    domain: str = Field(default="", description='The field or industry they work in, e.g. "AI assistants, B2C"')
    skills: list[str] = Field(default_factory=list, description="Up to 8 short skills")
    working_on_most: str = Field(default="", description="Their main project or focus right now")
    goals_near: str = Field(default="", description="What they want in the next 1-3 months")
    goals_long: str = Field(default="", description="What they want in 1-3 years")
    gaps: list[str] = Field(default_factory=list, description="Up to 5 things they want to get better at or are stuck on")
    background: str = Field(default="", description="Education and past roles, short")
    location: str = Field(default="", description="City and country only")
    languages: list[str] = Field(default_factory=list, description="Up to 3 languages they speak")
    how_they_like_help: str = Field(default="", description='e.g. "direct, practical steps; no fluff"')
    budget_sensitivity: str = Field(default="", description="One of: " + ", ".join(BUDGET))
    availability: str = Field(default="", description="Time zone and when they're usually free, if known")


class Need(BaseModel):
    """This request, from this chat. Health, family or money details only if they raised them for this need."""
    summary: str = Field(default="", description="What they want, in their terms")
    already_tried: str = Field(default="", description="What they tried or decided in this chat")
    desired_outcome: str = Field(default="", description='What "solved" looks like for them')
    urgency: str = Field(default="", description="One of: " + ", ".join(URGENCY))
    constraints: str = Field(default="", description="Budget, time or tools specific to this need")


def _clean(value: str | list[str], choices: tuple[str, ...] = ()) -> str:
    if isinstance(value, list):
        items = [" ".join(str(v).split())[:80] for v in value if str(v).strip()][:LIST_ITEMS]
        return ", ".join(items)
    text = " ".join(str(value).split())[:FIELD_CHARS]
    if choices:
        return text.lower() if text.lower() in choices else ""
    return text


def _render(model: BaseModel, labels: dict[str, str], choices: dict[str, tuple[str, ...]]) -> str:
    lines = []
    for name, label in labels.items():
        text = _clean(getattr(model, name), choices.get(name, ()))
        if text:
            lines.append(f"{label}: {text}")
    return "\n".join(lines)


def render_persona(persona: Persona | None) -> str:
    """One "Label: value" line per known field; "" when nothing is known."""
    if persona is None:
        return ""
    return _render(persona, PERSONA_LABELS, {"seniority": SENIORITY, "budget_sensitivity": BUDGET})


def render_need(need: Need | None) -> str:
    if need is None:
        return ""
    return _render(need, NEED_LABELS, {"urgency": URGENCY})


def known_fields(model: BaseModel | None) -> int:
    """How many fields the assistant filled - for the log, never the values."""
    if model is None:
        return 0
    return sum(1 for value in model.model_dump().values() if value not in ("", [], None))
