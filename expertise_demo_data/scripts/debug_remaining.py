import asyncio
import uuid
from datetime import datetime, timezone

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user
from wi_super_root.query.structured import compute_cross_type_result, compute_finance_result

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


async def main():
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)

    print("=== Does a 'Recruiting' Topic node exist at all? ===")
    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (t:Entity {group_id: $group_id}) WHERE 'Topic' IN labels(t) AND toLower(t.name) CONTAINS 'recruit' "
        "RETURN t.name AS name",
        group_id=group_id,
    )
    print([r["name"] for r in records])

    print("\n=== compute_cross_type_result for Gardening (raw dict) ===")
    result = await compute_cross_type_result(USER_ID, ["Gardening"], None)
    print(result)

    print("\n=== compute_finance_result for HDFC last week (real date range) ===")
    since = datetime(2026, 9, 18, tzinfo=timezone.utc)
    until = datetime(2026, 9, 25, tzinfo=timezone.utc)
    result2 = await compute_finance_result(USER_ID, {"finance_metric": "sum", "banks": ["HDFC Bank"]}, since, until)
    print(result2)

    await gs.close()


asyncio.run(main())
