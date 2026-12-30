"""What wi-web-service (the gate) and wi-expert agree on (S02).

The gate is the only service that authenticates a browser. For a signed-in
route it calls wi-expert with the shared service token plus the user id it
resolved from the session cookie; wi-expert trusts that header only together
with a valid token. Both sides import the names from here so they cannot
drift apart.
"""
import uuid
from datetime import datetime

from pydantic import BaseModel, Field

USER_ID_HEADER = "X-Wi-User-Id"
REQUEST_ID_HEADER = "X-Request-Id"

# POST on wi-expert: the gate's /c/{token} sends the token, wi-expert answers
# with ChatLinkResolution. 404 means "no such link" (and is what the S02 stub
# answers until S03 moves the real lookup).
RESOLVE_LINK_PATH = "/internal/expert-chats/links/resolve"


class ChatLinkRequest(BaseModel):
    token: str


class ChatLinkResolution(BaseModel):
    """What /c/{token} does. `user_id` set: sign this user in. Otherwise the
    link is unknown or no longer valid; `chat_id` is set when the link was
    real (so the login can come back to that chat). `reason` is for the logs:
    ok | unknown | expired | revoked | user_gone."""
    user_id: uuid.UUID | None = None
    chat_id: uuid.UUID | None = None
    reason: str = "unknown"


# GET on wi-expert, with the service token and X-Wi-User-Id: the web's
# GET/PATCH /api/me asks for the `expert` it carries (S04: the web no longer
# reads the expert tables). The answer is ExpertSummary, or null when the user
# is no expert or EXPERT_ONBOARDING_ENABLED is off.
EXPERT_SUMMARY_PATH = "/internal/experts/summary"


class ExpertSummary(BaseModel):
    """GET /api/me's `expert`. The values of `lifecycle` and `next_action`
    are wi-expert's (expert_onboarding/schemas.py)."""
    id: uuid.UUID
    lifecycle: str
    bookable: bool
    next_action: str


# The web chat's expert card (wi-web-service api/chat.py asks, wi-expert
# expert_chats/suggest.py answers). After Wi answers a member on the website,
# wi-expert picks the one listed expert who fits (or none) and keeps the pick
# against the answer's digest, so the card is still there after a reload.
EXPERT_SUGGEST_PATH = "/internal/experts/suggest"
EXPERT_SUGGESTIONS_PATH = "/internal/experts/suggestions"
# The ChatGPT / Claude connector's "Find a Wi Expert" (owner, 2026-12-29: real listed
# experts, also before sign-in): the listed expert who fits, or null. Nothing is kept
# and no chat is opened - the card links to the expert's public page (/@handle),
# where Chat and Book a consultation ask the person to sign in.
EXPERT_MATCH_PATH = "/internal/experts/match"


# After a researched answer when no listed expert fits (owner, 2026-12-15) - web and WhatsApp alike.
NO_EXPERT_YET = "No expert is available for this yet. Stay tuned, more experts are joining Wi."  # no notify promise until one is sent


def answer_digest(answer: str) -> str:
    """The key a card is kept under: the answer's first 600 characters with
    whitespace collapsed, hashed - the same text whether it comes from the
    reply or, later, from the conversation's history."""
    import hashlib  # noqa: PLC0415 - only this helper needs it

    return hashlib.sha256(" ".join(answer.split())[:600].encode()).hexdigest()


class SuggestRequest(BaseModel):
    question: str = Field(max_length=4000)
    answer: str = Field(max_length=20000)


class ExpertCard(BaseModel):
    """What the chat shows under an answer: who, why for you, the price."""
    expert_id: uuid.UUID
    name: str
    first_name: str
    headline: str | None
    initials: str
    reason: str
    price: str | None
    duration_minutes: int | None
    answer_digest: str
    # The user's chat with this expert: opened by the recommendation itself
    # (one chat per user and expert; a second problem joins the same chat).
    chat_id: uuid.UUID | None = None
    # A call booked from this card (the booking sheet, owner 2026-12-19): its start,
    # so the card still says "Booked" after a reload. None: not booked (or canceled).
    booked_starts_at: datetime | None = None
    # This card's own id: the booking sheet books "from this card" (owner, 2026-12-20).
    suggestion_id: uuid.UUID | None = None


class ExpertCards(BaseModel):
    cards: list[ExpertCard]


class MatchRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    # What the assistant knows about the person and this request (persona, need), as text.
    about: str = Field(default="", max_length=8000)


class ExpertMatch(BaseModel):
    """The listed expert who fits, for the connector's card."""
    expert_id: uuid.UUID
    slug: str                      # their public page: /@<slug>
    name: str
    first_name: str
    headline: str | None
    reason: str
    years_experience: int | None
    price: str | None
    duration_minutes: int | None
    # What the person wants, written as them for the expert (the ranking call writes it):
    # the first message when they tap "Introduce me" (owner, 2026-12-29). "" = none.
    brief: str = ""
