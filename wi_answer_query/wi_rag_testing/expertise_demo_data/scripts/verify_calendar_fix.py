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
        WHERE ep.content CONTAINS 'Jack Evans'
        RETURN ep.content AS content ORDER BY ep.created_at DESC LIMIT 3
        """,
        group_id=group_id,
    )
    for r in records:
        print("---")
        print(r["content"][:500])
    await gs.close()


asyncio.run(main())
