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
        "MATCH (t:Entity {group_id: $group_id}) WHERE 'Topic' IN labels(t) "
        "RETURN t.name AS name, t.category AS category ORDER BY t.name",
        group_id=group_id,
    )
    for r in records:
        print(r["name"], "->", r["category"])
    await gs.close()


asyncio.run(main())
