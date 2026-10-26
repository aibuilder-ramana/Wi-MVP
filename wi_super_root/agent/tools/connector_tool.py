"""The one tool handling an EXPLICIT "connect my X" request at any point
in a normal conversation - not just during onboarding. Onboarding's own
start_google_connect (onboarding_graph.py) is a one-shot ask right after
signup; every Google-needing tool's own not_connected_message
(_google_connection.py) is the IMPLICIT path, triggered only when a tool
that actually needs Google gets called and finds nothing to work with.
Neither covers a user who, at some arbitrary later point, just says
"connect my google" / "link gmail" / "connect outlook" out of the blue
with no pending draft or failed tool call to react to - this tool is
that third, explicit path, and the one place that knows which provider
names resolve to which (if any) real integration.

Only Google is a real, working provider today (Gmail + Calendar via
GoogleConnection) - deliberately NOT scaffolding Outlook/Instagram/
LinkedIn branches ahead of their actual OAuth integration existing
(there is no app registered, no API client, nothing to connect to yet).
Adding a real second provider later means adding one more entry to
_PROVIDER_ALIASES and a matching branch here - not a redesign of this
tool, onboarding, or any Google-needing tool's own gate.
"""
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from ._google_connection import build_connect_link

# Free-text aliases a user might actually type, mapped to the one real
# provider they resolve to. Extend this (and the branch in connect_account
# below) the day a second provider's OAuth integration actually exists -
# not before.
_PROVIDER_ALIASES = {
    "google": "GOOGLE", "gmail": "GOOGLE", "calendar": "GOOGLE",
    "google calendar": "GOOGLE", "gcal": "GOOGLE", "google account": "GOOGLE",
}


@tool
async def connect_account(provider: str, config: RunnableConfig) -> str:
    """Call this when the user explicitly asks to connect, link, set up,
    or reconnect an account or integration - "connect my google", "link
    gmail", "hook up my calendar", "connect outlook", "add my instagram",
    etc - as opposed to a question that merely NEEDS a connection (that
    case is handled automatically by the tool that needs it, not this
    one). `provider` is whatever service name they said, as free text
    (e.g. "google", "gmail", "outlook", "instagram", "linkedin") - don't
    normalize it yourself, pass it through as said.
    """
    user_id = config["configurable"]["user_id"]
    resolved = _PROVIDER_ALIASES.get(provider.strip().lower())
    if resolved == "GOOGLE":
        link = await build_connect_link(user_id)
        return f"Connect here: {link}\n(This link is just for you and expires soon.)"
    return (
        f"I can't connect {provider} yet - Google (Gmail + Calendar) is the only "
        f"one I support right now, but more are coming. I'll let you know when it's ready."
    )
