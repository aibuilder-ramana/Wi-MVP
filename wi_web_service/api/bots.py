"""Wi-Bots' only way to touch user data - search/read Gmail on a user's
behalf, authenticated by the short-lived, audience-bound token
wi_super_root mints per tool call (see wi_data_access.utils.internal_auth's
module docstring for the credential boundary this exists behind).

Deliberately a separate prefix/file from internal.py's /internal/* admin
dashboard - that router is session-or-shared-admin-token gated and meant
for the team; this one is per-request, per-user bot-token gated and meant
for Wi-Bots. Reusing /internal/* here would have put two unrelated auth
models on the same path prefix.

Not flag-gated here on top of the token check: FeatureFlags.
email_tools_enabled already gates whether wi_super_root ever mints a token
in the first place (see query/steps' Wi-Bots dispatch step) - a valid,
unexpired, correctly-audienced token presented here is itself evidence
that gate was already open when it was issued.
"""
import logging

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from wi_data_access.services.gmail import GmailAccessError, get_thread, search_messages
from wi_data_access.utils.internal_auth import InvalidInternalToken, verify_internal_token

router = APIRouter(prefix="/bots", tags=["bots"])
logger = logging.getLogger("wi_web_service.bots")


def _require_bot_token(audience: str, authorization: str | None):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    try:
        return verify_internal_token(authorization.removeprefix("Bearer "), audience)
    except InvalidInternalToken as error:
        raise HTTPException(status_code=401, detail=str(error)) from error


class GmailSearchRequest(BaseModel):
    query: str
    max_results: int = Field(default=20, ge=1, le=100)


class GmailMessageSummaryOut(BaseModel):
    id: str
    thread_id: str
    subject: str
    sender_email: str
    snippet: str
    date: str


class GmailMessageFullOut(GmailMessageSummaryOut):
    recipients: str
    body_text: str


class GmailThreadOut(BaseModel):
    thread_id: str
    messages: list[GmailMessageFullOut]


@router.post("/gmail/messages/search", response_model=list[GmailMessageSummaryOut])
async def gmail_search(request: GmailSearchRequest, authorization: str | None = Header(default=None)):
    claims = _require_bot_token("wi-email", authorization)
    if "gmail.read" not in claims.permissions:
        raise HTTPException(status_code=403, detail="Token lacks gmail.read permission")
    try:
        results = await search_messages(claims.user_id, request.query, request.max_results)
    except GmailAccessError as error:
        logger.warning("gmail_search failed for user %s: %s", claims.user_id, error)
        raise HTTPException(status_code=502, detail=str(error)) from error
    return [GmailMessageSummaryOut(**r.__dict__) for r in results]


@router.get("/gmail/threads/{thread_id}", response_model=GmailThreadOut)
async def gmail_thread(thread_id: str, authorization: str | None = Header(default=None)):
    claims = _require_bot_token("wi-email", authorization)
    if "gmail.read" not in claims.permissions:
        raise HTTPException(status_code=403, detail="Token lacks gmail.read permission")
    try:
        thread = await get_thread(claims.user_id, thread_id)
    except GmailAccessError as error:
        logger.warning("gmail_thread failed for user %s thread %s: %s", claims.user_id, thread_id, error)
        raise HTTPException(status_code=502, detail=str(error)) from error
    return GmailThreadOut(
        thread_id=thread.thread_id,
        messages=[GmailMessageFullOut(**m.__dict__) for m in thread.messages],
    )
