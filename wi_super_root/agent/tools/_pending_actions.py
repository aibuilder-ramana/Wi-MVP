"""Shared pending-action lookup for email_tool.py/calendar_tool.py's
confirm/cancel pairs - not a tool itself.

Each tool's own kind is tried first (the common, correct case when the
LLM had enough context to pick the right tool). The cross-domain
fallback exists for the case confirmed live via wi_super_root/agent/
evals.py: the agent has no conversation memory between separate
WhatsApp messages (each is a fresh, stateless graph invocation), so a
bare "cancel it"/"yes" with no domain word in it gives the model nothing
to disambiguate with if it guesses the wrong tool. Rather than failing
the user's real intent just because the tool NAME didn't match, fall
back to whatever's actually pending - but only when that's unambiguous
(exactly one kind has something pending across the whole account).  If
more than one kind has something pending at once, guessing which one
the user meant would be a real mistake, not a safe recovery - that case
asks the user to say which one instead.
"""
import uuid
from datetime import datetime, timezone
from typing import List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from wi_data_access.models import PendingActionStatus, PendingAgentAction
from wi_data_access.utils.database import db_manager

AMBIGUOUS = "AMBIGUOUS"


async def find_pending_action(
    session: AsyncSession, user_id, own_kind: str, other_kinds: List[str],
) -> Tuple[Optional[PendingAgentAction], bool]:
    """Returns (action, is_ambiguous). action is None with is_ambiguous
    False when nothing is pending at all. is_ambiguous is True (action is
    then the most recent one, as a reasonable default to mention, not to
    act on) when more than one kind has a pending action right now.

    Excludes rows whose expires_at has already passed, even though their
    status column still says PENDING - confirmed live as a real,
    permanently-stuck bug: status only ever flips to EXPIRED lazily, the
    one time a row is fetched AS the single target action further down
    in confirm_send_email/confirm_create_event. A row that's never
    fetched that way again (e.g. an old email draft nobody ever replied
    to) stays PENDING forever and keeps counting toward "more than one
    kind is pending", permanently blocking every future confirm of a
    DIFFERENT kind with a false AMBIGUOUS - the account never recovers
    without someone manually clearing it. Filtering by expiry here means
    a truly stale row stops counting the moment it's past its TTL,
    without needing a separate sweep job to flip its status first.
    """
    result = await session.execute(
        select(PendingAgentAction).where(
            PendingAgentAction.user_id == user_id,
            PendingAgentAction.kind.in_([own_kind, *other_kinds]),
            PendingAgentAction.status == PendingActionStatus.PENDING,
            PendingAgentAction.expires_at >= datetime.now(timezone.utc),
        ).order_by(PendingAgentAction.created_at.desc())
    )
    actions = result.scalars().all()
    if not actions:
        return None, False

    distinct_kinds = {a.kind for a in actions}
    if len(distinct_kinds) > 1:
        return actions[0], True

    # Exactly one kind present (own_kind or one of other_kinds) - the most
    # recent action of that kind, same "latest wins" behavior as before
    # this fallback existed.
    return actions[0], False


def _describe(action: PendingAgentAction) -> str:
    if action.kind == "send_email":
        p = action.payload
        return f"an email to {p['to']} with subject '{p['subject']}'"
    p = action.payload
    return f"a calendar event '{p['summary']}' from {p['start_iso']} to {p['end_iso']}"


async def describe_single_pending_action(user_id: uuid.UUID) -> Optional[str]:
    """A short, human-readable description of the one thing currently
    pending for this user - used as context for the confirmation
    classifier (_confirmation_classifier.py), run once per turn BEFORE
    the main agent call so the classifier knows what "yes"/"book it"/etc
    would actually be agreeing to. Returns None when nothing is pending,
    or when more than one kind is pending at once (same ambiguous case
    find_pending_action already handles by asking the user to clarify -
    not this classifier's job to guess between them).
    """
    async with db_manager.session() as session:
        action, ambiguous = await find_pending_action(session, user_id, "send_email", ["create_event"])
    if action is None or ambiguous:
        return None
    return _describe(action)
