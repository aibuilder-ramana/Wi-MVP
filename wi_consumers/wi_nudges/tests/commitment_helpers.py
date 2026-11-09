"""Builders for the commitment tests: a sent email, a canned model answer, and
the switches. The default promise is "I'll send the proposal by Monday." sent
Thursday Oct 29 to Sarah Chen, so the reminder is Sunday Nov 1 at 9 AM."""
import json
from typing import Optional

from .deadline_helpers import add_email

BODY = "Thanks for the call. I'll send the proposal by Monday."
EVIDENCE = "I'll send the proposal by Monday."
ME = "Me <me@example.com>"
SARAH = "Sarah Chen <sarah@acme.com>"


def sent_text(subject="Proposal", to=SARAH, cc=None, body=BODY, frm=ME) -> str:
    cc_line = f"Cc: {cc}\n" if cc else ""
    return f"Subject: {subject}\nFrom: {frm}\nTo: {to}\n{cc_line}\n{body}"


def commitment_json(**over) -> str:
    entry = {
        "promiser": "me", "is_request": False, "is_conditional": False, "is_hedged": False, "already_done": False,
        "evidence": EVIDENCE, "due_expression": "by Monday", "due_date_guess": "2026-11-02", "recipient_hint": "Sarah",
        "confidence": "high",
    }
    entry.update(over)
    return json.dumps({"commitments": [entry]})


NO_COMMITMENT = json.dumps({"commitments": []})


async def add_sent(db, user_id, *, content: Optional[str] = None, labels=("SENT",), thread_id: str = "thread-1", **kw):
    """A sent email, stored and ready for the handler. Metadata `sender` is the user, as Gmail records it."""
    return await add_email(
        db, user_id, content=content if content is not None else sent_text(), sender=ME, labels=labels,
        thread_id=thread_id, **kw,
    )
