"""The syncs running in this process, so POST /sync/cancel/{user_id} can
stop them (account deletion and disconnect call it before removing data).

A sync registers itself here for as long as it runs and checks its cancel
flag between items. In-process is enough: syncs run only inside
wi-ingestion (the push consumers start them), the cancel endpoint is served
by the same process, and wi-ingestion runs one replica. Per-sync results
are recorded as metrics (wi.sync.runs, wi.sync.items) and logs, not rows.
"""
import asyncio
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

_running: dict[tuple[uuid.UUID, str], asyncio.Event] = {}


@contextmanager
def track(user_id: uuid.UUID, source: str) -> Iterator[asyncio.Event]:
    """Registers one sync; the Event is set when someone asks it to stop.
    sync_lock already allows only one sync per (user, source) at a time."""
    cancel = asyncio.Event()
    _running[(user_id, source)] = cancel
    try:
        yield cancel
    finally:
        if _running.get((user_id, source)) is cancel:
            del _running[(user_id, source)]


def request_cancel(user_id: uuid.UUID, sources: list[str] | None = None) -> list[str]:
    """Asks every running sync for this user (optionally only these
    sources) to stop after the items already in flight. Returns the sources
    that were running."""
    wanted = {s.lower() for s in sources} if sources else None
    matched = []
    for (uid, source), cancel in list(_running.items()):
        if uid == user_id and (wanted is None or source.lower() in wanted):
            cancel.set()
            matched.append(source)
    return sorted(matched)
