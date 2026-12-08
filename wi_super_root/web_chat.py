"""The Wi agent's conversation inside the Wi app: the same thread the user has
with Wi on WhatsApp (one LangGraph thread per account, thread_id=str(user_id)),
read and written from wi-web-service through two internal endpoints
(internal_api.py):

    GET  /internal/agent/history/{user_id}   the conversation as the app shows it
    POST /internal/agent/message             one turn from the app

What the app shows is derived from the checkpoint with the same rule
graph.reply_from_result uses to decide what goes out on WhatsApp: the user's
words (without Wi's bracketed notes), a tool's verbatim reply (its text and
buttons, a follow-up as its own message) and otherwise the model's last
message - never a tool's raw result, a note, the phone number or the
summary's text. Keep normalize() in step with reply_from_result and
graph._carry_out: when what a turn sends changes, change both
(test_web_chat.py pins the shared cases).

A turn from the app never sends anything on WhatsApp (product rule P1): it
runs with channel="web" (agent/channel.py), and none of the WhatsApp pipeline
(whatsapp/turns.py: the reply sender, "still working", the 24-hour window,
read receipts, carousels, criticality) is called. It takes the same per-person
turn lock as the webhook, keyed by the digits of the number as Meta's `from`
is, so a turn from the app and one from WhatsApp never run on the thread at
once; after LOCK_WAIT_SECONDS it gives up (agent_busy). Reminders it creates
still arrive on WhatsApp - their channel (P11).

Never logged: message text, phone numbers, button payloads.
"""
import asyncio
import logging
import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any, Literal

from fastapi import HTTPException
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from pydantic import BaseModel, Field

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.models import User
from wi_common.db.session import db_manager
from wi_common.utils.phone import phone_digits
from wi_nudges import payloads as nudge_payloads
from wi_nudges import service as nudges_service
from wi_super_root.agent import channel as agent_channel
from wi_super_root.agent.answers import plan as answer_buttons
from wi_super_root.agent.clarify.missing_details import TOOL_QUESTION_KIND
from wi_super_root.agent.clarify.question import CLARIFY_ARTIFACT_KIND
from wi_super_root.agent.connections.google import CONNECT_ARTIFACT_KIND, CONNECT_BUTTON_BODY
from wi_super_root.agent.connections.linkedin import linkedin_connect_fallback_text
from wi_super_root.agent.connections.linkedin_tool import LINKEDIN_ARTIFACT_KIND
from wi_super_root.agent.graph import (
    _LANGGRAPH_OUT_OF_STEPS,
    _VERBATIM_ARTIFACT_KINDS,
    OUT_OF_STEPS_MESSAGE,
    ainvoke_agent,
    get_agent_graph,
    record_assistant_message,
)
from wi_super_root.agent.memory.chat import messages as thread_messages
from wi_super_root.agent.memory.chat import window as memory_context
from wi_super_root.agent.tools.reminders import reminders_tool
from wi_super_root.agent.waiting import open_items
from wi_super_root.config import get_settings as get_agent_settings
from wi_super_root.onboarding import WELCOME_BUTTON_QUERIES
from wi_super_root.whatsapp import turns
from wi_super_root.whatsapp.formatting import without_emoji
from wi_super_root.whatsapp.reply import AgentReply, OutboundMessage

logger = logging.getLogger("wi_super_root.web_chat")

# How long a turn from the app waits for one already running (a long
# WhatsApp turn) before answering agent_busy. The turn itself then has up to
# AGENT_TURN_TIMEOUT_SECONDS (180 s by default): the caller waits ~250 s.
LOCK_WAIT_SECONDS = 60.0
PAGE_SIZE = 50
MAX_PAGE_SIZE = 200
MAX_TEXT_CHARS = 4000

# A legacy button's words, back to the title the user tapped.
_TAP_TITLES = {
    answer_buttons.TAP_MESSAGES[button["id"]]: button["title"]
    for button in (answer_buttons.JUST_SUGGEST, answer_buttons.MAKE_PLAN, answer_buttons.NO_PLAN)
}
_TAP_PHRASES = frozenset(_TAP_TITLES) | frozenset(WELCOME_BUTTON_QUERIES.values())


# ---------------------------------------------------------------- shapes

class Button(BaseModel):
    id: str
    title: str


class Card(BaseModel):
    type: Literal["action"]
    action: str
    title: str


# The connect prompt, as an action the app turns into a fresh link when tapped
# (the link in the thread expires within half an hour).
GOOGLE_CARD = Card(type="action", action="connect_google", title="Connect Google")


class ChatMessage(BaseModel):
    """One bubble. `at` is exact for the user's messages and what Wi wrote in
    code; for the model's replies it is the time of the user's message
    (at_exact false), and null for messages from before stamping."""
    id: str
    role: Literal["user", "wi"]
    text_md: str
    at: datetime | None
    at_exact: bool
    source: Literal["typed", "tap", "scheduled"] | None = None
    buttons: list[Button] = Field(default_factory=list)
    cards: list[Card] = Field(default_factory=list)
    # Shown once, never in the history: what a turn sent that the thread does not keep.
    ephemeral: bool = False


class HistoryPage(BaseModel):
    messages: list[ChatMessage]
    has_more: bool
    next_before: str | None
    # Older messages were replaced by a summary (30-day retention): the app shows a separator.
    older_summarized: bool


class MessageIn(BaseModel):
    user_id: uuid.UUID
    client_id: str = Field(min_length=1, max_length=64)
    text: str | None = Field(default=None, max_length=MAX_TEXT_CHARS * 2)
    button_id: str | None = Field(default=None, min_length=1, max_length=nudge_payloads.MAX_PAYLOAD_LENGTH)
    # The title of the tapped button, for a reminder button's bubble only
    # (those taps never enter the thread, so the title is not kept anywhere).
    button_title: str | None = Field(default=None, max_length=40)


class TurnOut(BaseModel):
    status: Literal["ok", "timeout", "failed"]
    user_message: ChatMessage
    messages: list[ChatMessage]


def _fail(status: int, code: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code})


# ---------------------------------------------------------------- the thread, as the app shows it

def _text_of(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):  # provider content blocks
        return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
    return str(content)


def _buttons(raw: object) -> list[Button]:
    found = []
    for button in raw if isinstance(raw, list) else []:
        if isinstance(button, dict) and button.get("id") and button.get("title"):
            found.append(Button(id=str(button["id"]), title=str(button["title"])))
    return found


class _Turn:
    """What normalize() tracks between one message of the user and the next."""

    def __init__(self, at: datetime | None, scheduled: bool) -> None:
        self.at, self.scheduled = at, scheduled
        self.artifact_in_run = False         # a verbatim reply since the last model answer: its text is not sent
        self.sent_texts: set[str] = set()
        self.asked = False
        self.artifact_texts: list[str] = []  # for the copy _answer_in_code writes after its artifact


def _wi(turn: _Turn | None, message_id: str, text: str, at: datetime | None = None, **extra: Any) -> ChatMessage:
    exact = at is not None
    return ChatMessage(
        id=message_id, role="wi", text_md=text, at=at if exact else (turn.at if turn else None), at_exact=exact,
        source="scheduled" if turn is not None and turn.scheduled else None, **extra,
    )


def _artifact_messages(turn: _Turn, message: ToolMessage, artifact: dict[str, Any]) -> list[ChatMessage]:
    """A verbatim reply (graph.reply_from_result): its text and buttons, and its
    follow-up as a second message. Empty text means a tool sent something on
    WhatsApp by itself; the app shows what that was."""
    kind = artifact.get("kind")
    text = str(artifact.get("text") or "")
    is_questions = kind in (CLARIFY_ARTIFACT_KIND, TOOL_QUESTION_KIND)
    if text in turn.sent_texts or (is_questions and turn.asked):
        return []
    turn.sent_texts.add(text)
    turn.asked = turn.asked or is_questions
    base = str(message.id or uuid.uuid4())
    found: list[ChatMessage] = []
    cards = [GOOGLE_CARD.model_copy()] if kind == CONNECT_ARTIFACT_KIND else []
    shown = text
    if kind == CONNECT_ARTIFACT_KIND:
        # The app's card does the connecting (a fresh link of its own). The text
        # fallback's link is a signed token that expires: never shown, so an old
        # one in the history can't be tapped either.
        shown = CONNECT_BUTTON_BODY
    elif not shown and kind == LINKEDIN_ARTIFACT_KIND:
        shown = linkedin_connect_fallback_text()
    if shown:
        found.append(_wi(turn, f"{base}:0", shown, buttons=_buttons(artifact.get("buttons")), cards=cards))
    if text:
        turn.artifact_texts.append(text)
    follow_up = artifact.get("follow_up")
    if isinstance(follow_up, dict) and follow_up.get("text"):
        found.append(_wi(turn, f"{base}:1", str(follow_up["text"]), buttons=_buttons(follow_up.get("buttons"))))
        turn.artifact_texts.append(str(follow_up["text"]))
    return found


def _user(message: HumanMessage) -> tuple[ChatMessage | None, _Turn]:
    content = message.content
    text = memory_context.user_text(content)
    at = thread_messages.stamped_time(message)
    scheduled = not text and isinstance(content, str) and memory_context.SCHEDULED_TASK_PREFIX in content
    turn = _Turn(at, scheduled)
    if not text:
        return None, turn
    tapped = text in _TAP_PHRASES
    return ChatMessage(
        id=str(message.id or uuid.uuid4()), role="user", text_md=_TAP_TITLES.get(text, text), at=at,
        at_exact=at is not None, source="tap" if tapped else "typed",
    ), turn


def _reply(turn: _Turn | None, message: AIMessage) -> ChatMessage | None:
    """Wi's own words: written in code (stamped id) always, except the copy of
    the replies just shown that _answer_in_code keeps; the model's final
    answer only when no tool replied verbatim in its run."""
    if message.tool_calls:
        return None
    text = _text_of(message.content).strip()
    at = thread_messages.stamped_time(message)
    if at is not None:
        if not text or (turn is not None and text == "\n\n".join(turn.artifact_texts)):
            return None
        return _wi(turn, str(message.id), text, at)
    model_run_had_artifact = turn is not None and turn.artifact_in_run
    if turn is not None:
        turn.artifact_in_run = False
    if model_run_had_artifact or not text:
        return None
    shown = OUT_OF_STEPS_MESSAGE if text == _LANGGRAPH_OUT_OF_STEPS else without_emoji(text).strip()
    return _wi(turn, str(message.id or uuid.uuid4()), shown) if shown else None


def normalize(thread: Sequence[BaseMessage]) -> tuple[list[ChatMessage], bool]:
    """The thread as the app shows it, oldest first, and whether older
    messages were summarized away. Pure."""
    found: list[ChatMessage] = []
    summarized = False
    turn: _Turn | None = None
    for message in thread:
        if thread_messages.is_summary(message):
            summarized = True
        elif isinstance(message, HumanMessage):
            bubble, turn = _user(message)
            if bubble is not None:
                found.append(bubble)
        elif isinstance(message, ToolMessage):
            artifact = getattr(message, "artifact", None)
            if turn is not None and isinstance(artifact, dict) and artifact.get("kind") in _VERBATIM_ARTIFACT_KINDS:
                turn.artifact_in_run = True
                found += _artifact_messages(turn, message, artifact)
        elif isinstance(message, AIMessage) and (bubble := _reply(turn, message)) is not None:
            found.append(bubble)
    return found, summarized


def page(messages: list[ChatMessage], before: str | None, limit: int) -> tuple[list[ChatMessage], bool]:
    """Up to `limit` messages right before the one with id `before` (the newest
    if None), oldest first. An id that is no longer there (the 30-day
    compaction re-stamps ids once) gives an empty page."""
    end = len(messages)
    if before is not None:
        end = next((i for i, m in enumerate(messages) if m.id == before), -1)
        if end < 0:
            return [], False
    start = max(0, end - limit)
    return messages[start:end], start > 0


async def _load_thread(user_id: uuid.UUID) -> list[BaseMessage]:
    """Either graph reads the same checkpoint (thread_id=str(user_id))."""
    return await memory_context.load_thread(get_agent_graph(), str(user_id))


async def _load_user(user_id: uuid.UUID) -> User:
    async with db_manager.session() as session:
        user = await session.get(User, user_id)
    if user is None:
        raise _fail(404, "user_not_found")
    return user


async def history(user_id: uuid.UUID, before: str | None, limit: int) -> HistoryPage:
    await _load_user(user_id)
    messages, summarized = normalize(await _load_thread(user_id))
    shown, has_more = page(messages, before, max(1, min(limit, MAX_PAGE_SIZE)))
    return HistoryPage(messages=shown, has_more=has_more, next_before=shown[0].id if has_more and shown else None,
                       older_summarized=summarized)


# ---------------------------------------------------------------- a turn from the app

def tap_question(button_id: str) -> str | None:
    """What the agent gets for a tapped button: the same routing as the
    webhook's _handle_tap (whatsapp/webhook.py) - keep the two in step. None:
    not a button the agent answers (a reminder button goes to wi_nudges)."""
    if button_id.startswith(open_items.TAP_PREFIX):
        return button_id
    if button_id in answer_buttons.TAP_MESSAGES:
        return answer_buttons.TAP_MESSAGES[button_id]
    if button_id.startswith("welcome_action:"):
        return WELCOME_BUTTON_QUERIES.get(button_id)
    return None


async def _nudge_tap(user: User, from_number: str, payload: str, client_id: str) -> AgentReply:
    """A reminder button, as the webhook handles it (_handle_nudge_tap):
    wi_nudges answers, the model never sees the tap, and Wi's reply goes into
    the thread. Nothing is sent on WhatsApp."""
    reply = await nudges_service.handle_tap(user.id, from_number, payload, f"web:{client_id}",
                                            llm_complete=reminders_tool._llm_complete)
    await record_assistant_message(user.id, from_number, reply.text)
    return AgentReply([OutboundMessage(reply.text, [{"id": b.id, "title": b.title} for b in reply.buttons])])


def _validated(body: MessageIn) -> tuple[str | None, str | None]:
    """(question for the agent, reminder payload): exactly one is set."""
    text = (body.text or "").strip()
    if bool(text) == (body.button_id is not None):
        raise _fail(422, "validation")
    if text:
        if len(text) > MAX_TEXT_CHARS:
            raise _fail(422, "validation")
        return text, None
    button_id = str(body.button_id)
    plumbing = get_data_access_settings().feature_flags.nudges_plumbing_enabled
    if plumbing and nudge_payloads.is_nudge_payload(button_id):
        return None, button_id
    question = tap_question(button_id)
    if question is None:
        raise _fail(422, "unknown_button")
    return question, None


async def _run(user: User, from_number: str, body: MessageIn, question: str | None, nudge: str | None,
               ) -> tuple[Literal["ok", "timeout", "failed"], AgentReply]:
    """The turn, bounded like a WhatsApp turn (turn_timeout_seconds). Its
    failures become the same apologies WhatsApp gets, shown once."""
    seconds = get_agent_settings().agent.turn_timeout_seconds
    try:
        if nudge is not None:
            run = _nudge_tap(user, from_number, nudge, body.client_id)
        else:
            run = ainvoke_agent(user.id, from_number, str(question), inbound_message_id=f"web:{body.client_id}",
                                channel=agent_channel.WEB)
        return "ok", await asyncio.wait_for(run, timeout=seconds)
    except TimeoutError:
        logger.error("web agent turn timed out", extra={"user_id": str(user.id), "seconds": seconds})
        return "timeout", AgentReply.from_text(turns.TOO_SLOW_MESSAGE)
    except Exception:
        logger.error("web agent turn failed", exc_info=True, extra={"user_id": str(user.id)})
        return "failed", AgentReply.from_text(turns.SOMETHING_WENT_WRONG)


def turn_messages(
    before_ids: set[str], after: list[ChatMessage], reply: AgentReply,
) -> tuple[ChatMessage | None, list[ChatMessage]]:
    """What the turn added to the thread (the user's message, Wi's replies,
    with the same ids the history will give them), plus what the reply sent
    that the thread does not keep - the "finish it?" offer, an apology - as
    ephemeral messages. Buttons the thread does not keep (a reply written in
    code) are taken from the reply. Pure."""
    new = [m for m in after if m.id not in before_ids]
    user = next((m for m in new if m.role == "user"), None)
    wi = [m for m in new if m.role == "wi"]
    at = user.at if user is not None else None
    for sent in reply.messages:
        same = next((m for m in wi if m.text_md.strip() == sent.text.strip()), None)
        buttons = _buttons(sent.buttons)
        if same is None:
            wi.append(ChatMessage(id=f"eph:{uuid.uuid4().hex}", role="wi", text_md=sent.text, at=at, at_exact=False,
                                  buttons=buttons, ephemeral=True))
        elif not same.buttons and buttons:
            same.buttons = buttons
    return user, wi


async def message(body: MessageIn) -> TurnOut:
    user = await _load_user(body.user_id)
    question, nudge = _validated(body)
    # The number as the webhook knows it (Meta's `from`: digits only), so
    # flags, time zone and reminders work out the same, and the turn lock is
    # the very same one. No number: a lock of its own (no WhatsApp turn to meet).
    from_number = phone_digits(user.phone_number or "")
    if not get_data_access_settings().feature_flags.agent_enabled_for(from_number):
        raise _fail(403, "agent_not_enabled")
    try:
        async with turns.one_turn_or_busy(from_number or f"user:{user.id}", LOCK_WAIT_SECONDS):
            before, _ = normalize(await _load_thread(user.id))
            status, reply = await _run(user, from_number, body, question, nudge)
            after, _ = normalize(await _load_thread(user.id))
    except turns.TurnBusy:
        logger.info("web agent turn found the agent busy", extra={"user_id": str(user.id)})
        raise _fail(409, "agent_busy") from None
    user_message, wi = turn_messages({m.id for m in before}, after, reply)
    if user_message is None:
        # Not in the thread: a reminder button, or a turn that failed before the agent wrote it.
        text = body.button_title if nudge is not None and body.button_title else (body.text or "").strip()
        user_message = ChatMessage(id=f"web:{body.client_id}", role="user", text_md=text, at=None, at_exact=False,
                                   source="tap" if body.button_id else "typed", ephemeral=True)
    return TurnOut(status=status, user_message=user_message, messages=wi)
