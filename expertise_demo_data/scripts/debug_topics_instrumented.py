import asyncio
import uuid

from sqlalchemy import select

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user
from wi_data_access.models import GmailMessage, IngestionDocument, SourceType
from wi_data_access.utils.database import db_manager
from wi_super_root.query.structured._shared import SOURCE_PREFIX

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


async def compute_topics_for_person_traced(user_id, person_name, source="any"):
    gs = get_graph_service()
    await gs.initialize()
    group_id = group_id_for_user(user_id)
    source_prefix = SOURCE_PREFIX.get(source)
    source_clause = "AND ep.source_description STARTS WITH $source_prefix" if source_prefix else ""

    records, _, _ = await gs._graphiti.driver.execute_query(
        f"""
        MATCH (p:Entity {{group_id: $group_id}}) WHERE 'Person' IN labels(p)
          AND toLower(p.name) = toLower($person_name)
        MATCH (ep:Episodic)-[:MENTIONS]->(p)
        WHERE true {source_clause}
        RETURN DISTINCT ep.uuid AS uuid
        """,
        group_id=group_id, person_name=person_name, source_prefix=source_prefix,
    )
    episode_uuids = {r["uuid"] for r in records}
    print("STEP1 episode_uuids:", episode_uuids)

    if source in ("email", "any"):
        async with db_manager.session() as session:
            rows = (await session.execute(
                select(IngestionDocument.graphiti_episode_uuid)
                .join(GmailMessage, IngestionDocument.source_id == GmailMessage.id)
                .where(
                    IngestionDocument.source_type == SourceType.GMAIL_MESSAGE.value,
                    GmailMessage.sender_name.ilike(person_name),
                    IngestionDocument.graphiti_episode_uuid.is_not(None),
                )
            )).scalars().all()
        print("STEP2 gmail fallback rows:", rows)
        episode_uuids.update(rows)

    print("STEP3 combined episode_uuids:", episode_uuids)

    if not episode_uuids:
        print("STEP4: empty, returning early")
        return {"person": person_name, "count": 0, "topics": []}

    records, _, _ = await gs._graphiti.driver.execute_query(
        """
        UNWIND $episode_uuids AS epuuid
        MATCH (ep:Episodic {uuid: epuuid})-[:MENTIONS]->(t:Entity {group_id: $group_id})
        WHERE 'Topic' IN labels(t)
        RETURN DISTINCT t.name AS name
        """,
        group_id=group_id, episode_uuids=list(episode_uuids),
    )
    print("STEP5 topic records:", records)
    topics = sorted({r["name"] for r in records})
    return {"person": person_name, "count": len(topics), "topics": topics}


async def main():
    result = await compute_topics_for_person_traced(USER_ID, "Zoe Patel", "email")
    print("FINAL:", result)


asyncio.run(main())
