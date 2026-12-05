"""Experts Wi generates for each critical question (demo).

Instead of choosing from a fixed pool, wi_super_root (demo/expert.py)
asks the model to invent one fictional expert who fits the user's exact
need, where they live: their profile, credentials, testimonials, price in
the local currency, and their first answer to the question. That JSON is
saved on the ExpertRecommendation row (expert_profile), and every page and
message reads the expert back from it through for_record / for_card.

Rows from before this (expert_profile is None) still resolve to the fixed
pool in catalog.py, so old links keep working.
"""
import hashlib
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from . import reply
from .catalog import Expert, get_expert
from .profiles import Certificate, LinkedIn, Profile, Testimonial, get_profile


class _Certificate(BaseModel):
    name: str = Field(max_length=120)
    issuer: str = Field(max_length=120)
    year: int = Field(ge=1970, le=2030)


class _Testimonial(BaseModel):
    author: str = Field(max_length=40)
    context: str = Field(max_length=60)
    text: str = Field(max_length=300)


class GeneratedExpert(BaseModel):
    """What the model returns (see demo/expert.py's schema) and what the
    row stores. Limits keep a long-winded answer from breaking the cards."""
    name: str = Field(min_length=3, max_length=60)
    gender: Literal["Woman", "Man"]
    title: str = Field(max_length=70)
    location: str = Field(max_length=60)
    years: int = Field(ge=3, le=40)
    rating: float = Field(ge=4.0, le=5.0)
    reviews: int = Field(ge=10, le=2000)
    consultations: int = Field(ge=20, le=10000)
    currency: str = Field(min_length=1, max_length=4)
    price: int = Field(ge=1, le=100000)
    price_unit: str = Field(max_length=30)
    bio: str = Field(max_length=300)
    credentials: list[str] = Field(min_length=1, max_length=4)
    specialties: list[str] = Field(min_length=1, max_length=4)
    why_trust: list[str] = Field(min_length=1, max_length=4)
    certificates: list[_Certificate] = Field(min_length=1, max_length=4)
    linkedin_headline: str = Field(max_length=120)
    linkedin_recommendations: int = Field(ge=0, le=500)
    testimonials: list[_Testimonial] = Field(min_length=1, max_length=4)
    languages: list[str] = Field(min_length=1, max_length=5)
    response_time: str = Field(max_length=30)
    repeat_clients: int = Field(ge=0, le=100)
    reason: str = Field(max_length=200)
    # The user's question, written clearly (typos fixed, their messages
    # combined) - what the chat shows as their message.
    question: str = Field(default="", max_length=600)
    # The twin's first reply, structured (wi_common.experts.reply); `answer`
    # is the same as plain text (older rows have only that).
    first_reply: dict[str, Any] | None = None
    answer: str = Field(default="", max_length=4000)
    avatar: str = ""


def slug(name: str) -> str:
    return "gen-" + "-".join("".join(c for c in name.lower() if c.isalnum() or c == " ").split())[:50]


# The illustrations in static/experts/ (named after the fixed pool) grouped
# by how they look - which isn't always the pool expert's own gender.
AVATARS = {
    "Woman": ("priya-raman", "mei-lin"),
    "Man": ("ben-hartley", "carlos-mendes", "daniel-okafor", "sara-cohen", "aisha-khan"),
}


def pick_avatar(name: str, gender: str) -> str:
    """An illustration that looks like the expert, picked by name so the
    same expert always gets the same picture."""
    pool = AVATARS.get(gender) or AVATARS["Man"]
    index = int(hashlib.sha256(name.encode()).hexdigest(), 16) % len(pool)
    return pool[index]


def parse(data: dict[str, Any]) -> GeneratedExpert | None:
    try:
        expert = GeneratedExpert.model_validate(data)
    except ValidationError:
        return None
    if not expert.avatar:
        expert.avatar = pick_avatar(expert.name, expert.gender)
    first = reply.parse(expert.first_reply) if expert.first_reply is not None else None
    expert.first_reply = first.model_dump() if first is not None else None
    if first is not None and not expert.answer:
        expert.answer = reply.to_text(first)
    return expert if expert.answer else None


def build(data: GeneratedExpert) -> tuple[Expert, Profile]:
    expert = Expert(
        id=slug(data.name), name=data.name, title=data.title, location=data.location, years=data.years,
        rating=round(data.rating, 1), reviews=data.reviews, sessions=data.consultations,
        price_amount=data.price, price_unit=data.price_unit, bio=data.bio,
        credentials=tuple(data.credentials), specialties=tuple(data.specialties), gender=data.gender,
        answer=data.answer, currency=data.currency, avatar=data.avatar,
    )
    profile = Profile(
        why_trust=tuple(data.why_trust),
        certificates=tuple(Certificate(c.name, c.issuer, c.year) for c in data.certificates),
        linkedin=LinkedIn(data.linkedin_headline, "500+", data.linkedin_recommendations),
        testimonials=tuple(Testimonial(t.author, t.context, t.text) for t in data.testimonials),
        languages=tuple(data.languages), response_time=data.response_time, repeat_clients=data.repeat_clients,
    )
    return expert, profile


def resolve(expert_id: str, stored: dict[str, Any] | None) -> tuple[Expert, Profile | None] | None:
    """The expert behind a row or a card: the generated one when stored,
    else the fixed pool's. None if neither is usable."""
    if stored:
        data = parse(stored)
        return build(data) if data is not None else None
    expert = get_expert(expert_id)
    return (expert, get_profile(expert.id)) if expert is not None else None


def for_record(rec: Any) -> tuple[Expert, Profile | None] | None:
    """For an ExpertRecommendation row."""
    return resolve(rec.expert_id, rec.expert_profile)


def for_card(card: dict[str, Any]) -> Expert | None:
    """For a WhatsApp card dict ({"token", "expert_id", "reason", "profile"})."""
    found = resolve(card.get("expert_id", ""), card.get("profile"))
    return found[0] if found is not None else None
