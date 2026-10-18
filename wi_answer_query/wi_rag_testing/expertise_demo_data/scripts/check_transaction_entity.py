"""Zero-LLM-cost check: is 'Transaction' ever picked as an entity type at
all during ingestion, or is the problem upstream of field population -
the type itself never gets chosen for financial emails?
"""
import asyncio
import uuid

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


async def main():
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)

    print("=== All distinct entity labels present in the graph for this user ===")
    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (n:Entity {group_id: $group_id}) UNWIND labels(n) AS lbl "
        "WITH lbl WHERE lbl <> 'Entity' "
        "RETURN lbl, count(*) AS c ORDER BY c DESC",
        group_id=group_id,
    )
    for r in records:
        print(f"  {r['lbl']}: {r['c']}")

    print("\n=== Sample of any node labeled Transaction, all its properties ===")
    records2, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (n:Entity {group_id: $group_id}) WHERE 'Transaction' IN labels(n) "
        "RETURN properties(n) AS props LIMIT 5",
        group_id=group_id,
    )
    for r in records2:
        print(f"  {r['props']}")
    print(f"  (total matched: {len(records2)})")

    await gs.close()


asyncio.run(main())
