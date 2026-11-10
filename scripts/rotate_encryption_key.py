"""Re-encrypts every stored Google refresh token under the current key.

Rotation: set ENCRYPTION_KEY="<new>,<old>" on every service and deploy,
run this once (anywhere with DATABASE_URL and that ENCRYPTION_KEY), then
set ENCRYPTION_KEY="<new>" and deploy again. Prints only counts.

    python scripts/rotate_encryption_key.py
"""
import asyncio

from sqlalchemy import select

from wi_common.db.models import GoogleConnection
from wi_common.db.session import db_manager
from wi_common.security.encryption import TokenEncryption


async def main() -> None:
    encryption = TokenEncryption()
    rotated = 0
    async with db_manager.session() as session:
        connections = (await session.execute(select(GoogleConnection))).scalars().all()
        for connection in connections:
            if connection.encrypted_refresh_token:
                connection.encrypted_refresh_token = encryption.rotate(connection.encrypted_refresh_token)
                rotated += 1
    print(f"re-encrypted {rotated} of {len(connections)} google connections")


if __name__ == "__main__":
    asyncio.run(main())
