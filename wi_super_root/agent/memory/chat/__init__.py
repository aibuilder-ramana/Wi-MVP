"""The conversation: one LangGraph thread per account, in LangGraph's own
tables (checkpoints, checkpoint_blobs, checkpoint_writes), kept 30 days.

    checkpoints.py  the storage (AsyncPostgresSaver): a checkpoint after
                    every step; repair of a turn a restart cut off
    messages.py     time-stamped message ids, the older-turns summary message
    window.py       how much of it each part of Wi sees - the only reader
    retention.py    every 6 h: turns older than 30 days become one summary;
                    expired drafts, old previews and ended memories go
"""
