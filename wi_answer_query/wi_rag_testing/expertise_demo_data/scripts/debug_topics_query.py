import asyncio
import uuid

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


async def main():
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)

    print("=== without source filter ===")
    records, _, _ = await gs._graphiti.driver.execute_query(
        """
        MATCH (p:Entity {group_id: $group_id}) WHERE 'Person' IN labels(p)
          AND toLower(p.name) = toLower($person_name)
        MATCH (ep:Episodic)-[:MENTIONS]->(p)
        RETURN DISTINCT ep.uuid AS uuid, ep.source_description AS source
        """,
        group_id=group_id, person_name="Zoe Patel",
    )
    for r in records:
        print(dict(r))

    print("\n=== with source filter (gmail) ===")
    records2, _, _ = await gs._graphiti.driver.execute_query(
        """
        MATCH (p:Entity {group_id: $group_id}) WHERE 'Person' IN labels(p)
          AND toLower(p.name) = toLower($person_name)
        MATCH (ep:Episodic)-[:MENTIONS]->(p)
        WHERE true AND ep.source_description STARTS WITH $source_prefix
        RETURN DISTINCT ep.uuid AS uuid
        """,
        group_id=group_id, person_name="Zoe Patel", source_prefix="gmail",
    )
    print(f"count: {len(records2)}")

    await gs.close()


asyncio.run(main())
