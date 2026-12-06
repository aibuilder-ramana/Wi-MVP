"""WhatsApp-first signup, in plain code: a brand-new number's first message
creates its account and gets the wi_welcome_v1 template, then that same
message is answered by the real agent (whatsapp/turns.py) - "remind me to
call mom at 6" as a first message is not lost behind the welcome.

No model call: an earlier version (presignup_graph.py, removed 2026-12-06)
was a one-tool LangGraph agent whose prompt only said "always call
confirm_signup" - a model call, a checkpointer thread keyed by phone and
the interrupted-turn repair, all to run fixed code. Nothing is asked first
(no consent question since 2026-10-31) and nothing more is asked after it:
the agent asks to connect Google itself, inline, only when a tool needs it.

    sign_up(from_number, profile_name) -> Signup
"""
import asyncio
import logging
from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.config import get_settings as get_data_access_settings
from wi_common.db.session import db_manager
from wi_common.utils.phone import count_active_users, find_or_create_user_by_phone
from wi_meta import MetaWhatsAppClient, MetaWhatsAppConfig, Sent

logger = logging.getLogger("wi_super_root.onboarding.signup")

_whatsapp_client = MetaWhatsAppClient(MetaWhatsAppConfig())

FULL_MESSAGE = "Wi is full right now - check back soon."
WELCOME_TEMPLATE = "wi_welcome_v1"
# One quick-reply payload per wi_welcome_v1 button, in the template's own
# order (Set a reminder / Upcoming meetings / Emails to act on) - routed
# back through the normal agent by whatsapp/webhook.py.
WELCOME_BUTTON_PAYLOADS = ["welcome_action:reminder", "welcome_action:meetings", "welcome_action:emails"]

# whatsapp/webhook.py feeds this (not the button's display text) in as the
# user's message when one is tapped - live (2026-11-01) the raw label
# ("Emails to act on") gave the model nothing concrete to act on.
WELCOME_BUTTON_QUERIES = {
    "welcome_action:reminder": "Set a reminder",
    "welcome_action:meetings": "What meetings do I have coming up?",
    # "Search" + "unread", not "check"/"recent": softer wording let the model
    # pick get_recent_emails, which has no snippet to judge *why* (2026-11-01).
    "welcome_action:emails": "Search my unread emails and tell me which ones need a response or action from me, and why.",
}


@dataclass(frozen=True)
class Signup:
    """created: the account exists now (new, or already there), so the
    message goes on to the agent. welcome: text to send before the
    agent's answer - "" when the template went out by itself. Not
    created: `welcome` is the whole reply (Wi is full)."""
    created: bool
    welcome: str = ""


def welcome_fallback(profile_name: str | None) -> str:
    """Plain text, only if the template send fails - a signup always gets
    some welcome. Doesn't ask to connect Google (2026-10-26: asking before
    they've tried anything was a bad experience)."""
    hello = f"You're all set, {profile_name}! 🎉" if profile_name else "You're all set! 🎉"
    return f"{hello} Ask me anything - I'll let you know if I need you to connect Gmail or Calendar for something."


async def _full(session: AsyncSession) -> bool:
    return await count_active_users(session) >= get_data_access_settings().app.max_users


async def _send_welcome(from_number: str, profile_name: str | None) -> str:
    """The template as its own WhatsApp message: "" when sent, otherwise
    the plain-text welcome to send instead."""
    result = await asyncio.to_thread(
        _whatsapp_client.send_template, from_number.lstrip("+"), WELCOME_TEMPLATE, "en", [], WELCOME_BUTTON_PAYLOADS,
    )
    if isinstance(result, Sent):
        return ""
    logger.error("welcome template send failed", extra={"result": repr(result)})
    return welcome_fallback(profile_name)


async def sign_up(from_number: str, profile_name: str | None) -> Signup:
    """Creates the account for this number (with their WhatsApp name) and
    sends the welcome. Two first messages racing: the loser finds the
    winner's account - no second welcome - and its message is answered
    like any other."""
    async with db_manager.session() as session:
        if await _full(session):
            return Signup(created=False, welcome=FULL_MESSAGE)
        try:
            user = await find_or_create_user_by_phone(session, from_number)
        except IntegrityError:
            await session.rollback()
            logger.warning("signup raced another message from the same number; using its account")
            return Signup(created=True)
        if profile_name:
            user.name = profile_name
        await session.flush()
    logger.info("signup created an account")
    return Signup(created=True, welcome=await _send_welcome(from_number, profile_name))
