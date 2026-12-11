"""What wi-web-service (the gate) and wi-expert agree on (S02).

The gate is the only service that authenticates a browser. For a signed-in
route it calls wi-expert with the shared service token plus the user id it
resolved from the session cookie; wi-expert trusts that header only together
with a valid token. Both sides import the names from here so they cannot
drift apart.
"""
import uuid

from pydantic import BaseModel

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
