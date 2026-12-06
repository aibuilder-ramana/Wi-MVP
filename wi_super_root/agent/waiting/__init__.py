"""What Wi is waiting on the user for (pending_agent_actions): drafts that
need a yes, reminder questions, a tool's missing details, clarifying
questions and the plan offer - one list, so a reply is matched against
everything at once and a button carries its item's id.

    store.py       the table: save, find, describe, expire
    drafts.py      yes -> the write (email, event, order, forget), no -> cancelled
    awaiting.py    a tool still waiting for a detail it asked for
    open_items.py  buttons, parking, "finish it?"

The user's reply is read by agent/reply/router.py, before the agent.
"""
