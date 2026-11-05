import asyncio

from sqlalchemy import select, func

from wi_common.db.models import GoogleConnection, User
from wi_common.db.session import db_manager


async def main():
    async with db_manager.session() as session:
        total_users = (await session.execute(select(func.count()).select_from(User))).scalar()
        connections = (await session.execute(
            select(User.id, User.phone_number, GoogleConnection.google_email, GoogleConnection.status)
            .join(GoogleConnection, GoogleConnection.user_id == User.id)
        )).all()
    print(f"Total users: {total_users}")
    print(f"Total Google connections: {len(connections)}")
    for row in connections:
        print(" ", row)


asyncio.run(main())
