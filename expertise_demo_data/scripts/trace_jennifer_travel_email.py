import asyncio
import uuid

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


async def main():
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(USER_ID)

    # 1. Does the episode exist at all?
    records, _, _ = await gs._graphiti.driver.execute_query(
        """
        MATCH (ep:Episodic {group_id: $group_id})
        WHERE ep.content CONTAINS 'Europe Travel this year' AND ep.content CONTAINS 'Jennifer Thompson'
        RETURN ep.uuid AS uuid, ep.content AS content, ep.source_description AS source
        """,
        group_id=group_id,
    )
    print(f"Episodes found: {len(records)}")
    for r in records:
        print("---")
        print("uuid:", r["uuid"], "source:", r["source"])
        print(r["content"][:400])

        # 2. Does it MENTION a Person entity at all?
        mentions, _, _ = await gs._graphiti.driver.execute_query(
            """
            MATCH (ep:Episodic {uuid: $uuid})-[:MENTIONS]->(p:Entity {group_id: $group_id})
            RETURN p.name AS name, labels(p) AS labels
            """,
            uuid=r["uuid"], group_id=group_id,
        )
        print("mentions:", [(m["name"], m["labels"]) for m in mentions])

    # 3. Also check ingestion_item_events for this raw item - was it skipped?
    from sqlalchemy import text
    from wi_data_access.utils.database import db_manager
    async with db_manager.session() as session:
        rows = (await session.execute(text(
            "SELECT status, error_message FROM ingestion_item_events "
            "WHERE user_id = :uid AND item_title = :raw_id"
        ), {"uid": USER_ID, "raw_id": "synth_email_src_0007254"})).mappings().all()
    print("\ningestion_item_events for synth_email_src_0007254:")
    for row in rows:
        print(dict(row))

    await gs.close()


asyncio.run(main())
