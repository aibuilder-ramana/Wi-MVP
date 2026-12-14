"""What Wi knows about the user - one file per table (docs/agent/MEMORY_DESIGN.md).
Who Wi is lives elsewhere: agent/system_prompt.py.

    user_attributes.py       users: who they are - time zone, area and city,
                             work. In every prompt.
    user_preferences.py      user_preferences: how to treat them ("Reply in
                             Hindi"). All of them, every message.
    user_memories.py         user_memories: facts about their life ("Daughter
                             Anya is 7"), some short-term ("In Delhi until Fri
                             11 Dec"). Only the ones that match the message.
    user_profile_imports.py  user_profile_imports: the "about me" a user
                             approved in Claude or ChatGPT. Read by about_me.
    save_checks.py           the small model calls before anything is saved:
                             only the user's own words, never secrets;
                             preference or memory; until when.

    chat/                    the conversation: LangGraph's checkpoint tables,
                             one thread per account (see chat/__init__.py)
"""
