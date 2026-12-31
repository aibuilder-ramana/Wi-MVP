"""The website's chats with Wi (the site root, wi_web_service/user_front/), run by
wi-super-root. Each web chat is one problem with its own conversation; WhatsApp
is a separate conversation, and what Wi knows about the person is shared.

    GET   /api/chat/me                    who is chatting: member, guest or visitor, and free messages left
    POST  /api/chat/messages              a typed message or a tapped button's id, in `conversation`
                                          (none: a new chat) - waits for Wi's answer
    GET   /api/chat/messages              one chat's latest messages (?conversation=)
    GET   /api/chat/conversations         the user's web chats (their problems)
    PATCH /api/chat/conversations/{id}    rename a chat
    GET  /api/chat/waiting    what Wi is waiting on the user for ("Waiting on you")

A signed-in member chats as before. A visitor (no session) may chat too: the
first message starts a guest account (auth/guest.py) with
GUEST_FREE_MESSAGES free messages, after which the answer is 403
sign_in_required - the page then offers Continue with Google.

Each call is passed to wi-super-root's /internal/web/* with the service
token. Nothing here reads or keeps message text.
"""
import logging
import re
import uuid
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from llm_gateway import credits as billing
from wi_common import credits
from wi_common.db.models import Expert, User
from wi_common.db.session import db_manager
from wi_common.security.gate import NO_EXPERT_YET
from wi_common.security.service_auth import service_headers
from wi_web_service.auth import guest, rate_limit
from wi_web_service.auth.session import get_signed_in_user_or_none
from wi_web_service.config import get_settings
from wi_web_service.experts.gate import suggest as expert_cards

router = APIRouter(prefix="/api/chat", tags=["chat"])
logger = logging.getLogger("wi_web_service.api.chat")

# wi-super-root stops a turn after 180s (AGENT_TURN_TIMEOUT_SECONDS) and still
# answers; this only covers a call that never comes back.
SEND_TIMEOUT_SECONDS = 210.0
READ_TIMEOUT_SECONDS = 30.0
MESSAGES_PER_MINUTE = 20

UNAVAILABLE = "Wi couldn't answer just now. Please try again in a moment."


class SendRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    # The web chat it goes into; none: a new chat (a new problem).
    conversation: uuid.UUID | None = None


class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)


async def _call(method: str, path: str, timeout: float, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"{get_settings().admin.super_root_url}/internal/web/{path}"
    headers = service_headers()
    if (req := billing.current()) is not None:
        headers[billing.HEADER] = str(req.request_id)
    try:
        async with httpx.AsyncClient(timeout=timeout, headers=headers) as client:
            response = await client.request(method, url, json=payload)
    except httpx.HTTPError as error:
        logger.warning("chat call failed", extra={"path": path.split("/")[0]}, exc_info=True)
        raise HTTPException(status_code=503, detail=UNAVAILABLE) from error
    if response.status_code == 404:
        raise HTTPException(status_code=404, detail="Not found")
    if response.status_code >= 400:
        logger.warning("chat call refused", extra={"path": path.split("/")[0], "status": response.status_code})
        raise HTTPException(status_code=503, detail=UNAVAILABLE)
    data: dict[str, Any] = response.json()
    return data


SIGN_IN_REQUIRED = {"code": "sign_in_required",
                    "message": "Sign up with your WhatsApp number to keep chatting with Wi - it's free."}


def _visitors_see_the_chat() -> bool:
    """A visitor always gets the chat page: free messages while guests are
    on, then (or straight away) sign up with the WhatsApp code."""
    return True


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")


async def _chatter(request: Request) -> tuple[User | None, bool]:
    """(the account chatting, whether it is a guest); (None, False) for a visitor."""
    member = await get_signed_in_user_or_none(request)
    if member is not None:
        return member, False
    visitor_guest = await guest.guest_or_none(request)
    return (visitor_guest, True) if visitor_guest is not None else (None, False)


@router.get("/me", response_model=dict)
async def who(request: Request) -> dict[str, Any]:
    user, is_guest = await _chatter(request)
    if user is None:
        if not _visitors_see_the_chat():
            raise HTTPException(status_code=401, detail="Not signed in")
        visitor: dict[str, Any] = {"kind": "visitor", "name": None, "free_left": guest.free_messages(),
                                   "has_whatsapp": False}
        # The same public number as Channels. Visitors cannot call /api/workspace.
        number = re.sub(r"[+()\s-]", "", get_settings().meta_whatsapp.display_number)
        if re.fullmatch(r"[1-9][0-9]{7,14}", number):
            visitor["wi_whatsapp_number"] = number
        return visitor
    name, avatar = (None, None) if is_guest else await _shown_identity(user)
    return {"kind": "guest" if is_guest else "member", "name": name,
            "free_left": guest.free_left(user) if is_guest else None,
            "has_whatsapp": bool(user.phone_number),
            # Beside their messages: their Google photo when Google gave one,
            # else a generated avatar coloured by avatar_seed (owner, 2026-12-16).
            "avatar_url": avatar,
            "avatar_seed": user.id.hex[:8],
            # The menu's Expert view / User view switch (owner, 2026-12-16).
            "is_expert": False if is_guest else await _is_expert(user.id)}


async def _shown_identity(user: User) -> tuple[str | None, str | None]:
    """The name and photo the app shows: the account's, else the expert profile's (an expert
    who connected Google before 2026-12-18 had them only there)."""
    if user.name and user.avatar_url:
        return user.name, user.avatar_url
    async with db_manager.session() as session:
        expert = (await session.execute(select(Expert).where(Expert.user_id == user.id).limit(1))).scalar_one_or_none()
    expert_name = " ".join(x for x in (expert.first_name, expert.last_name) if x) if expert else ""
    return (user.name or expert_name or None,
            user.avatar_url or (expert.avatar_url if expert else None))


async def _is_expert(user_id: uuid.UUID) -> bool:
    """An expert is someone who finished the expert sign-up (owner, 2026-12-17): a Wi user
    who started it but stopped half-way is still only a user (lifecycle "onboarding"),
    and Become an expert carries on where they stopped. Same rule as wi-expert's Viewer."""
    async with db_manager.session() as session:
        lifecycle = (await session.execute(
            select(Expert.lifecycle).where(Expert.user_id == user_id).limit(1))).scalar_one_or_none()
    return lifecycle is not None and lifecycle != "onboarding"


async def _answer(path: str, user: User, guest_turn: bool, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        req = None if guest_turn else await credits.start(user.id, "web")
    except credits.CreditError as error:
        raise HTTPException(error.status, detail=error.detail) from error
    with billing.charged_to(req):
        reply = await _call("POST", path, SEND_TIMEOUT_SECONDS, payload)
    if path == "messages":
        await _decorate(reply, user, payload["text"])
    # Only an explicit success from the trusted responder can trigger a debit.
    if reply.pop("credits_ok", False) and reply.get("messages") and (result := await credits.finish(req)):
        reply["credits"] = result
    return reply


@router.post("/messages", response_model=dict)
async def send_message(body: SendRequest, request: Request, response: Response) -> dict[str, Any]:
    user, is_guest = await _chatter(request)
    if user is None:
        if not guest.guests_on():
            # No free messages: sign up with WhatsApp first - the page asks.
            raise HTTPException(status_code=403 if _visitors_see_the_chat() else 401,
                                detail=SIGN_IN_REQUIRED if _visitors_see_the_chat() else "Not signed in")
        try:
            user = await guest.start_guest(_client_ip(request))
        except guest.GuestsFull as error:
            raise HTTPException(status_code=403, detail=SIGN_IN_REQUIRED) from error
        guest.issue_guest_cookie(response, user.id)
        is_guest = True
    if not await rate_limit.check_and_increment(f"chat:{user.id}", MESSAGES_PER_MINUTE, 60):
        raise HTTPException(status_code=429, detail="Too many messages. Please wait a minute.")
    if is_guest and not await guest.count_message(user):
        raise HTTPException(status_code=403, detail=SIGN_IN_REQUIRED)
    reply = await _answer("messages", user, is_guest, {
        "user_id": str(user.id), "text": body.text,
        "chat_id": str(body.conversation) if body.conversation else None,
    })
    if is_guest:
        reply["free_left"] = max(guest.free_left(user) - 1, 0)   # `user` was read before this message counted
    return reply


async def _decorate(reply: dict[str, Any], user: User, text: str) -> None:
    # Only after get_answer decided "research" (clarification done, the criticality
    # score at the threshold, a plan or a possible emergency) does an expert follow.
    recommend = bool(reply.pop("recommend_expert", False))
    # The complete question get_answer answered (asked + clarified), else the message itself.
    question = str(reply.pop("question", "") or "").strip() or text
    # The answer as the history keeps it (no test note under it), else the last message.
    stored = str(reply.pop("answer", "") or "").strip()
    # Visitors too (owner, 2026-12-16: a visitor's researched answer showed
    # neither a card nor "no expert yet"); their card's buttons ask them to
    # sign up first, and the card and its chat move with them into the account.
    if recommend:
        await _attach_card(reply, user, question, stored)



@router.post("/replay", response_model=dict)
async def replay(request: Request) -> dict[str, Any]:
    """Back from connecting Google (/?connected=google): the request in the
    web chat that was waiting for it runs again here (super-root decides
    whether one was waiting). {"messages": [], "replayed": false} when none."""
    user, is_guest = await _chatter(request)
    if user is None or is_guest:
        raise HTTPException(status_code=401, detail="Not signed in")
    return await _answer("replay", user, False, {"user_id": str(user.id)})


async def _attach_card(reply: dict[str, Any], user: User, question: str, stored: str = "") -> None:
    """An answer may come with one listed expert who fits (wi-expert decides,
    expert_gate/suggest.py), shown under the last message - for visitors too:
    the card's buttons ask them to sign up before the chat opens."""
    messages = [m for m in reply.get("messages") or [] if isinstance(m, dict)]
    # Keyed by the answer's text as the history shows it, so the history finds
    # the card again after a reload (a test note sent after it is not kept).
    answer = stored or (str(messages[-1].get("text") or "").strip() if messages else "")
    if not answer:
        return
    card = await expert_cards.suggest(user.id, question, answer)
    if isinstance(card, expert_cards.NoFit):
        # Important enough for an expert, but none is listed for it yet.
        messages[-1]["no_expert"] = NO_EXPERT_YET
        await _keep_no_expert_note(user, reply)
    elif card is not None:
        messages[-1]["expert"] = expert_cards.card_json(card)


async def _keep_no_expert_note(user: User, reply: dict[str, Any]) -> None:
    """The note is kept in the chat as Wi's message, so a reload shows it
    again (_fold_notes). Best effort: the reply is shown either way."""
    chat = reply.get("chat")
    chat_id = chat.get("id") if isinstance(chat, dict) else None
    if not chat_id:
        return
    try:
        await _call("POST", "no-expert", READ_TIMEOUT_SECONDS, {"user_id": str(user.id), "chat_id": str(chat_id)})
    except HTTPException:
        logger.warning("could not keep the no-expert note")


def _fold_notes(messages: list[Any]) -> list[Any]:
    """A kept no-expert note goes back under the answer it followed, shown
    as on the live reply, not as a message of its own."""
    folded: list[Any] = []
    for message in messages:
        if (isinstance(message, dict) and message.get("role") == "wi"
                and str(message.get("text") or "").strip() == NO_EXPERT_YET
                and folded and isinstance(folded[-1], dict) and folded[-1].get("role") == "wi"):
            folded[-1]["no_expert"] = NO_EXPERT_YET
            continue
        folded.append(message)
    return folded


@router.get("/messages", response_model=dict)
async def get_messages(request: Request, conversation: uuid.UUID | None = None) -> dict[str, Any]:
    user, _ = await _chatter(request)
    if user is None:
        if not _visitors_see_the_chat():
            raise HTTPException(status_code=401, detail="Not signed in")
        return {"messages": []}
    # The user's one web chat (super-root picks it), unless a chat is named.
    path = f"messages/{user.id}" + (f"?chat={conversation}" if conversation else "")
    history = await _call("GET", path, READ_TIMEOUT_SECONDS)
    history["messages"] = _fold_notes(list(history.get("messages") or []))
    # Only the cards of the answers on screen (owner, 2026-12-20).
    answers = [(message, expert_cards.answer_digest(str(message.get("text") or "")))
               for message in history.get("messages") or [] if message.get("role") == "wi"]
    cards = await expert_cards.cards_by_digest(user.id, [digest for _, digest in answers])
    for message, digest in answers:
        if card := cards.get(digest):
            message["expert"] = expert_cards.card_json(card)
    return history


@router.get("/waiting", response_model=dict)
async def get_waiting(request: Request) -> dict[str, Any]:
    user, _ = await _chatter(request)
    if user is None:
        if not _visitors_see_the_chat():
            raise HTTPException(status_code=401, detail="Not signed in")
        return {"items": []}
    return await _call("GET", f"waiting/{user.id}", READ_TIMEOUT_SECONDS)


@router.get("/conversations", response_model=dict)
async def get_conversations(request: Request) -> dict[str, Any]:
    """The user's web chats, most recently active first (the menu's Problems)."""
    user, _ = await _chatter(request)
    if user is None:
        if not _visitors_see_the_chat():
            raise HTTPException(status_code=401, detail="Not signed in")
        return {"chats": []}
    return await _call("GET", f"chats/{user.id}", READ_TIMEOUT_SECONDS)


@router.patch("/conversations/{conversation}", response_model=dict)
async def rename_conversation(conversation: uuid.UUID, body: RenameRequest, request: Request) -> dict[str, Any]:
    """The user names a chat themselves."""
    user, _ = await _chatter(request)
    if user is None:
        raise HTTPException(status_code=401, detail="Not signed in")
    return await _call("PATCH", f"chats/{user.id}/{conversation}", READ_TIMEOUT_SECONDS, {"title": body.title})
