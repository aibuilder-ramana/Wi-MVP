"""Everything Wi knows, one file each (docs/MEMORY_DESIGN.md):

About Wi and the user - what goes into every prompt, in this order:
    soul.py         who Wi is: the system prompt (personality, rules, tools)
    identity.py     who the user is: the users table (time zone, area and
                    city, work); the rest of the account via about_me
    preferences.py  how Wi should treat them (user_preferences): all of
                    them, every message
    memory.py       long-term facts about their life (user_memories): only
                    the ones that match the message
    shape.py        the small model calls behind remember / forget: only the
                    user's own words, never secrets; preference or memory

The conversation - one LangGraph thread per account in Postgres:
    context.py      how much of it each part of Wi sees
    thread.py       the storage (LangGraph's AsyncPostgresSaver): checkpoint
                    after every step, repair of a turn a restart cut off
    messages.py     time-stamped message ids, the summary message
    retention.py    the 30-day sweep: older turns become one summary
"""
