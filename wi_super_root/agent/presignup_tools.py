"""presignup_graph.py's own tiny tool set - 2 tools, neither of which can
reach any real functionality. confirm_signup is the ONLY place a User
row gets created for the WhatsApp-first path - nothing is written to the
database before the user actually agrees to sign up.
"""
import logging
from typing import Optional

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from sqlalchemy.exc import IntegrityError
from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.phone import count_active_users, find_or_create_user_by_phone

from . import onboarding_state

logger = logging.getLogger("wi_super_root.agent.presignup_tools")

_FULL_MESSAGE = "Wi is full right now - check back soon."


async def _signup_cap_reached(session) -> bool:
    return await count_active_users(session) >= get_data_access_settings().app.max_users


def _welcome_message(profile_name: Optional[str]) -> str:
    hello = f"Welcome, {profile_name}! 🎉" if profile_name else "Welcome! 🎉"
    return (
        f"{hello} Here's how I can help:\n"
        "• Ask what's in your inbox, or search for a specific email\n"
        "• Ask what's on your calendar\n"
        "• Have me draft and send an email\n"
        "• Have me schedule a calendar event\n\n"
        "Want to connect your Gmail/Calendar now so I can actually do these things?"
    )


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
        user.onboarding_step = onboarding_state.AWAITING_CONNECT_CHOICE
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
