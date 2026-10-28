"""The very first thing a brand-new phone number talks to, before any
User row exists at all - a second, separate, tiny compiled graph (the
onboarding_graph.py "phase 2" this docstring used to describe was
removed 2026-10-26: asking to connect Google right after signup was in
tension with every other part of this codebase's own "ask only when
needed" philosophy - see not_connected_message/connect_account - and
confirmed live as a bad user experience on top of that). A 2-tool
surface that can only ever create an account or do nothing, never reach
real functionality.

Relies entirely on the shared checkpointer's own conversation memory
(thread_id=from_number) to know whether this is the first message (ask
for consent) or a reply to that question (interpret yes/no) - no
database state needed before confirm_signup actually runs, since
there's no User row to attach a step to yet. confirm_signup is the ONLY
place a User row gets created for the WhatsApp-first path - nothing is
written to the database before the user actually agrees to sign up.
Once it runs, the account is fully live immediately - the very next
message goes straight to the real agent (graph.py), which asks to
connect Google itself, inline, the moment (if ever) a tool actually
needs it.
"""
import logging
from typing import Annotated, Optional

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.graph.message import add_messages
from langgraph.managed import RemainingSteps
from langgraph.prebuilt import create_react_agent
from sqlalchemy.exc import IntegrityError
from typing_extensions import NotRequired, TypedDict
from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.phone import count_active_users, find_or_create_user_by_phone

from ..checkpointer import get_checkpointer
from ..llm import build_chat_model

logger = logging.getLogger("wi_super_root.agent.onboarding.presignup_graph")

_FULL_MESSAGE = "Wi is full right now - check back soon."

_SYSTEM_PROMPT = """You're Wi, a personal WhatsApp assistant. This phone number isn't registered yet.

If this is the first message in this conversation (no earlier messages from you in this thread), introduce yourself AND say what you can actually do, so they know why they'd want to sign up - mention 2-3 concrete things like reading/searching their Gmail, checking their calendar, drafting and sending emails, or scheduling events, right here on WhatsApp. Then ask clearly: "Want to sign up and try it with this number?" Keep it to 2-3 short lines total - don't call any tool yet, just introduce and ask.

If you already asked that question earlier in this conversation, interpret this reply: if they clearly agree (yes, sure, go ahead, sign me up, ok, etc.), call confirm_signup and relay its message exactly as returned. If they clearly decline (no, not now, don't want to), call decline_signup and relay its message. If their reply is ambiguous or an unrelated message, don't call any tool - just ask them to confirm with a simple yes or no.

Keep every reply short - this is WhatsApp, not an essay."""


class PresignupState(TypedDict):
    """Deliberately NOT AgentState: no user_id exists yet at this point
    (that's the whole premise - nobody is signed up until confirm_signup
    actually creates the row), so reusing a schema with a required
    user_id field would be wrong here, not just unused.
    """
    messages: Annotated[list, add_messages]
    remaining_steps: NotRequired[RemainingSteps]
    from_number: str
    profile_name: Optional[str]


async def _signup_cap_reached(session) -> bool:
    return await count_active_users(session) >= get_data_access_settings().app.max_users


def _welcome_message(profile_name: Optional[str]) -> str:
    # Capability hints already shown in the presignup pitch (the first
    # message, before they agreed) - not repeated here. Deliberately
    # does NOT ask to connect Google right now (2026-10-26) - confirmed
    # live as a bad experience, asking immediately after signup before
    # the user has even tried anything. Connecting happens on demand
    # instead: the real agent's own tools prompt inline the moment one
    # actually needs Google (not_connected_message), or the user can ask
    # explicitly anytime (connect_account).
    hello = f"You're all set, {profile_name}! 🎉" if profile_name else "You're all set! 🎉"
    return f"{hello} Ask me anything - I'll let you know if I need you to connect Gmail or Calendar for something."


@tool
async def confirm_signup(config: RunnableConfig) -> str:
    """Call this when the user clearly agrees to sign up / log in using
    this WhatsApp number (e.g. "yes", "sure", "sign me up", "go ahead").
    Creates their account and returns the real welcome message - relay
    it exactly as returned.
    """
    from_number = config["configurable"]["from_number"]
    profile_name = config["configurable"].get("profile_name")

    async with db_manager.session() as session:
        if await _signup_cap_reached(session):
            return _FULL_MESSAGE
        try:
            user = await find_or_create_user_by_phone(session, from_number)
        except IntegrityError:
            # Two near-simultaneous confirmations racing on phone_number's
            # unique constraint - whichever loses just reports the same
            # welcome message back; no harm, the row already exists.
            await session.rollback()
            return _welcome_message(profile_name)
        if profile_name:
            user.name = profile_name
        await session.flush()

    logger.info("signup confirmed for %s", from_number)
    return _welcome_message(profile_name)


@tool
async def decline_signup(config: RunnableConfig) -> str:
    """Call this when the user clearly declines to sign up (e.g. "no",
    "not now", "don't want to"). Creates nothing - no account, no data
    stored anywhere for this number.
    """
    return "No problem - message me again anytime if you change your mind!"


PRESIGNUP_TOOLS = [confirm_signup, decline_signup]

_presignup_graph = None


def build_presignup_graph():
    return create_react_agent(
        build_chat_model(), PRESIGNUP_TOOLS, state_schema=PresignupState,
        prompt=_SYSTEM_PROMPT, checkpointer=get_checkpointer(),
    )


def get_presignup_graph():
    global _presignup_graph
    if _presignup_graph is None:
        _presignup_graph = build_presignup_graph()
    return _presignup_graph
