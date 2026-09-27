import asyncio
import uuid

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user
from wi_super_root.query.structured._shared import SOURCE_PREFIX

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


async def main():
    source = "email"
    person_name = "Zoe Patel"
    source_prefix = SOURCE_PREFIX.get(source)
    source_clause = "AND ep.source_description STARTS WITH $source_prefix" if source_prefix else ""
    print("source_prefix:", repr(source_prefix))
    print("source_clause:", repr(source_clause))

    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)
    print("group_id:", repr(group_id))

    query = f"""
        MATCH (p:Entity {{group_id: $group_id}}) WHERE 'Person' IN labels(p)
          AND toLower(p.name) = toLower($person_name)
        MATCH (ep:Episodic)-[:MENTIONS]->(p)
        WHERE true {source_clause}
        RETURN DISTINCT ep.uuid AS uuid
        """
    print("QUERY:", query)

    records, _, _ = await gs._graphiti.driver.execute_query(
        query, group_id=group_id, person_name=person_name, source_prefix=source_prefix,
    )
    print("record count:", len(records))
    for r in records:
        print(dict(r))

    await gs.close()


asyncio.run(main())
