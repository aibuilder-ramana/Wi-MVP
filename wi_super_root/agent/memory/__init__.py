"""Everything about the agent's conversation, one LangGraph thread per
account in Postgres:

    thread.py     the storage (LangGraph's AsyncPostgresSaver): load and
                  save the thread, checkpoint after every step
    messages.py   messages in the thread: time-stamped ids (so a message's
                  age is known) and the summary that stands in for old turns
    retention.py  the 30-day sweep: older turns become one summary, old
                  checkpoints are deleted
"""
