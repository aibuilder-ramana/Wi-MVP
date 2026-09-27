import asyncio
import uuid

from sqlalchemy import select

from wi_data_access.graphiti import get_graph_service
from wi_data_access.graphiti.service import group_id_for_user
from wi_data_access.models import IngestionDocument, SourceType
from wi_data_access.utils.database import db_manager
from wi_super_root.query.structured._shared import matching_episodes

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


async def main():
    episodes = await matching_episodes(USER_ID, ["travel"], None, source="calendar")
    print(f"matching_episodes found {len(episodes)} episodes:")
    for e in episodes:
        print(" ", e["uuid"], "-", e.get("name"))

    episode_uuids = [e["uuid"] for e in episodes]
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(IngestionDocument.source_id, IngestionDocument.graphiti_episode_uuid)
            .where(IngestionDocument.source_type == SourceType.CALENDAR_EVENT.value)
        )).all()
    print(f"\nTotal calendar IngestionDocument rows (all, unfiltered): {len(rows)}")
    doc_episode_uuids = {r[1] for r in rows}
    matched = [uid for uid in episode_uuids if uid in doc_episode_uuids]
    unmatched = [uid for uid in episode_uuids if uid not in doc_episode_uuids]
    print(f"Of the {len(episode_uuids)} matching episodes, {len(matched)} have an IngestionDocument row, {len(unmatched)} do NOT")
    for uid in unmatched:
        name = next(e.get("name") for e in episodes if e["uuid"] == uid)
        print("  UNMATCHED:", uid, "-", name)


asyncio.run(main())
