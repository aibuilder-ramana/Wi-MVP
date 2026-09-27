"""Directly queries Neo4j to prove real Graphiti episodes/entities/edges are
being written during the running ingestion, not just DB event rows -
verification requested after the ingestion looked "too fast" for real LLM
extraction (it isn't - item_concurrency=4 means the apparent per-email rate
is 4x faster than the real per-item latency).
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

    records, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (ep:Episodic {group_id: $group_id}) RETURN count(ep) AS c",
        group_id=group_id,
    )
    print("total episodes for user:", records[0]["c"])

    records2, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (ep:Episodic {group_id: $group_id}) WHERE ep.content CONTAINS 'Air Travel' "
        "RETURN ep.content AS c, ep.created_at AS created LIMIT 3",
        group_id=group_id,
    )
    for r in records2:
        print("---")
        print(r["created"], str(r["c"])[:300])

    entcount, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (n:Entity {group_id: $group_id}) RETURN count(n) AS c",
        group_id=group_id,
    )
    print("total entity nodes:", entcount[0]["c"])

    edgecount, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (:Entity {group_id: $group_id})-[r:RELATES_TO]->(:Entity) RETURN count(r) AS c",
        group_id=group_id,
    )
    print("total edges:", edgecount[0]["c"])

    recent, _, _ = await gs._graphiti.driver.execute_query(
        "MATCH (ep:Episodic {group_id: $group_id}) RETURN ep.created_at AS created "
        "ORDER BY ep.created_at DESC LIMIT 5",
        group_id=group_id,
    )
    print("5 most recent episode timestamps:", [r["created"] for r in recent])

    await gs.close()


asyncio.run(main())
