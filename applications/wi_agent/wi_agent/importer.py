"""Import pipeline for Messages/Contacts personalization.

Deferred (see docs/screens.md §7): the Import sheet's sources/permission/
progress UI is real and functional in the Android app, but no on-device
`ContentResolver`/SMS read is wired up yet. These functions are the intended
seam — once real ingestion lands in Kotlin, each imported item gets embedded
and stored via vector_store.upsert_embedding, and nothing here changes.
"""

import sqlite3

from . import vector_store


def ingest_contact_message(conn: sqlite3.Connection, contact_id: int, message_body: str) -> None:
    """Embed one imported message and store it against its source contact."""
    vector_store.upsert_embedding(conn, source_table="imported_message", source_id=contact_id, chunk_text=message_body)
