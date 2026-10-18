"""Reprocesses the 100 already-ingested calendar events through the now-
fixed CalendarProcessor (attendee name+email pairing, see
wi_ingestion/processors/calendar.py) - the general "reprocess old data
once extraction logic improves" capability, applied here to fix the
calendar-organizer-email-leak bug going forward.

Content genuinely changes (attendee formatting), so content_hash differs
from what's already stored - PersistSourceRow's dedup check (same hash =
skip) correctly does NOT skip these, and PushToGraph adds new, correctly-
attributed episodes/entities. This is additive, not a replacement - it
does not remove the old (already-cleaned-up-separately) wrong data, it
adds new correct data on top, same as any other re-sync would.
"""
import asyncio
import json
import uuid

from wi_ingestion.sync.runner import SyncRunner
from wi_data_access.graphiti import get_graph_service

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")
CONNECTION_ID = uuid.UUID("c5695941-51a6-4783-817e-60e0d38b8e30")


class _FakeConnector:
    def __init__(self, connection_id):
        self.config = type("Config", (), {"connection_id": connection_id})()

    async def get_sync_state(self):
        return {}


async def _items(raw_items):
    for item in raw_items:
        yield item


async def main():
    with open("staged_raw_items.json") as f:
        staged = json.load(f)

    graph_service = get_graph_service()
    await graph_service.initialize()
    runner = SyncRunner(graph_service)
    connector = _FakeConnector(CONNECTION_ID)

    print(f"=== Reprocessing calendar: {len(staged['events'])} items ===", flush=True)
    result = await runner.sync_connector(
        USER_ID, connector, "calendar", "FULL", _items(staged["events"]),
    )
    print(f"=== calendar reprocess done: {result} ===", flush=True)

    await graph_service.close()
    print("ALL DONE")


asyncio.run(main())
