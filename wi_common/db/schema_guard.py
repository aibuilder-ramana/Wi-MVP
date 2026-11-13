"""Refuse to start code that is older than the database.

If the database's Alembic revision is not one this code's migration folder
knows, the database was migrated by newer code: this build is stale. Running
it anyway breaks silently - e.g. on 2026-11-10 an old build was deployed
over a migrated database and the nudges worker crashed on a dropped column
for hours, while old, removed endpoints were served again.

Every service calls ensure_code_matches_database() at startup. Raising stops
the process, so Railway's health check never passes and the previous
deployment keeps serving.

A database with no alembic_version table (a fresh local one) is allowed.
"""
import logging
import re
from pathlib import Path
from typing import Set

from sqlalchemy import text

from .session import db_manager

logger = logging.getLogger("wi_common.db.schema_guard")

VERSIONS_DIR = Path(__file__).parent / "migrations" / "versions"
_REVISION = re.compile(r"^revision(?:\s*:\s*str)?\s*=\s*['\"]([0-9a-f]+)['\"]", re.MULTILINE)


class StaleCodeError(RuntimeError):
    pass


def known_revisions(versions_dir: Path = VERSIONS_DIR) -> Set[str]:
    revisions = set()
    for path in versions_dir.glob("*.py"):
        match = _REVISION.search(path.read_text(encoding="utf-8"))
        if match:
            revisions.add(match.group(1))
    return revisions


async def database_revision() -> str:
    async with db_manager.session() as session:
        exists = (await session.execute(text("SELECT to_regclass('alembic_version') IS NOT NULL"))).scalar()
        if not exists:
            return ""
        return (await session.execute(text("SELECT version_num FROM alembic_version LIMIT 1"))).scalar() or ""


async def ensure_code_matches_database(service: str) -> None:
    current = await database_revision()
    if not current:
        logger.warning("schema guard: no alembic_version table, skipping", extra={"service": service})
        return
    if current not in known_revisions():
        message = (
            f"{service}: this build is older than the database (database is at migration {current}, "
            "which this code does not have). Refusing to start. Deploy from an up-to-date main."
        )
        logger.critical(message)
        raise StaleCodeError(message)
    logger.info("schema guard: code matches database", extra={"service": service, "revision": current})
