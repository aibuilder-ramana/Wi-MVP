import asyncio
import uuid

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")
SUSPECT_UUIDS = [
    "3411f88d-f6c1-4983-a5e1-ec0922681221",  # Jack Evans
    "d96de51a-8d38-42a3-819a-50047434ef3d",  # Robert Zhang
]


async def main():
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)
    for uid in SUSPECT_UUIDS:
        records, _, _ = await gs._graphiti.driver.execute_query(
            """
            MATCH (ep:Episodic)-[:MENTIONS]->(p:Entity {group_id: $group_id, uuid: $uuid})
            RETURN ep.content AS content, ep.name AS name
            """,
            group_id=group_id, uuid=uid,
        )
        print(f"=== node {uid} ===")
        for r in records:
            print("episode:", r["name"])
            print(r["content"][:500])
            print("---")
    await gs.close()


asyncio.run(main())
