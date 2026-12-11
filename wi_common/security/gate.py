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
