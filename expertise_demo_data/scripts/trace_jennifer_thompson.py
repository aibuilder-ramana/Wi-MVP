import asyncio
import uuid

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


async def main():
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)
    records, _, _ = await gs._graphiti.driver.execute_query(
        """
        MATCH (ep:Episodic {group_id: $group_id})
        WHERE toLower(ep.content) CONTAINS 'childcare' OR toLower(ep.name) CONTAINS 'childcare'
        MATCH (ep)-[:MENTIONS]->(p:Entity {group_id: $group_id})
        WHERE 'Person' IN labels(p) AND p.name = 'Jennifer Thompson'
        RETURN ep.content AS content, ep.name AS name
        """,
        group_id=group_id,
    )
    print(f"Found {len(records)} matching episode(s)")
    for r in records:
        print("---")
        print("episode name:", r["name"])
        print(r["content"][:600])
    await gs.close()


asyncio.run(main())
