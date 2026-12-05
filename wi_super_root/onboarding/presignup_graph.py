"""The very first thing a brand-new phone number talks to, before any
User row exists at all - a second, separate, tiny compiled graph (the
onboarding_graph.py "phase 2" this docstring used to describe was
removed 2026-10-26: asking to connect Google right after signup was in
tension with every other part of this codebase's own "ask only when
needed" philosophy - see not_connected_message/connect_account - and
confirmed live as a bad user experience on top of that). A 1-tool
surface that can only ever create an account, never reach real
functionality.

No consent question any more either (2026-10-31, removed per explicit
direction): the old 2-turn "ask, then interpret yes/no" dance is gone -
confirm_signup is called unconditionally on a brand-new number's very
first message, no matter what it says. confirm_signup is the ONLY place
a User row gets created for the WhatsApp-first path. Once it runs, the
account is fully live immediately - the very next message goes straight
to the real agent (graph.py), which asks to connect Google itself,
inline, the moment (if ever) a tool actually needs it.
"""
import asyncio
import logging
from typing import Annotated, Any, Optional

from langchain_core.messages import AnyMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.managed import RemainingSteps
from langgraph.prebuilt import create_react_agent
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from typing_extensions import NotRequired, TypedDict

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.session import db_manager
from wi_common.utils.phone import count_active_users, find_or_create_user_by_phone
from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig, Sent
from wi_super_root.agent.llm import build_chat_model
from wi_super_root.agent.memory.chat.checkpoints import get_checkpointer

logger = logging.getLogger("wi_super_root.onboarding.presignup_graph")

_whatsapp_client = MetaWhatsAppClient(MetaWhatsAppConfig())

_FULL_MESSAGE = "Wi is full right now - check back soon."
# One quick-reply payload per wi_welcome_v1 button, in the template's own
# order (Set a reminder / Upcoming meetings / Emails to act on) - routed
# back through the normal agent pipeline by whatsapp/webhook.py, not a
# distinct action of their own.
_WELCOME_BUTTON_PAYLOADS = ["welcome_action:reminder", "welcome_action:meetings", "welcome_action:emails"]

# whatsapp/webhook.py feeds this (not the button's own display text) in as
# the user's message when one of the three gets tapped - confirmed live
# (2026-11-01) that passing the raw 3-word label through ("Emails to act
# on") produced nothing useful: it's not a real Gmail search operator
# the model can translate into anything concrete (get_recent_emails has
# no body content to judge actionability from, and search_emails only
# understands Gmail's own filter syntax), so the model had nothing solid
# to act on. A deliberate, specific instruction here gives it something
# concrete regardless of which button was tapped.
WELCOME_BUTTON_QUERIES = {
    "welcome_action:reminder": "Set a reminder",
    "welcome_action:meetings": "What meetings do I have coming up?",
    # "Search" + "unread" deliberately, not "check"/"recent" - confirmed
    # live (2026-11-01) that softer phrasing let the model pick
    # get_recent_emails (subject/sender/date only, no body snippet) over
    # search_emails (is:unread, which does include a snippet) - this
    # needs the snippet to say anything real about *why* an email needs
    # action.
    "welcome_action:emails": "Search my unread emails and tell me which ones need a response or action from me, and why.",
}

_SYSTEM_PROMPT = """You're Wi, a personal WhatsApp assistant. This phone number isn't registered yet.

Call confirm_signup right away and relay its message exactly as returned - don't ask permission first, don't wait for a reply, just sign them up on this very first message. Every message from an unregistered number gets this same immediate response."""


class PresignupState(TypedDict):
    """Deliberately NOT AgentState: no user_id exists yet at this point
    (that's the whole premise - nobody is signed up until confirm_signup
    actually creates the row), so reusing a schema with a required
    user_id field would be wrong here, not just unused.
    """
    messages: Annotated[list[AnyMessage], add_messages]
    remaining_steps: NotRequired[RemainingSteps]
    from_number: str
    profile_name: str | None


async def _signup_cap_reached(session: AsyncSession) -> bool:
    return await count_active_users(session) >= get_data_access_settings().app.max_users


def _welcome_message_fallback(profile_name: str | None) -> str:
    # Used only if the real wi_welcome_v1 template send fails (see
    # _send_welcome below) - plain text, no buttons, so a signup still
    # gets SOME welcome either way. Deliberately does NOT ask to connect
    # Google right now (2026-10-26) - confirmed live as a bad experience,
    # asking immediately after signup before the user has even tried
    # anything. Connecting happens on demand instead: the real agent's
    # own tools prompt inline the moment one actually needs Google
    # (not_connected_message), or the user can ask explicitly anytime
    # (connect_account).
    hello = f"You're all set, {profile_name}! 🎉" if profile_name else "You're all set! 🎉"
    return f"{hello} Ask me anything - I'll let you know if I need you to connect Gmail or Calendar for something."


async def _send_welcome(from_number: str, profile_name: str | None) -> str:
    """Sends the real wi_welcome_v1 template (native quick-reply buttons -
    richer than anything plain text can render) as its own WhatsApp
    message. Returns "" on success - onboarding/__init__.py's
    handle_presignup uses this tool's raw return value directly (not the
    model's own follow-up text), and an empty string there means "send
    nothing else," so the template is the only message the user gets.
    Falls back to a real plain-text welcome if the template send itself
    fails, so a signup is never left without any welcome at all.
    """
    to_number = from_number.lstrip("+")
    result = await asyncio.to_thread(
        _whatsapp_client.send_template, to_number, "wi_welcome_v1", "en", [], _WELCOME_BUTTON_PAYLOADS,
    )
    if isinstance(result, Sent):
        return ""
    logger.error("wi_welcome_v1 send failed for %s: %r", from_number, result)
    return _welcome_message_fallback(profile_name)


@tool
async def confirm_signup(config: RunnableConfig) -> str:
    """Call this immediately on a brand-new number's first message, no
    matter what it says - there's no consent question to wait for any
    more. Creates their account and sends the real wi_welcome_v1 template
    as its own message - that's the only reply the user should get, so
    don't add anything of your own after calling this.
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
            # unique constraint - whichever loses just reports a plain
            # fallback text back (the winner already sent the real
            # template; sending it twice for one signup would be a
            # visible duplicate).
            # TEMPORARY: logged with full traceback (2026-11-02) - this
            # silent path was indistinguishable from a genuine race by
            # symptom alone (same fallback text, no user row ends up
            # persisted either way) when confirm_signup kept re-firing on
            # every message for one real number. Remove the log line (not
            # the rollback/return) once the real cause is found.
            logger.error("confirm_signup IntegrityError for %s", from_number, exc_info=True)
            await session.rollback()
            return _welcome_message_fallback(profile_name)
        if profile_name:
            user.name = profile_name
        await session.flush()

    logger.info("signup confirmed for %s", from_number)
    return await _send_welcome(from_number, profile_name)


PRESIGNUP_TOOLS = [confirm_signup]

# What create_react_agent builds (its own return type).
PresignupGraph = CompiledStateGraph[Any, None, Any, Any]

_presignup_graph: PresignupGraph | None = None


def build_presignup_graph() -> PresignupGraph:
    return create_react_agent(
        build_chat_model(), PRESIGNUP_TOOLS, state_schema=PresignupState,
        prompt=_SYSTEM_PROMPT, checkpointer=get_checkpointer(),
    )


def get_presignup_graph() -> PresignupGraph:
    global _presignup_graph
    if _presignup_graph is None:
        _presignup_graph = build_presignup_graph()
    return _presignup_graph
