import asyncio
import uuid

from sqlalchemy import select

from wi_data_access.models import GmailMessage, IngestionDocument
from wi_data_access.utils.database import db_manager

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")


async def main():
    async with db_manager.session() as session:
        total = (await session.execute(
            select(IngestionDocument).where(
                IngestionDocument.user_id == USER_ID, IngestionDocument.source_type == "GMAIL_MESSAGE"
            )
        )).scalars().all()
        print(f"Total gmail IngestionDocument rows: {len(total)}")
        with_episode = [d for d in total if d.graphiti_episode_uuid]
        print(f"With graphiti_episode_uuid populated: {len(with_episode)}")

        joined = (await session.execute(
            select(GmailMessage.sender_email, GmailMessage.sender_name, IngestionDocument.graphiti_episode_uuid)
            .join(IngestionDocument, IngestionDocument.source_id == GmailMessage.id)
            .where(IngestionDocument.source_type == "GMAIL_MESSAGE")
            .limit(5)
        )).all()
        print("\nSample joined rows:")
        for r in joined:
            print(" ", r)


asyncio.run(main())
