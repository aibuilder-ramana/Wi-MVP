"""Feeds each reschedule sequence through process_and_ingest() one
version at a time, in order, awaiting each to fully complete (including
Graphiti's graph write) before starting the next - this is what makes it
a genuine "the same meeting got rescheduled over time" test rather than
several concurrent, unordered writes about one event racing each other.

Run this SEPARATELY from the main staged_raw_items.json batch ingestion,
after it, on the wi-ingestion container (needs GraphService + Postgres).

Uses a plain relative path for reschedule_sequences.json (not the local
source_data/ layout) - this file gets transferred standalone to /tmp on
the container, same convention as run_golden_tests.py, so
reschedule_sequences.json needs to be copied alongside it into that same
/tmp directory.
"""
import asyncio
import json
import sys
import uuid

from wi_data_access.graphiti import get_graph_service
from wi_ingestion.sync.runner import SyncRunner

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")
# Same connection_id the main batch used - reuse whatever's on record for
# this user's active Google connection at ingestion time.
CONNECTION_ID = None  # set via --connection-id, see main()


async def main():
    global CONNECTION_ID
    if "--connection-id" not in sys.argv:
        print("Usage: python3 ingest_reschedule_sequences.py --connection-id <uuid>")
        print("(Look it up: SELECT id FROM google_connections WHERE user_id = "
              f"'{USER_ID}' AND status = 'ACTIVE')")
        return
    CONNECTION_ID = uuid.UUID(sys.argv[sys.argv.index("--connection-id") + 1])

    with open("reschedule_sequences.json") as f:
        sequences = json.load(f)

    graph_service = get_graph_service()
    await graph_service.initialize()
    runner = SyncRunner(graph_service)

    for seq in sequences:
        print(f"=== {seq['title']} ({seq['event_id']}) - {len(seq['versions'])} versions ===")
        for i, version in enumerate(seq["versions"]):
            print(f"  [{i+1}/{len(seq['versions'])}] start_time={version['start_time']} "
                  f"(google_updated_at={version['google_updated_at']})")
            result = await runner.process_and_ingest(
                USER_ID, CONNECTION_ID, "calendar", version,
            )
            print(f"    -> {result}")
        print()

    await graph_service.close()
    print("Done. Now verify: ask 'When is my <title>?' for each sequence and confirm it "
          "returns the FINAL version's start_time, not an earlier one.")


asyncio.run(main())
