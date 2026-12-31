"""Every endpoint our other services call on wi-super-root, in one file.
Each needs the shared service token (X-Service-Token,
wi_common.security.service_auth): this service has a public domain for the
Meta webhook, so private networking alone is not the boundary.

    POST   /internal/agent/run                 wi_nudges: run a scheduled task the user set up
    POST   /internal/google-connected          wi-web-service: Google just connected - tell the
                                               user on WhatsApp and replay the waiting question
    POST   /internal/expert-booked             wi-web-service: a Wi Expert call was just booked -
                                               confirm on WhatsApp, remind before the call
    POST   /internal/notify-users              wi-expert: plain WhatsApp messages to users by id
                                               (a booked call's notices); inside the 24h window only
    POST   /internal/claude/find-expert        wi-web-service's Claude connector (MCP): a Wi Expert
                                               for the user's question (claude_connector.py)
    POST   /internal/claude/profile            what Wi knows about the user, for the connector
    POST   /internal/claude/save-profile       the profile the user approved in Claude/ChatGPT
    POST   /internal/web/messages              wi-web-service: a message typed on the website -
                                               answered in the same conversation, returned
    GET    /internal/web/messages/{user_id}    the conversation's latest messages, for the website
    GET    /internal/web/waiting/{user_id}     what Wi is waiting on the user for (open items)
    POST   /internal/accounts/merge            wi-web-service: fold one account into another (accounts.py)
    POST   /internal/experts/find-links        wi-expert: an expert's public profiles, by name and city
                                               (sign-up's "Here's what we found"; experts/find_links.py)
    POST   /internal/experts/enrich             wi-expert: evidence-backed About You JSON during sign-up
    POST   /internal/experts/linkedin-guess     wi-expert: the LinkedIn profiles we think are the expert's
                                               (from the CV, else one LinkedIn-only search; experts/linkedin_guess.py)
    DELETE /internal/users/{user_id}           wi-web-service: delete the account everywhere
    DELETE /internal/users/by-phone/{phone}    wi-web-service ops: the same, by phone number

Account deletion removes both LangGraph threads, the user's knowledge graph
and the user row (which cascades to every Postgres table keyed off it).

Why google-connected exists: a WhatsApp-first user who clicked a connect
link lands on a website page after Google's consent screen - a dead end on
their phone unless they switch back to WhatsApp and re-ask. Confirmed live
as a real, repeated point of confusion.
"""
import asyncio
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException
from langchain_core.messages import BaseMessage, HumanMessage, ToolMessage
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from llm_gateway import credits as billing
from wi_common import credits
from wi_common.db.models import GoogleConnectionStatus, Problem, User
from wi_common.db.session import db_manager
from wi_common.google.permissions import confirmation
from wi_common.security.gate import NO_EXPERT_YET
from wi_common.security.service_auth import require_service_token
from wi_common.utils.phone import find_user_by_phone, phone_digits
from wi_rag.graph import get_graph_service
from wi_super_root import claude_connector
from wi_super_root.agent.connections.google import (
    CONNECT_ARTIFACT_KIND,
    current_connection,
)
from wi_super_root.agent.graph import ainvoke_agent, get_agent_graph, record_assistant_message
from wi_super_root.agent.memory.chat import threads
from wi_super_root.agent.memory.chat import window as memory_context
from wi_super_root.agent.memory.chat.checkpoints import get_checkpointer
from wi_super_root.agent.memory.user_attributes import sync_calendar_timezone
from wi_super_root.agent.waiting import open_items
from wi_super_root.demo import expert_booking
from wi_super_root.experts import enrich, find_links, linkedin_guess
from wi_super_root.whatsapp.reply import AgentReply
from wi_super_root.whatsapp.send import send_reply_buttons_message, send_text_message
from wi_super_root.whatsapp.turns import answer_on_web, send_agent_reply

logger = logging.getLogger("wi_super_root.internal_api")

router = APIRouter(prefix="/internal", dependencies=[Depends(require_service_token)])



class GoogleConnectedRequest(BaseModel):
    user_id: str


class ExpertBookedRequest(BaseModel):
    token: str
    slot_utc: datetime
    browser_tz: str | None = None


class AgentRunRequest(BaseModel):
    user_id: str
    prompt: str
    run_id: str


# Prepended to a scheduled task's text so the agent knows nobody is waiting
# to answer a question right now, and that writes still need a "yes".
SCHEDULED_TASK_NOTE = (
    "[Scheduled task the user set up earlier - do it now and reply with the result. Don't ask "
    "follow-up questions. If it needs an email sent or a calendar change, only draft it so the user "
    "can confirm.]"
)


# In front of the request that waited for Google, run again once it connected: the agent
# answers it now, and the chat doesn't show it a second time (window.REPLAY_PREFIX).
REPLAY_NOTE = "[Google is connected now - answer the user's request that was waiting for it:]"


def replay_text(question: str) -> str:
    """The waiting request, marked as a replay (never marked twice)."""
    return f"{REPLAY_NOTE} {question.removeprefix(REPLAY_NOTE).strip()}"


def question_awaiting_connection(messages: Sequence[BaseMessage]) -> str | None:
    """The question to replay, or None. Pure, so it can be tested without a graph.

    A question is replayed ONLY if the turn it started ended in the IMPLICIT connect
    prompt: some Google-needing tool ran, found no usable connection, and returned a
    not_connected_message (a ToolMessage whose artifact is of kind CONNECT_ARTIFACT_KIND
    and whose tool is not connect_account). Anything else means there is nothing
    waiting for the connection:

    - the question was already answered (the user asked about Papikondalu, got an
      answer, and connected Gmail later from the website - 2026-11-08: the answered
      question was run again and answered a second time);
    - the user just asked to connect (connect_account, the EXPLICIT kind - replaying
      "connect my google" after they finished connecting is pointless);
    - no tool was involved at all.

    Only the most recent human message is considered. If the user sent other messages
    after the connect prompt, the latest one is the one examined, and if that one was
    answered normally nothing is replayed - better to skip a replay than to answer
    something twice.
    """
    turn_tools: list[ToolMessage] = []
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            for tool_message in turn_tools:
                artifact = getattr(tool_message, "artifact", None)
                if (
                    tool_message.name != "connect_account"
                    and isinstance(artifact, dict)
                    and artifact.get("kind") == CONNECT_ARTIFACT_KIND
                ):
                    return message.content if isinstance(message.content, str) else str(message.content)
            return None
        if isinstance(message, ToolMessage):
            turn_tools.append(message)
    return None


async def _last_human_message(user_id: uuid.UUID) -> str | None:
    """The question to replay after Google connects - see question_awaiting_connection
    for when there is one."""
    return question_awaiting_connection(await memory_context.load_thread(get_agent_graph(), str(user_id)))


@router.post("/agent/run", response_model=dict)
async def run_agent_task(body: AgentRunRequest) -> dict[str, str]:
    """A scheduled task coming due (kind "task"): run the agent with the
    task's text, as if the user had just sent it, and send the answer on
    WhatsApp. The caller never retries a call that may have run (timeouts
    and 5xx are treated as unknown), so this isn't repeated."""
    user_id = uuid.UUID(body.user_id)
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
    if user is None or not user.phone_number:
        raise HTTPException(status_code=404, detail="no WhatsApp number for this user")
    logger.info("running scheduled task", extra={"user_id": str(user_id), "run_id": body.run_id})
    reply = await ainvoke_agent(user_id, user.phone_number, f"{SCHEDULED_TASK_NOTE} {body.prompt}")
    await send_agent_reply(send_text_message, send_reply_buttons_message, user.phone_number, reply)
    return {"status": "sent", "run_id": body.run_id}


@router.post("/google-connected", response_model=dict)
async def google_connected(body: GoogleConnectedRequest) -> dict[str, bool]:
    user_id = uuid.UUID(body.user_id)
    try:
        # Google just connected: use the calendar's own time zone, unless
        # the user already chose one (user/timezone.py).
        await sync_calendar_timezone(user_id)
    except Exception:
        logger.warning("time zone sync after google-connected failed user_id=%s", user_id, exc_info=True)
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
    if user is None or not user.phone_number:
        # No WhatsApp number on this account at all (a pure website
        # signup) - nothing to notify, not an error.
        return {"notified": False}

    newest = await current_connection(user_id)
    if newest is None or newest.status != GoogleConnectionStatus.ACTIVE:
        return {"notified": False, "replayed": False}
    await asyncio.to_thread(send_text_message, user.phone_number, confirmation(newest.granted_scopes))

    last_question = await _last_human_message(user_id)
    if not last_question:
        return {"notified": True, "replayed": False}

    # Meta's native "typing..." indicator can only attach to a real
    # inbound message (mark_read_with_typing_indicator takes a
    # message_id) - there is none here, this whole flow starts from an
    # HTTP call out of wi_web_service, not a WhatsApp webhook event. The
    # replay below runs a real agent turn (LLM + possibly a live Gmail/
    # Calendar call), genuinely taking a few seconds - without some
    # signal in between, confirmed live as a real UX problem: it reads
    # as nothing happening, so the user assumes they need to resend.
    # An explicit text message is the only signal this path can give.
    await asyncio.to_thread(send_text_message, user.phone_number, "Let me get that for you...")

    try:
        # ainvoke_agent returns an AgentReply (text and/or buttons), not a string.
        reply = await ainvoke_agent(user_id, user.phone_number, replay_text(last_question))
        await send_agent_reply(send_text_message, send_reply_buttons_message, user.phone_number, reply)
    except Exception:
        logger.error("replay after google-connected failed", exc_info=True, extra={"user_id": str(user_id)})
        return {"notified": True, "replayed": False}

    return {"notified": True, "replayed": True}


class NotifyMessage(BaseModel):
    user_id: uuid.UUID
    text: str = Field(min_length=1, max_length=1000)


class NotifyUsersRequest(BaseModel):
    messages: list[NotifyMessage] = Field(max_length=10)


@router.post("/notify-users", response_model=dict)
async def notify_users(body: NotifyUsersRequest) -> dict[str, list[bool]]:
    """Each message to its user's WhatsApp. `sent` is False for a user with no
    phone, or when WhatsApp refused it (outside the 24-hour window, today)."""
    sent: list[bool] = []
    for message in body.messages:
        async with db_manager.session() as session:
            phone = (await session.execute(
                select(User.phone_number).where(User.id == message.user_id))).scalar_one_or_none()
        if not phone:
            sent.append(False)
            continue
        try:
            sent.append(await asyncio.to_thread(send_text_message, phone, message.text) is not None)
        except Exception:  # noqa: BLE001 - one failed send never stops the other
            logger.warning("notify-users send failed", extra={"user_id": str(message.user_id)})
            sent.append(False)
    return {"sent": sent}


@router.post("/expert-booked", response_model=dict)
async def expert_booked(body: ExpertBookedRequest) -> dict[str, object]:
    """A Wi Expert call was booked on wi-web-service (demo): send the
    confirmation on WhatsApp and set a reminder before the call."""
    slot = body.slot_utc if body.slot_utc.tzinfo else body.slot_utc.replace(tzinfo=UTC)
    try:
        result = await expert_booking.booked(body.token, slot, body.browser_tz)
    except expert_booking.BookingNotFound:
        raise HTTPException(status_code=404, detail="no such booking link") from None
    return {"sent": result.sent, "reminder": result.reminder, "when": result.when}


class ClaudeExpertRequest(BaseModel):
    user_id: uuid.UUID
    question: str = Field(min_length=3, max_length=1000)
    # Written by the assistant (ChatGPT, Claude), not typed by the user.
    conversation: str = Field(default="", max_length=2000)
    about_user: str = Field(default="", max_length=6000)      # their profile from all their chats


@router.post("/claude/find-expert", response_model=dict)
async def claude_find_expert(body: ClaudeExpertRequest) -> dict[str, object]:
    try:
        return await claude_connector.find_expert(body.user_id, body.question, body.conversation, body.about_user)
    except claude_connector.UnknownUser:
        raise HTTPException(status_code=404, detail="no such user") from None


class ClaudeProfileRequest(BaseModel):
    user_id: uuid.UUID
    source: str = Field(default="assistant", max_length=20)


@router.post("/claude/profile", response_model=dict)
async def claude_profile(body: ClaudeProfileRequest) -> dict[str, object]:
    try:
        return await claude_connector.profile(body.user_id, body.source)
    except claude_connector.UnknownUser:
        raise HTTPException(status_code=404, detail="no such user") from None


class ClaudeSaveProfileRequest(BaseModel):
    user_id: uuid.UUID
    source: str = Field(default="assistant", max_length=20)
    summary: str = Field(default="", max_length=8000)
    items: list[str] = Field(default_factory=list, max_length=40)


@router.post("/claude/save-profile", response_model=dict)
async def claude_save_profile(body: ClaudeSaveProfileRequest) -> dict[str, object]:
    if not body.summary.strip() and not any(i.strip() for i in body.items):
        raise HTTPException(status_code=400, detail="nothing to save")
    try:
        return await claude_connector.save_profile(body.user_id, body.source, body.summary, body.items)
    except claude_connector.UnknownUser:
        raise HTTPException(status_code=404, detail="no such user") from None


# --- The website's chat (wi_web_service /api/chat): the same conversation as WhatsApp. ---

WEB_HISTORY_LIMIT = 80          # messages the page shows when it opens


class WebMessageRequest(BaseModel):
    user_id: uuid.UUID
    text: str = Field(min_length=1, max_length=4000)
    # The web chat it goes into; none: the user's one web chat (made with their first message).
    chat_id: uuid.UUID | None = None


class WebNoExpertRequest(BaseModel):
    user_id: uuid.UUID
    chat_id: uuid.UUID


class WebChatRename(BaseModel):
    title: str = Field(min_length=1, max_length=120)


TITLE_WORDS = 7


def first_title(text_: str) -> str:
    """A new chat's name until Wi (or the user) names it: the message's first words."""
    words = " ".join(text_.split()).split(" ")
    short = " ".join(words[:TITLE_WORDS])
    return (short + ("…" if len(words) > TITLE_WORDS else ""))[:120] or "New problem"


def _chat_out(p: Problem) -> dict[str, object]:
    return {"id": str(p.id), "title": p.title, "title_by_user": p.title_by_user, "status": p.status,
            "plan": p.plan or [], "last_message_at": p.last_message_at.isoformat(),
            "solved_at": p.solved_at.isoformat() if p.solved_at else None}


async def _the_web_chat(user_id: uuid.UUID) -> uuid.UUID | None:
    """The user's one web chat (owner, 2026-12-15: one chat on the website, one
    on WhatsApp): the most recently active, if they have one yet."""
    async with db_manager.session() as session:
        found: uuid.UUID | None = (await session.execute(
            select(Problem.id).where(Problem.user_id == user_id, Problem.channel == "web")
            .order_by(Problem.last_message_at.desc()).limit(1)
        )).scalar_one_or_none()
    return found


async def _own_web_chat(user_id: uuid.UUID, chat_id: uuid.UUID) -> Problem:
    async with db_manager.session() as session:
        chat = await session.get(Problem, chat_id)
    if chat is None or chat.user_id != user_id or chat.channel != "web":
        raise HTTPException(status_code=404, detail="no such chat")
    return chat


async def _web_user(user_id: uuid.UUID) -> User:
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="no such user")
    return user   # with or without a WhatsApp number: the conversation is keyed by the account


def _web_messages(reply: AgentReply) -> list[dict[str, object]]:
    return [{"text": m.text, "buttons": [dict(b) for b in m.buttons]} for m in reply.messages]


CreditHeader = Annotated[uuid.UUID | None, Header(alias=billing.HEADER)]


@router.post("/web/messages", response_model=dict)
async def web_message(body: WebMessageRequest, credit_id: CreditHeader = None) -> dict[str, object]:
    """A message typed (or a button tapped) on the website, in the user's one
    web chat (created with their first message; owner, 2026-12-29: one
    conversation that continues, no new chats). Answered by the agent in that
    chat's own conversation - separate from WhatsApp's - and returned; nothing
    is sent on WhatsApp (turns.answer_on_web)."""
    user = await _web_user(body.user_id)
    text_ = body.text.strip()
    existing = body.chat_id or await _the_web_chat(user.id)
    if existing is None:
        async with db_manager.session() as session:
            chat = Problem(user_id=user.id, channel="web", title=first_title(text_), title_by_user=False,
                           status="understood", plan=[], last_message_at=datetime.now(UTC))
            session.add(chat)
            await session.flush()
            chat_id = chat.id
    else:
        chat_id = (await _own_web_chat(user.id, existing)).id
    logger.info("web message", extra={"user_id": str(user.id), "tap": open_items.parse_tap(text_) is not None})
    req = billing.CreditRequest(user.id, "web", credit_id) if credit_id else None
    with billing.charged_to(req):
        reply = await answer_on_web(user, text_, chat_id)
    chat_info: dict[str, object] = {"id": str(chat_id)}
    async with db_manager.session() as session:
        found = await session.get(Problem, chat_id)
        if found is not None:
            found.last_message_at = datetime.now(UTC)
            chat_info = _chat_out(found)
    # recommend_expert: get_answer decided "research" (after clarification): the web asks for an expert.
    # answer: Wi's words exactly as the history will show them (no test note): the expert
    # card is kept under that text, so it is still there after a reload.
    return {**({"credits_ok": reply.billable and not req.blocked} if req else {}),
            "messages": _web_messages(reply), "chat": chat_info, "recommend_expert": reply.researched,
            "question": reply.question if reply.researched else "",
            "answer": await _last_answer(chat_id) if reply.researched else ""}


class FindLinksRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    city: str = Field(default="", max_length=120)
    country: str | None = Field(default=None, max_length=2)
    user_id: uuid.UUID | None = None


class EnrichExpertRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    city: str = Field(default="", max_length=120)
    country: str | None = Field(default=None, max_length=2)
    linkedin_url: str = Field(default="", max_length=512)
    linkedin_data: dict[str, Any] = Field(default_factory=dict)
    resume_text: str = Field(default="", max_length=8000)
    user_id: uuid.UUID
    websites: list[str] = Field(default_factory=list, max_length=10)


class LinkedInGuessRequest(BaseModel):
    name: str = Field(default="", max_length=120)
    city: str = Field(default="", max_length=120)
    country: str | None = Field(default=None, max_length=2)
    resume_text: str = Field(default="", max_length=8000)
    user_id: uuid.UUID


@router.post("/experts/find-links", response_model=dict)
async def find_expert_links(body: FindLinksRequest) -> dict[str, object]:
    """wi-expert's sign-up: the expert's public profiles, for them to review."""
    links = await find_links.find(body.name, body.city, body.country, body.user_id)
    return {"links": [{"url": link.url, "label": link.label, "title": link.title} for link in links]}


@router.post("/experts/enrich", response_model=dict)
async def enrich_expert(body: EnrichExpertRequest) -> dict[str, object]:
    """Merge private submitted evidence with Exa's public evidence into editable About You JSON."""
    details = await enrich.enrich(
        name=body.name, city=body.city, country=body.country, linkedin_url=body.linkedin_url,
        linkedin=body.linkedin_data, resume_text=body.resume_text, user_id=body.user_id,
        websites=body.websites,
    )
    return {"details": details}


@router.post("/experts/linkedin-guess", response_model=dict)
async def guess_expert_linkedin(body: LinkedInGuessRequest) -> dict[str, object]:
    """wi-expert's sign-up: LinkedIn profiles that may be the expert's, for them to confirm."""
    found = await linkedin_guess.guess(name=body.name, city=body.city, country=body.country,
                                       resume_text=body.resume_text, user_id=body.user_id)
    return {"candidates": [c.as_dict() for c in found]}


class WebReplayRequest(BaseModel):
    user_id: uuid.UUID
    chat_id: uuid.UUID | None = None


@router.post("/web/replay", response_model=dict)
async def web_replay(body: WebReplayRequest, credit_id: CreditHeader = None) -> dict[str, object]:
    """Google just connected from the website: the request in this web chat
    that was waiting for it ("send gmail to ...") runs again, answered here
    like a typed message (owner, 2026-12-16: it was only replayed on
    WhatsApp). Only when the chat's latest turn ended in the connect prompt
    (question_awaiting_connection) - never an answered question twice."""
    user = await _web_user(body.user_id)
    chat_id = body.chat_id or await _the_web_chat(user.id)
    if chat_id is None:
        return {"messages": [], "replayed": False}
    await _own_web_chat(user.id, chat_id)
    question = question_awaiting_connection(
        await memory_context.load_thread(get_agent_graph(), threads.web_thread(chat_id)))
    if not question:
        return {"messages": [], "replayed": False}
    logger.info("web replay after google connected", extra={"user_id": str(user.id)})
    req = billing.CreditRequest(user.id, "web", credit_id) if credit_id else None
    with billing.charged_to(req):
        reply = await answer_on_web(user, replay_text(question), chat_id)
    chat_info: dict[str, object] = {"id": str(chat_id)}
    async with db_manager.session() as session:
        found = await session.get(Problem, chat_id)
        if found is not None:
            found.last_message_at = datetime.now(UTC)
            chat_info = _chat_out(found)
    return {**({"credits_ok": reply.billable and not req.blocked} if req else {}),
            "messages": _web_messages(reply), "chat": chat_info, "replayed": True,
            "question": question.removeprefix(REPLAY_NOTE).strip()}


@router.post("/web/no-expert", response_model=dict)
async def web_no_expert(body: WebNoExpertRequest) -> dict[str, object]:
    """No listed expert fits the answer Wi just gave in this web chat (the
    gateway asked wi-expert): NO_EXPERT_YET is kept in the chat as Wi's
    message, so the history shows it again (live 2026-12-15: it vanished on
    a reload). Only this fixed text can be written here."""
    user = await _web_user(body.user_id)
    await _own_web_chat(user.id, body.chat_id)
    with threads.on_channel(threads.WEB, body.chat_id):
        await record_assistant_message(user.id, user.phone_number or "", NO_EXPERT_YET)
    return {"saved": True}


async def _last_answer(chat_id: uuid.UUID) -> str:
    """Wi's last message in this web chat's history, or ""."""
    found = memory_context.exchanges(await memory_context.load_thread(get_agent_graph(), threads.web_thread(chat_id)))
    return next((e.text for e in reversed(found) if e.role != "user"), "")


@router.get("/web/chats/{user_id}", response_model=dict)
async def web_chats(user_id: uuid.UUID) -> dict[str, object]:
    """The user's web chats - their problems on the website - most recently active first."""
    await _web_user(user_id)
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(Problem).where(Problem.user_id == user_id, Problem.channel == "web")
            .order_by(Problem.last_message_at.desc()).limit(200)
        )).scalars().all()
    return {"chats": [_chat_out(p) for p in rows]}


@router.patch("/web/chats/{user_id}/{chat_id}", response_model=dict)
async def rename_web_chat(user_id: uuid.UUID, chat_id: uuid.UUID, body: WebChatRename) -> dict[str, object]:
    """The user names a chat themselves: Wi never renames it after that."""
    await _own_web_chat(user_id, chat_id)
    async with db_manager.session() as session:
        chat = await session.get(Problem, chat_id)
        assert chat is not None  # noqa: S101 - checked just above
        chat.title = " ".join(body.title.split())[:120]
        chat.title_by_user = True
        out = _chat_out(chat)
    return out


@router.get("/web/messages/{user_id}", response_model=dict)
async def web_history(user_id: uuid.UUID, chat: uuid.UUID | None = None) -> dict[str, object]:
    """The web chat's latest messages (the user's one chat, unless `chat`
    names one of theirs), the user's and Wi's words only (tool calls, results
    and button ids left out), oldest first. None yet: empty."""
    await _web_user(user_id)
    chat = chat or await _the_web_chat(user_id)
    if chat is None:
        return {"messages": []}
    problem = await _own_web_chat(user_id, chat)
    found = memory_context.exchanges(await memory_context.load_thread(get_agent_graph(), threads.web_thread(chat)))
    shown = [e for e in found if not (e.role == "user" and open_items.parse_tap(e.text))]
    shown = shown[-WEB_HISTORY_LIMIT:]
    ids = {e.request_id: i for i, e in enumerate(shown) if e.request_id}
    receipts = await credits.history(user_id, ids)
    # chat: which one this is (the page opened on "/" learns its id and name here).
    return {"chat": _chat_out(problem),
            "messages": [{"role": e.role, "text": e.text, "at": e.at.isoformat() if e.at else None,
                          **({"credits": receipts[i]} if i in receipts else {})}
                         for i, e in enumerate(shown)]}


@router.get("/web/waiting/{user_id}", response_model=dict)
async def web_waiting(user_id: uuid.UUID) -> dict[str, object]:
    """What Wi is waiting on the user for, newest first, each with its
    [Finish it] [Drop it] buttons (open_items.waiting_list). Only what was
    asked on the website: WhatsApp's questions stay on WhatsApp."""
    await _web_user(user_id)
    with threads.on_channel(threads.WEB):
        found = await open_items.waiting_list(user_id)
    return {"items": [{"ref": w.ref, "kind": w.kind, "title": w.title, "text": w.text,
                       "buttons": [dict(b) for b in w.buttons]} for w in found]}


async def _delete_presignup_thread(session: AsyncSession, phone_number: str) -> None:
    """Deletes the old sign-up chat thread, keyed by raw phone digits
    (thread_id=from_number) by the sign-up agent removed 2026-12-06
    (onboarding/signup.py is plain code now and writes none). Kept so a
    number that signed up before then leaves nothing behind - a different
    key space from the agent's own thread_id=str(user_id).
    """
    # Every digit, country code included: the last ten alone would also
    # delete another country's number that ends the same way.
    digits = phone_digits(phone_number)
    if not digits:
        return
    for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
        # S608: table names come from the fixed tuple above, never from input.
        await session.execute(text(f"DELETE FROM {table} WHERE thread_id LIKE :pat"), {"pat": f"%{digits}"})  # noqa: S608


async def delete_account_everywhere(user: User | None, phone_number: str | None) -> dict[str, object]:
    """Removes every trace of an account, in an order where a failure
    leaves something retryable: both LangGraph threads (the phone-keyed
    presignup one and the user_id one - neither has an FK to users), the
    user's graph (Neo4j, no FK either), then the User row, which cascades
    to every Postgres table keyed off user_id (Google connections, nudges,
    suggestions, documents, events...). Graph failure raises, so the
    caller retries instead of leaving an orphaned graph behind.

    Google token revocation and stopping the Gmail watch happen before
    this, in wi_web_service (which owns the OAuth client) - see
    wi_web_service/api/account_deletion.py.
    """
    phone = phone_number or (user.phone_number if user is not None else None)
    async with db_manager.session() as session:
        if phone:
            await _delete_presignup_thread(session, phone)
        await session.commit()
    if user is None:
        return {"status": "ok", "had_account": False}
    # The WhatsApp conversation and every web chat's (threads.py).
    await get_checkpointer().adelete_thread(str(user.id))
    async with db_manager.session() as session:
        chats = (await session.execute(
            select(Problem.id).where(Problem.user_id == user.id, Problem.channel == "web"))).scalars().all()
    for chat_id in chats:
        await get_checkpointer().adelete_thread(threads.web_thread(chat_id))
    await get_graph_service().delete_user(user.id)
    async with db_manager.session() as session:
        await session.execute(text("DELETE FROM users WHERE id = :uid"), {"uid": str(user.id)})
        await session.commit()
    logger.info("account deleted everywhere user_id=%s", user.id)
    return {"status": "ok", "had_account": True}


class MergeRequest(BaseModel):
    from_user_id: uuid.UUID
    into_user_id: uuid.UUID


@router.post("/accounts/merge", response_model=dict)
async def merge_accounts(body: MergeRequest) -> dict[str, object]:
    """wi-web-service: two accounts turned out to be one person (a guest
    signing in with Google, or a Google account registering a WhatsApp
    number that already has an account) - fold `from` into `into`."""
    from wi_super_root import accounts  # noqa: PLC0415 - accounts imports this module

    try:
        return await accounts.merge(body.from_user_id, body.into_user_id)
    except accounts.MergeRefused as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@router.delete("/users/{user_id}", response_model=dict)
async def delete_account(user_id: str) -> dict[str, object]:
    """Full account deletion - wi_web_service's DELETE /api/me calls this."""
    try:
        uid = uuid.UUID(user_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid user_id") from None
    async with db_manager.session() as session:
        user = await session.get(User, uid)
    return await delete_account_everywhere(user, None)


@router.delete("/users/by-phone/{phone_number}", response_model=dict)
async def delete_account_by_phone(phone_number: str) -> dict[str, object]:
    """Ops: the same full deletion, by phone number (a deletion request
    that arrives over WhatsApp or email)."""
    async with db_manager.session() as session:
        user = await find_user_by_phone(session, phone_number)
    return await delete_account_everywhere(user, phone_number)
