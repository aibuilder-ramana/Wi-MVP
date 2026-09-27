"""Reproduces exactly what alembic's env.py does (async engine + NullPool +
run_sync), to isolate whether that specific pattern is what's hanging."""
import asyncio
import time

from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import create_async_engine

from wi_data_access.config import get_settings


async def main():
    settings = get_settings()
    url = settings.database.url_sync.replace("postgresql+psycopg2", "postgresql+asyncpg")
    print(f"[{time.time():.1f}] connecting...", flush=True)
    connectable = create_async_engine(url, poolclass=pool.NullPool)
    print(f"[{time.time():.1f}] engine created, opening connection...", flush=True)
    async with connectable.connect() as connection:
        print(f"[{time.time():.1f}] connected, running query...", flush=True)
        result = await connection.execute(text("SELECT 1"))
        print(f"[{time.time():.1f}] query result: {result.scalar()}", flush=True)
    await connectable.dispose()
    print(f"[{time.time():.1f}] done", flush=True)


asyncio.run(main())
