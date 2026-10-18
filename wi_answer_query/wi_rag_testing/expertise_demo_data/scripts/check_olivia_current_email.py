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
        MATCH (p:Entity {group_id: $group_id, uuid: $uuid})
        RETURN p.name AS name, p.email AS email, p.summary AS summary
        """,
        group_id=group_id, uuid="8a45ba18-e0b8-4016-a51b-20104c1d594d",
    )
    for r in records:
        print("name:", r["name"])
        print("email:", r["email"])
        print("summary:", r["summary"])
    await gs.close()


asyncio.run(main())
