"""Clarify for an email (draft_send_email): Wi can't send one without who it
goes to and what it should say. Everything else is Wi's to write - the
subject and the wording - and shows in the draft the user says yes to.

finish(): the user answered the question - their answer is filled in
(one narrow call), and the draft is shown, or what is still missing asked
once more. A recipient given only by name ("my landlord") goes to the
agent, which looks the address up.
"""
import uuid
from email.utils import getaddresses
from typing import Any

from langchain_core.runnables import RunnableConfig

from wi_super_root.agent.clarify import missing_details
from wi_super_root.agent.clarify.missing_details import Detail, Waiting

TOOL = "draft_send_email"
REQUIRED = (
    Detail("to", "Who should the email go to?"),
    Detail("body", "What should the email say?"),
)
FIELDS = ("to", "user_said", "body", "subject")

_SYSTEM = """Wi, a WhatsApp assistant, asked the user for what it needs to draft an email. From what they asked for and their answer, fill:
- "to": who it goes to - their email address exactly as written, else the name or role as they said it ("my landlord", "Ravi"), else what is already known, else "".
- "user_said": the user's own words saying what the email should say, copied exactly from what they asked for or their answer, else "".
- "body": the email, written from user_said and what they asked for: short, plain and polite, in the language they wrote in, without a name at the end. "" if user_said is "".
- "subject": a short subject from what it says, or the one they gave.
Never add content the user didn't give."""


def action(to: str) -> str:
    return f"the email{' to ' + to if to else ''}"


def is_address(to: str) -> bool:
    """Every recipient is an email address - not a name Wi still has to look up."""
    addresses = [address for _, address in getaddresses([to])]
    return bool(addresses) and all("@" in a and "." in a.rsplit("@", 1)[-1] for a in addresses)


async def finish(user_id: uuid.UUID, waiting: Waiting, config: RunnableConfig) -> tuple[str, dict[str, Any] | None] | None:
    """The draft, or the question for what is still missing; None: the
    agent carries the request on."""
    filled = await missing_details.fill(user_id, _SYSTEM, waiting.prompt(), FIELDS)
    if filled is None:
        return None
    to = filled["to"] or waiting.known.get("to", "")
    subject = filled["subject"] or waiting.known.get("subject", "")
    # The content must come from the user: words they actually wrote.
    body = filled["body"] if missing_details.quoted_in(filled["user_said"], waiting.users_words) else ""
    needed = missing_details.missing(REQUIRED, {"to": to, "body": body})
    if needed:
        if waiting.again:
            return None
        await missing_details.done(user_id, TOOL)
        return await missing_details.ask(user_id, TOOL, action(to), needed, {}, {"to": to, "subject": subject},
                                         request=waiting.request, again=True)
    if not is_address(to):
        return None
    from wi_super_root.agent.tools.google.email_tool import make_draft  # noqa: PLC0415 - the tool imports this module
    return await make_draft(user_id, to, subject, body)
