"""WhatsApp-first cold-start onboarding: a brand-new, unrecognized phone
number gets a real Wi account created from inside the WhatsApp
conversation itself, no website signup needed. Flow:

  phase 1 (handle_presignup, no User row exists yet): presignup_graph.py
    asks for explicit consent to sign up with this WhatsApp number, then
    interprets the reply - confirm_signup creates the account (only once
    the user actually agrees - nothing is written to the database
    before that), decline_signup creates nothing.
  phase 2 (continue_onboarding, onboarding_step=AWAITING_CONNECT_CHOICE):
    onboarding_graph.py sends a Google connect link or defers, then
    onboarding ends (onboarding_step -> None) regardless of what the
    model did this turn.

Both phases share the same Postgres checkpointer as the real agent
(graph.py), but the thread KEY changes once an account exists: phase 1
(no User row yet) is necessarily keyed by thread_id=from_number, since
there's no user_id to key on until confirm_signup creates one; phase 2
and the real agent are keyed by thread_id=str(user_id) instead (see
graph.py's docstring), so onboarding and all later authenticated
conversation - on WhatsApp or any future channel - stay one continuous
thread per account. The one handoff that does NOT carry message history
across is presignup -> onboarding (different thread keys, by
necessity) - harmless here since onboarding_graph's prompt doesn't
depend on the presignup exchange, it's told directly what step it's on.

Phase 2's step transition is owned by this module in plain Python, never
by the model, so forward progress never depends on model obedience (only
the cosmetic outcome - link sent or not - does). See pipeline.py's
"book it" postmortem earlier this session for why trusting an LLM for
state transitions is exactly the mistake not to repeat here. Phase 1 has
no such bound - unlike a drafted write-action, there's no cost to asking
again if consent is genuinely unclear, so it's left to the model's own
(much simpler) judgment.
"""
from typing import Optional

from wi_data_access.models import User
from wi_data_access.utils.database import db_manager

from .onboarding_graph import get_onboarding_graph
from .presignup_graph import get_presignup_graph


async def handle_presignup(from_number: str, body: str, profile_name: Optional[str]) -> str:
    graph = get_presignup_graph()
    result = await graph.ainvoke(
        {"messages": [("user", body)], "from_number": from_number, "profile_name": profile_name},
        config={"configurable": {"from_number": from_number, "profile_name": profile_name, "thread_id": from_number}},
    )
    return result["messages"][-1].content


async def continue_onboarding(user: User, from_number: str, body: str) -> str:
    graph = get_onboarding_graph()
    result = await graph.ainvoke(
        {"messages": [("user", body)], "user_id": user.id, "from_number": from_number},
        config={"configurable": {"user_id": user.id, "from_number": from_number, "thread_id": str(user.id)}},
    )
    reply = result["messages"][-1].content

    # Onboarding is always exactly one turn here (AWAITING_CONNECT_CHOICE
    # is the only remaining step) - unconditionally clear it regardless
    # of what the model did this turn.
    async with db_manager.session() as session:
        db_user = await session.get(User, user.id)
        db_user.onboarding_step = None

    return reply
