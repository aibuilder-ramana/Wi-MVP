"""Runs the staged 471 emails + 100 events through the REAL ingestion
pipeline (SyncRunner.sync_connector) - not a shortcut/direct loop, since
that's what creates a real SyncJob record and per-item
ingestion_item_events rows (needed for the ingestion_noise_check golden
cases), and respects the same item_concurrency limit a real sync would.

Does NOT include the reschedule sequences - those must be ingested
separately and sequentially afterward, see ingest_reschedule_sequences.py.

Usage: python3 run_main_batch_ingestion.py --connection-id <uuid>
"""
import asyncio
import json
import sys
import uuid

from wi_data_access.graphiti import get_graph_service
from wi_ingestion.sync.runner import SyncRunner

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


class _FakeConnector:
    """Satisfies the two things SyncRunner.sync_connector actually reads
    off a connector - no real Gmail/Calendar API access needed since
    these items are already fully "fetched" (staged) content, not
    something to fetch live.
    """
    def __init__(self, connection_id):
        self.config = type("Config", (), {"connection_id": connection_id})()

    async def get_sync_state(self):
        return {}


async def _items(raw_items):
    for item in raw_items:
        yield item


async def main():
    if "--connection-id" not in sys.argv:
        print("Usage: python3 run_main_batch_ingestion.py --connection-id <uuid>")
        return
    connection_id = uuid.UUID(sys.argv[sys.argv.index("--connection-id") + 1])

    with open("staged_raw_items.json") as f:
        staged = json.load(f)

    graph_service = get_graph_service()
    await graph_service.initialize()
    runner = SyncRunner(graph_service)
    connector = _FakeConnector(connection_id)

    for connector_type, items in [("gmail", staged["emails"]), ("calendar", staged["events"])]:
        print(f"=== Starting {connector_type}: {len(items)} items ===", flush=True)
        result = await runner.sync_connector(
            USER_ID, connector, connector_type, "FULL", _items(items),
        )
        print(f"=== {connector_type} done: {result} ===\n", flush=True)

    await graph_service.close()
    print("ALL DONE")


asyncio.run(main())
