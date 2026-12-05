"""What the Gmail and Calendar draft tools can't act without, and how they
ask for it (their own rules; the shared waiting part is approvals/awaiting.py).

    email (draft_send_email)     who it goes to, what it should say
    event (draft_create_event)   what it is, when it is

Everything else is Wi's to choose and shows in the draft the user confirms:
the subject line, the wording, a 30-minute length.
"""
from wi_super_root.agent.tools.approvals.awaiting import Detail

EMAIL = (
    Detail("to", "Who should the email go to?"),
    Detail("body", "What should the email say?"),
)
EVENT = (
    Detail("summary", "What's it for - a call, a meeting, something else?"),
    Detail("start_iso", "When should it be - which day and time?"),
)
