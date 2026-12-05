"""Anything waiting for the user's yes or no - shared by every feature, so
one "yes" always means the right thing.

The draft_* tools live with their features (google/email_tool.py,
google/calendar_tool.py, food/, user/memory_tool.py); they put what they
prepared here, and the user's answer is read and carried out here:

    pending.py     the pending_agent_actions table: what is waiting
    confirm.py     reads the reply - yes, no, or which item they mean
    tools.py       confirm_pending / cancel_pending
    awaiting.py    a tool still waiting for a detail it asked for
    open_items.py  the one list of everything waiting ([Finish it] [Drop it])
"""
