import asyncio
import uuid

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user
from wi_super_root.query.helpers import extract_date_range

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


async def main():
    print("=== extract_date_range('How much did I spend on HDFC Bank last week?') ===")
    dr = await extract_date_range("How much did I spend on HDFC Bank last week?")
    print(dr)

    print("\n=== Person nodes named like 'Zoe Patel' ===")
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)
    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (p:Entity {group_id: $group_id}) WHERE 'Person' IN labels(p) "
        "AND toLower(p.name) CONTAINS 'zoe' AND toLower(p.name) CONTAINS 'patel' "
        "RETURN p.uuid AS uuid, p.name AS name, p.email AS email",
        group_id=group_id,
    )
    for r in records:
        print(dict(r))

    print("\n=== Episodes mentioning any of those nodes ===")
    for r in records:
        eps, _, _ = await gs._graphiti.driver.execute_query(
            "MATCH (ep:Episodic)-[:MENTIONS]->(p:Entity {uuid: $uuid}) RETURN count(ep) AS c",
            uuid=r["uuid"],
        )
        print(r["name"], "->", eps[0]["c"], "episodes")

    await gs.close()


asyncio.run(main())
