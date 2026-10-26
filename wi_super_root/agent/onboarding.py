"""WhatsApp-first cold-start onboarding: a brand-new, unrecognized phone
number gets a real Wi account created directly from its first message,
no website signup needed. Flow:

  turn 1 (start_onboarding): deterministic, no LLM - create the user,
    greet them by their WhatsApp display name, ask what to call them.
  turn 2 (continue_onboarding, onboarding_step=AWAITING_NAME): the
    onboarding agent (onboarding_graph.py) may capture a preferred name,
    always explains capabilities and asks about connecting Google.
  turn 3 (continue_onboarding, onboarding_step=AWAITING_CONNECT_CHOICE):
    the onboarding agent sends a connect link or defers, then onboarding
    ends (onboarding_step -> None) regardless of what the model did.

Onboarding ALWAYS terminates in exactly 2 replies after the greeting -
the step transition is owned by this module in plain Python, never by
the model, so forward progress never depends on model obedience (only
the cosmetic outcome - name captured or not, link sent or not - does).
See pipeline.py's "book it" postmortem earlier this session for why
trusting an LLM for state transitions is exactly the mistake not to
repeat here.
"""
import logging
import uuid
from typing import Optional

from sqlalchemy.exc import IntegrityError

from wi_data_access.config import get_settings as get_data_access_settings
from wi_data_access.models import User
from wi_data_access.utils.database import db_manager
from wi_data_access.utils.phone import count_active_users, find_or_create_user_by_phone, find_user_by_phone

from . import onboarding_state
from .onboarding_graph import get_onboarding_graph

logger = logging.getLogger("wi_super_root.agent.onboarding")

_FULL_MESSAGE = "Wi is full right now - check back soon."


async def _signup_cap_reached(session) -> bool:
    return await count_active_users(session) >= get_data_access_settings().app.max_users


def _greeting(profile_name: Optional[str]) -> str:
    hello = f"Hey {profile_name}! 👋 I'm Wi — nice to meet you." if profile_name else "Hey there! 👋 I'm Wi — nice to meet you."
    return f"{hello}\nWhat would you like me to call you? (Totally optional — just reply, or skip it and ask me anything.)"


async def start_onboarding(from_number: str, body: str, profile_name: Optional[str]) -> str:
    """Entry point for a brand-new phone number's very first message.
    Deterministic template - nothing to interpret yet, so no LLM call.
    Does NOT answer `body` even if it was a real question - matches the
    greet-first ordering of the flow this was built from; their real
    question needs re-asking once onboarding completes, a deliberate,
    bounded trade-off, not an oversight.
    """
    async with db_manager.session() as session:
        if await _signup_cap_reached(session):
            return _FULL_MESSAGE

        try:
            user = await find_or_create_user_by_phone(session, from_number)
        except IntegrityError:
            # Two near-simultaneous first messages from the same number
            # raced on phone_number's unique constraint - the loser
            # falls through to the winner's already-created row and
            # treats this turn as a continuation instead of crashing.
            await session.rollback()
            user = await find_user_by_phone(session, from_number)
            if user is None:
                raise
            if user.onboarding_step is not None:
                return await continue_onboarding(user, from_number, body)
            return _greeting(profile_name)

        if profile_name:
            user.name = profile_name
        user.onboarding_step = onboarding_state.AWAITING_NAME
        await session.flush()

    logger.info("onboarding started for %s", from_number)
    return _greeting(profile_name)


async def continue_onboarding(user: User, from_number: str, body: str) -> str:
    graph = get_onboarding_graph()
    result = await graph.ainvoke(
        {
            "messages": [("user", body)], "user_id": user.id,
            "from_number": from_number, "onboarding_step": user.onboarding_step,
        },
        config={"configurable": {"user_id": user.id, "from_number": from_number, "thread_id": from_number}},
    )
    reply = result["messages"][-1].content

    next_step = (
        onboarding_state.AWAITING_CONNECT_CHOICE
        if user.onboarding_step == onboarding_state.AWAITING_NAME
        else None
    )
    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        db_user.onboarding_step = next_step

    return reply
