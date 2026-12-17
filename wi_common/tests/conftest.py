"""Shared by every wi_common test module."""
import asyncio
import os

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from wi_common.security.gate import EXPERT_SUMMARY_PATH
from wi_web_service.auth import store
from wi_web_service.experts.gate import use_client


@pytest.fixture(autouse=True)
def _fresh_auth_store():
    """wi_web_service's rate limits, login codes and used links in memory,
    fresh per test. The Postgres store has its own live-database tests
    (test_web_auth_store.py)."""
    previous = store.use(store.MemoryStore())
    yield
    store.use(previous)


@pytest.fixture(autouse=True)
def _no_expert_server():
    """wi-expert as the web's gate sees it when there is none to reach: GET
    /api/me asks it for the user's expert summary (expert_gate/summary.py),
    and the answer here is "no expert"; anything else is a 404. Tests of the
    gate swap in their own wi-expert (use_client)."""
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == EXPERT_SUMMARY_PATH:
            return httpx.Response(200, json=None)
        return httpx.Response(404, json={"detail": "Not Found"})

    previous = use_client(httpx.AsyncClient(transport=httpx.MockTransport(answer), base_url="http://wi-expert"))
    yield
    use_client(previous)


@pytest.fixture(scope="session", autouse=True)
def _vector_extension():
    """The twin tables use pgvector: create it once on the disposable database.

    The CI image is pgvector/pgvector:pg16 (and docker-compose matches); a
    fresh database has the extension files but not the extension itself. The
    local database already has it, so this is a no-op there.
    """
    url = os.environ.get("NUDGES_TEST_DATABASE_URL")
    if not url:
        return

    async def ensure() -> None:
        engine = create_async_engine(url, poolclass=NullPool)
        async with engine.begin() as conn:
            present = await conn.scalar(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
            if not present:
                await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await engine.dispose()

    asyncio.run(ensure())
