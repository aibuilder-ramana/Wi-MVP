"""WhatsApp-first cold-start onboarding: a brand-new, unrecognized phone
number gets a real Wi account created from inside the WhatsApp
conversation itself, no website signup needed.

handle_presignup (no User row exists yet): presignup_graph.py asks for
explicit consent to sign up with this WhatsApp number, then interprets
the reply - confirm_signup creates the account (only once the user
actually agrees - nothing is written to the database before that),
decline_signup creates nothing. The account is fully live the moment
confirm_signup runs - there is no further onboarding step after this;
the very next message goes straight to the real agent (graph.py, via
pipeline.py), which asks to connect Google itself, inline, only if/when
a tool actually needs it (see tools/_google_connection.py's
not_connected_message and tools/connector_tool.py's connect_account).
An earlier version of this file had a second, forced "want to connect
Google now?" step right after signup (onboarding_graph.py, removed
2026-10-26) - confirmed live as a bad experience, asking before the
user had even tried anything, and in tension with the "ask only when
needed" pattern used everywhere else in this codebase.
"""
from typing import Optional

from .presignup_graph import get_presignup_graph


async def handle_presignup(from_number: str, body: str, profile_name: Optional[str]) -> str:
    graph = get_presignup_graph()
    result = await graph.ainvoke(
        {"messages": [("user", body)], "from_number": from_number, "profile_name": profile_name},
        config={"configurable": {"from_number": from_number, "profile_name": profile_name, "thread_id": from_number}},
    )
    return result["messages"][-1].content
