"""Two tools for LinkedIn career-context: one the model calls when a
career/profession question comes up and nothing is on file yet
(prompt_linkedin_connect), one it calls when the user actually pastes
their LinkedIn URL in reply (connect_linkedin). Mirrors connector_tool.py/
_google_connection.py's explicit-vs-implicit split, except there's no
"implicit, inside another tool" case here - personfinder/email/calendar
tools don't need LinkedIn data today, only the model's own judgment that
a question is career-related triggers this.
"""
import re

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from ..helpers._linkedin import (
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


@tool(response_format="content_and_artifact")
async def career_context(config: RunnableConfig) -> tuple:
    """Call this when the user asks a career/profession-related question
    about THEIR OWN background (work history, job search, resume,
    professional advice for themselves) before answering it - not when
    they're asking to find OTHER people (that's find_people). If their
    LinkedIn info is already on file, this returns it as plain
    information for you to use - go ahead and answer their question with
    it, you're not done yet. If nothing's on file yet, this sends a real
    connect prompt directly as its own message - that's already the
    user-facing reply for this turn, so don't add anything else of your
    own after calling it and don't call it again in the same turn.
    """
    user_id = config["configurable"]["user_id"]
    stored = await get_stored_linkedin_context(user_id)
    if stored is not None:
        return stored, None
    sent = await send_linkedin_connect_prompt(user_id)
    text = sent if sent is not None else linkedin_connect_fallback_text()
    return text, {"kind": LINKEDIN_ARTIFACT_KIND, "text": text}


@tool
async def connect_linkedin(linkedin_url: str, config: RunnableConfig) -> str:
    """Call this when the user shares/pastes a LinkedIn profile URL
    (linkedin.com/in/...), whether or not you asked for it. Looks it up
    and remembers it for future career-related questions. `linkedin_url`
    is the URL exactly as they sent it.

    If this conversation has an earlier, still-unanswered career/
    profession question from the user (the one that made you ask for
    LinkedIn in the first place via career_context), answer it now using
    the info returned below - don't just confirm the save and stop there.
    Confirmed live (2026-11-05) that stopping at a bare confirmation
    leaves the user's actual question hanging; they shouldn't have to
    repeat themselves just because the info wasn't on file yet when they
    first asked.
    """
    match = _LINKEDIN_URL_RE.search(linkedin_url)
    if not match:
        return "That doesn't look like a LinkedIn profile link - could you double check and resend it?"

    user_id = config["configurable"]["user_id"]
    profile = await store_linkedin_profile(user_id, _normalize(match.group(0)))

    if not profile.found:
        return "Got it, but I couldn't find anything for that link - want to try again, or just tell me about your background directly?"
    saved_note = f"Saved your LinkedIn info{f' for {profile.name}' if profile.name else ''}."
    context = await get_stored_linkedin_context(user_id)
    return f"{saved_note}\n\n{context}" if context else saved_note
