import asyncio
import uuid

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")
UUIDS = {
    "Olivia Kumar": "f5ffd02d-a973-4f38-9de5-cb4323a34c5c",
    "Olivia Lewis": "8a45ba18-e0b8-4016-a51b-20104c1d594d",
}


async def main():
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)
    for label, uid in UUIDS.items():
        records, _, _ = await gs._graphiti.driver.execute_query(
            """
            MATCH (ep:Episodic)-[:MENTIONS]->(p:Entity {group_id: $group_id, uuid: $uuid})
            RETURN ep.content AS content, ep.name AS name, ep.source_description AS source
            """,
            group_id=group_id, uuid=uid,
        )
        print(f"=== {label} ({uid}) - {len(records)} episode(s) ===")
        for r in records:
            print("source:", r["source"], "| episode:", r["name"])
            print(r["content"][:500])
            print("---")
    await gs.close()


asyncio.run(main())
