"""The one tool handling an EXPLICIT "connect my X" request, at any
point in a normal conversation. Onboarding (onboarding/signup.py) never
asks to connect anything itself anymore (2026-10-26, see its
docstring) - connecting is entirely on-demand: either IMPLICIT (a
Google-needing tool's own not_connected_message in
agent/connections/google.py, triggered only when that tool is actually called
and finds nothing to work with) or EXPLICIT (this tool - the user just
says "connect my google" / "link gmail" / "connect outlook" out of the
blue, with no pending draft or failed tool call to react to). This is
the one place that knows which provider names resolve to which (if any)
real integration.

Only Google is a real, working provider today (Gmail + Calendar via
GoogleConnection) - deliberately NOT scaffolding Outlook/Instagram/
LinkedIn branches ahead of their actual OAuth integration existing
(there is no app registered, no API client, nothing to connect to yet).
Adding a real second provider later means adding one more entry to
_PROVIDER_ALIASES and a matching branch here - not a redesign of this
tool, onboarding, or any Google-needing tool's own gate.
"""
from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from wi_super_root.agent.connections.google import (
    CONNECT_ARTIFACT_KIND,
    build_connect_link,
    send_connect_prompt,
    web_connect_prompt,
)
from wi_super_root.agent.memory.chat.threads import on_web

# Free-text aliases a user might actually type, mapped to the one real
# provider they resolve to. Extend this (and the branch in connect_account
# below) the day a second provider's OAuth integration actually exists -
# not before.
_PROVIDER_ALIASES = {
    "google": "GOOGLE", "gmail": "GOOGLE", "calendar": "GOOGLE",
    "google calendar": "GOOGLE", "gcal": "GOOGLE", "google account": "GOOGLE",
}


def resolve_provider(said: str) -> str | None:
    """The provider behind what they typed - also inside a longer phrase:
    for example, "my work gmail"."""
    text = " ".join(said.strip().lower().split())
    if text in _PROVIDER_ALIASES:
        return _PROVIDER_ALIASES[text]
    words = set(text.replace("-", " ").split())
    return next((v for k, v in _PROVIDER_ALIASES.items() if " " not in k and k in words), None)


@tool(response_format="content_and_artifact")
async def connect_account(provider: str, config: RunnableConfig) -> tuple[str, dict[str, Any] | None]:
    """Call this when the user explicitly asks to connect, link, set up,
    or reconnect an account or integration - "connect my google", "link
    gmail", "hook up my calendar", "connect outlook", "add my instagram",
    etc - as opposed to a question that merely NEEDS a connection (that
    case is handled automatically by the tool that needs it, not this
    one). `provider` is whatever service name they said, as free text
    (e.g. "google", "gmail", "outlook", "instagram", "linkedin") - don't
    normalize it yourself, pass it through as said. Wi supports one Google
    account. To switch, disconnect the previous one in Connectors first.
    """
    user_id = config["configurable"]["user_id"]
    resolved = resolve_provider(provider)
    if resolved == "GOOGLE":
        if {"another", "second", "additional"} & set(provider.lower().split()):
            text = "Wi supports one Google account at a time. Disconnect Google in Connectors before switching."
            return text, {"kind": CONNECT_ARTIFACT_KIND, "text": text}
        if on_web():
            return web_connect_prompt()
        sent = await send_connect_prompt(user_id)
        if sent is not None:
            # Already sent as the real wi_connect_google_v1 template -
            # empty text means "say nothing else" (see graph.py's
            # _VERBATIM_ARTIFACT_KINDS); otherwise the model still adds
            # its own sentence on top of the template (confirmed live).
            return sent, {"kind": CONNECT_ARTIFACT_KIND, "text": ""}
        link = await build_connect_link(user_id)
        text = f"Connect here: {link}\n(This link is just for you and expires soon.)"
        return text, {"kind": CONNECT_ARTIFACT_KIND, "text": text}
    text = (
        f"I can't connect {provider} yet - Google (Gmail + Calendar) is the only "
        f"one I support right now, but more are coming. I'll let you know when it's ready."
    )
    return text, None
