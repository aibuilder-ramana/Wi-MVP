"""Writes the public page's starter questions for experts who have none yet
(owner, 2026-12-19): experts onboarded before questions were written at
onboarding, and any whose write failed then. One model call per expert, once;
experts who already have model questions of the current version are skipped,
so a second run calls the model for nobody.

    python scripts/write_expert_starters.py                 # local Postgres (DATABASE_URL)
    python scripts/write_expert_starters.py --dry-run       # only counts who would be written
    python scripts/write_expert_starters.py --production    # a real database, only with this flag

In production it runs inside the wi-expert container (railway ssh) and is
recorded in docs/security/ACCESS_LOG.md. Prints only counts and expert ids.
"""
import asyncio
import sys

from sqlalchemy import select
from sqlalchemy.engine import make_url

from wi_common.config import get_settings
from wi_common.db.models import Expert
from wi_common.db.session import db_manager
from wi_expert.expert_chats import starters


def ensure_allowed(url: str, env: str, production: bool) -> None:
    """Never a real database by accident (the same rule as seed_demo_experts.py)."""
    host = make_url(url).host or ""
    if host not in ("", "localhost", "127.0.0.1", "::1") and not production:
        raise RuntimeError("Refusing: DATABASE_URL is not this machine. Pass --production to write a real database.")
    if env == "production" and not production:
        raise RuntimeError("Refusing: APP_ENV is production. Pass --production on purpose.")


async def main(production: bool, dry_run: bool) -> None:
    settings = get_settings()
    ensure_allowed(settings.database.url, settings.app.env, production)
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(Expert.id, Expert.profile).where(Expert.lifecycle != "onboarding", Expert.blocked_reason.is_(None))
            .order_by(Expert.created_at, Expert.id)
        )).all()
    todo = [expert_id for expert_id, profile in rows if starters.needs_writing(profile)]
    print(f"public experts={len(rows)} to_write={len(todo)}")
    if dry_run:
        return
    written = failed = 0
    for expert_id in todo:
        if await starters.write_for(expert_id):
            written += 1
        else:
            failed += 1
            print(f"failed expert_id={expert_id}")
    print(f"written={written} failed={failed}")
    await db_manager.engine.dispose()


if __name__ == "__main__":
    args = sys.argv[1:]
    try:
        asyncio.run(main("--production" in args, "--dry-run" in args))
    except RuntimeError as error:
        sys.exit(str(error))
