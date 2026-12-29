"""Two tools for LinkedIn career-context: one the model calls when a
career/profession question comes up and nothing is on file yet
(prompt_linkedin_connect), one it calls when the user actually pastes
their LinkedIn URL in reply (connect_linkedin). Mirrors connector_tool.py/
agent/connections/google.py's explicit-vs-implicit split, except there's no
"implicit, inside another tool" case here - personfinder/email/calendar
tools don't need LinkedIn data today, only the model's own judgment that
a question is career-related triggers this.
"""
import re
from typing import Any

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from wi_connectors.wi_linkedin import LinkedInLookupUnavailable
from wi_super_root.agent.connections.linkedin import (
    get_stored_linkedin_context,
    linkedin_connect_fallback_text,
    send_linkedin_connect_prompt,
    store_linkedin_profile,
)

# Deliberately permissive - confirmed live (2026-11-01) that what a user
# actually pastes varies: no "https://" (common when copied from an
# address bar display, or just typed), LinkedIn's own lnkd.in short
# links (what the mobile app's "Share profile" can produce instead of
# the full linkedin.com/in/... URL), tracking query params appended
# (?utm_source=...). The scheme is optional here and added back in
# _normalize below rather than required up front, so a bare
# "linkedin.com/in/x" or "lnkd.in/xyz" still matches.
_LINKEDIN_URL_RE = re.compile(
    r"(?:https?://)?(?:[a-z]{2}\.)?(?:www\.)?(?:linkedin\.com/\S+|lnkd\.in/\S+)", re.IGNORECASE,
)


def _normalize(matched: str) -> str:
    return matched if matched.lower().startswith("http") else f"https://{matched}"


LINKEDIN_ARTIFACT_KIND = "linkedin_connect_prompt"
NO_LINKEDIN_NOTE = ("No LinkedIn profile is on file for this user. Go on now: call get_answer with their question. "
                    "Then add one short last line offering more: if they paste their LinkedIn profile "
                    "link, you can tailor this to their background. Don't ask for it before answering.")


@tool(response_format="content_and_artifact")
async def career_context(config: RunnableConfig) -> tuple[str, dict[str, Any] | None]:
    """Call this first when the user asks a career/profession-related
    question about THEIR OWN background (work history, job search,
    switching careers, resume, professional advice for themselves). It
    returns their LinkedIn information when it's on file. Then call
    get_answer with the question and this in details - you're not done
    after calling it, and you don't answer it yourself.
    """
    user_id = config["configurable"]["user_id"]
    stored = await get_stored_linkedin_context(user_id)
    if stored is not None:
        return stored, None
    # Owner, 2026-12-18: asking for the LinkedIn URL instead of helping felt broken ("hi, I want to
    # switch to TPM" got only "connect your LinkedIn"). Answer now; offer LinkedIn as a bonus.
    return (NO_LINKEDIN_NOTE, None)


@tool
async def connect_linkedin(linkedin_url: str, config: RunnableConfig) -> str:
    """Call this when the user shares/pastes a LinkedIn profile URL
    (linkedin.com/in/...), whether or not you asked for it. Looks it up
    and remembers it for future career-related questions. `linkedin_url`
    is the URL exactly as they sent it.

    This plain confirmation is what's used ONLY if there's no earlier
    career question to go back to - whatsapp/turns.py's own post-processing
    (see _last_tool_message/replay logic in _answer_via_agent) replaces
    this turn's reply with a real, replayed answer to that question
    whenever one exists, the same way a Google connect does. Don't try
    to answer it yourself here - that was tried first (2026-11-05) and
    replaced with the replay approach instead, since relying on the
    model to notice and continue unprompted was unreliable.
    """
    match = _LINKEDIN_URL_RE.search(linkedin_url)
    if not match:
        return "That doesn't look like a LinkedIn profile link - could you double check and resend it?"

    user_id = config["configurable"]["user_id"]
    try:
        profile = await store_linkedin_profile(user_id, _normalize(match.group(0)))
    except LinkedInLookupUnavailable:
        # The providers didn't answer in time (wi_linkedin V3). Nothing was
        # stored, so sending the link again later does the whole lookup.
        return "I couldn't reach LinkedIn right now - could you send me the link again in a minute?"

    if not profile.found:
        return "Got it, but I couldn't find anything for that link - want to try again, or just tell me about your background directly?"
    return f"Saved your LinkedIn info{f' for {profile.name}' if profile.name else ''}."
