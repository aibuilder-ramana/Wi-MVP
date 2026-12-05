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
whatsapp/turns.py), which asks to connect Google itself, inline, only if/when
a tool actually needs it (see user/connections/google.py's
not_connected_message and tools/connector_tool.py's connect_account).
An earlier version of this file had a second, forced "want to connect
Google now?" step right after signup (onboarding_graph.py, removed
2026-10-26) - confirmed live as a bad experience, asking before the
user had even tried anything, and in tension with the "ask only when
needed" pattern used everywhere else in this codebase.
"""
import logging
from typing import Optional

from langchain_core.messages import BaseMessage

from wi_super_root.agent.memory.chat.checkpoints import repair_interrupted_turn
from wi_super_root.config import get_settings
from wi_super_root.onboarding.presignup_graph import get_presignup_graph

logger = logging.getLogger("wi_super_root.onboarding")


async def handle_presignup(from_number: str, body: str, profile_name: str | None) -> str:
    graph = get_presignup_graph()
    try:   # a restart mid-confirm_signup must not break this number's sign-up chat
        await repair_interrupted_turn(graph, from_number, turn_timeout_seconds=get_settings().agent.turn_timeout_seconds)
    except Exception:
        logger.warning("could not check the sign-up thread for an interrupted turn", exc_info=True)
    result = await graph.ainvoke(
        {"messages": [("user", body)], "from_number": from_number, "profile_name": profile_name},
        config={"configurable": {"from_number": from_number, "profile_name": profile_name, "thread_id": from_number}},
    )
    # confirm_signup's own return value, not whatever the model says after
    # seeing it - the model is instructed to "relay exactly as returned,"
    # but that's not reliable enough to trust for the empty-string case
    # (confirm_signup returns "" once it has already sent the real
    # welcome template itself - a model asked to relay "" verbatim isn't
    # guaranteed to produce a truly empty message back). Walking the
    # messages for the last ToolMessage sidesteps that entirely.
    # .text, not .content: content is a list of blocks when the provider
    # returns more than one (Anthropic text + tool_use); .text is the same
    # string whenever content already is one.
    messages: list[BaseMessage] = result["messages"]
    for message in reversed(messages):
        if getattr(message, "type", None) == "tool":
            return message.text
    return messages[-1].text
