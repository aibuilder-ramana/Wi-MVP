import asyncio
import uuid

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")
UUIDS = ["21a6b506-ddc8-4c45-b8c7-9e341630272b", "c33d8e36-e92b-425b-8a10-cc87a076236a"]


async def main():
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)
    for uid in UUIDS:
        records, _, _ = await gs._graphiti.driver.execute_query(
            "MATCH (ep:Episodic {uuid: $uid}) RETURN ep.content AS content, ep.group_id AS gid",
            uid=uid,
        )
        print("---", uid)
        for r in records:
            print("group_id:", r["gid"])
            print(r["content"][:300])

        mentions, _, _ = await gs._graphiti.driver.execute_query(
            "MATCH (ep:Episodic {uuid: $uid})-[:MENTIONS]->(n:Entity) RETURN n.name AS name, labels(n) AS labels",
            uid=uid,
        )
        print("mentions:", [(m["name"], m["labels"]) for m in mentions])
    await gs.close()


asyncio.run(main())
