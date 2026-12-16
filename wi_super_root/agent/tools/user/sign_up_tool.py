"""sign_up_first: what a visitor (a website guest, wi_web_service/auth/guest.py)
gets instead of any tool past an answer. Owner, 2026-12-16: a visitor has 3
free messages for questions; reminders, email, calendar, experts, LinkedIn,
food or anything Wi should keep need an account first, and signing up is the
WhatsApp code. Only the visitor agent has this tool (graph.VISITOR_TOOLS),
and it has no other tool that acts or keeps anything.

The reply is a button the website opens its sign-up step with; the free chat
carries over into the account (main.py /auth/otp/verify)."""
from typing import Any

from langchain_core.tools import tool

from wi_super_root.agent.connections.google import CONNECT_ARTIFACT_KIND

SIGN_UP_BUTTON_ID = "signup:whatsapp"
# The website opens its WhatsApp sign-up step on this button (user_front page.tsx).
SIGN_UP_PATH = "/?signup=whatsapp"

_WHAT = {
    "reminders": "set reminders",
    "email": "read and send your email",
    "calendar": "use your calendar",
    "expert": "connect you with an expert",
    "linkedin": "use your LinkedIn",
    "food": "order food",
    "memory": "remember things for you",
}


def sign_up_prompt(needs: str = "") -> tuple[str, dict[str, Any]]:
    what = _WHAT.get(needs.strip().lower(), "do that")
    text = (f"To {what}, sign up with your WhatsApp number first - it's free and takes a minute. "
            "Your chat so far stays with you.")
    return text, {"kind": CONNECT_ARTIFACT_KIND, "text": text,
                  "buttons": [{"id": SIGN_UP_BUTTON_ID, "title": "Sign up with WhatsApp", "url": SIGN_UP_PATH}]}


@tool(response_format="content_and_artifact")
async def sign_up_first(needs: str) -> tuple[str, dict[str, Any]]:
    """The person hasn't signed up yet. Call this - and nothing else - when
    they ask for anything beyond an answer to a question: a reminder or
    nudge, anything with their email or Gmail, their calendar or a meeting,
    talking to or booking an expert, LinkedIn, ordering food, remembering
    something about them, or connecting any account. `needs` is one of:
    reminders, email, calendar, expert, linkedin, food, memory, other.
    Its reply goes to them exactly as returned."""
    return sign_up_prompt(needs)
