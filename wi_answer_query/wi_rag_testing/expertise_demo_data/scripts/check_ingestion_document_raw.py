import asyncio

from sqlalchemy import select, func

from wi_data_access.models import GmailMessage, IngestionDocument
from wi_data_access.utils.database import db_manager


async def main():
    async with db_manager.session() as session:
        total = (await session.execute(select(func.count()).select_from(IngestionDocument))).scalar()
        print(f"Total IngestionDocument rows (all users, all types): {total}")

        by_type = (await session.execute(
            select(IngestionDocument.source_type, func.count()).group_by(IngestionDocument.source_type)
        )).all()
        print("by source_type:", by_type)

        gm_total = (await session.execute(select(func.count()).select_from(GmailMessage))).scalar()
        print(f"Total GmailMessage rows: {gm_total}")

        sample = (await session.execute(select(IngestionDocument).limit(3))).scalars().all()
        for d in sample:
            print(vars(d))


asyncio.run(main())
