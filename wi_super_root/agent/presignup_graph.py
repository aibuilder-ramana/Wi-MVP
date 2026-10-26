"""A third, separate, tiny compiled graph - the very first thing a
brand-new phone number talks to, before any User row exists at all. Same
isolation reasoning as onboarding_graph.py (see its own docstring): a
2-tool surface that can only ever create an account or do nothing, never
reach real functionality.

Relies entirely on the shared checkpointer's own conversation memory
(thread_id=from_number) to know whether this is the first message (ask
for consent) or a reply to that question (interpret yes/no) - no
database state needed before confirm_signup actually runs, since there's
no User row to attach a step to yet.
"""
from langgraph.prebuilt import create_react_agent

from .checkpointer import get_checkpointer
from .llm import build_chat_model
from .presignup_state import PresignupState
from .presignup_tools import PRESIGNUP_TOOLS

_SYSTEM_PROMPT = """You're Wi, a personal WhatsApp assistant. This phone number isn't registered yet.

If this is the first message in this conversation (no earlier messages from you in this thread), briefly introduce yourself in one line and ask clearly: "Would you like to sign up and use Wi with this WhatsApp number?" Don't call any tool yet - just ask.

If you already asked that question earlier in this conversation, interpret this reply: if they clearly agree (yes, sure, go ahead, sign me up, ok, etc.), call confirm_signup and relay its message exactly as returned. If they clearly decline (no, not now, don't want to), call decline_signup and relay its message. If their reply is ambiguous or an unrelated message, don't call any tool - just ask them to confirm with a simple yes or no.

Keep every reply short - this is WhatsApp, not an essay."""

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
