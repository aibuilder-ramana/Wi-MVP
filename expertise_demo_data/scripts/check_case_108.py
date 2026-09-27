"""One-off, zero-LLM-cost check of golden case
ingestion_noise_check_synth_noise_stress_email_02 (test #108) - the case
run_golden_tests.py crashed on before it could produce a verdict. Same
logic as _check_ingestion_noise() there, just standalone so it can run
without re-running anything else in the suite.
"""
import asyncio
import uuid

from sqlalchemy import text

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user
from wi_data_access.utils.database import db_manager

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")
RAW_ITEM_ID = "synth_noise_stress_email_02"
MERCHANT = "IRCTC"
AMOUNT = 3120.0


async def main():
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)
    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (ep:Episodic {group_id: $group_id}) "
        "WHERE toLower(ep.content) CONTAINS toLower($merchant) AND ep.content CONTAINS $amount "
        "RETURN ep.content AS content, ep.created_at AS created",
        group_id=group_id, merchant=MERCHANT, amount=f"{AMOUNT:.2f}",
    )
    print(f"Found {len(records)} matching episode(s) in graph for merchant={MERCHANT}, amount={AMOUNT}")
    for r in records:
        print("---")
        print(r["created"], str(r["content"])[:400])

    async with db_manager.session() as session:
        rows = (await session.execute(text(
            "SELECT status, error_message, created_at FROM ingestion_item_events "
            "WHERE user_id = :uid AND item_title = :raw_id"
        ), {"uid": USER_ID, "raw_id": RAW_ITEM_ID})).mappings().all()
    print(f"\ningestion_item_events rows for item_title='{RAW_ITEM_ID}': {len(rows)}")
    for row in rows:
        print(dict(row))

    if records:
        print("\nVERDICT: PASS - found in graph, was ingested, not skipped")
    elif rows and any(r["status"] == "SKIPPED" for r in rows):
        print("\nVERDICT: FAIL - wrongly SKIPPED")
    else:
        print("\nVERDICT: INCONCLUSIVE - not found in graph and no matching SKIPPED record either")


asyncio.run(main())
