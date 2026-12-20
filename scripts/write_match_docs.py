"""Writes the match document (wi_expert/expert_chats/match_doc.py, matching
plan 2.2) for every finished expert whose document is missing or stale. One
model call each; a second run writes nothing. The matcher also rewrites a
stale document by itself in the background, so this is only the first fill.

    python scripts/write_match_docs.py --dry-run       # only counts
    python scripts/write_match_docs.py --production    # a real database, only with this flag

In production it runs inside the wi-expert container (railway ssh, passed on
stdin) and is recorded in docs/security/ACCESS_LOG.md. Prints only counts.
"""
import asyncio
import sys

from sqlalchemy import select
from sqlalchemy.engine import make_url

from wi_common.config import get_settings
from wi_common.db.models import Expert
from wi_common.db.session import db_manager
from wi_expert.expert_chats import match_doc
from wi_expert.expert_chats.expert_profile import profile_of


def ensure_allowed(url: str, env: str, production: bool) -> None:
    host = make_url(url).host or ""
    if host not in ("", "localhost", "127.0.0.1", "::1") and not production:
        raise RuntimeError("Refusing: DATABASE_URL is not this machine. Pass --production to write a real database.")
    if env == "production" and not production:
        raise RuntimeError("Refusing: APP_ENV is production. Pass --production on purpose.")


async def main(production: bool, dry_run: bool) -> None:
    settings = get_settings()
    ensure_allowed(settings.database.url, settings.app.env, production)
    async with db_manager.session() as session:
        experts = (await session.execute(select(Expert).where(
            Expert.lifecycle != "onboarding", Expert.blocked_reason.is_(None)))).scalars().all()
        todo = [e.id for e in experts if match_doc.is_stale(e, await profile_of(session, e))]
    print(f"live experts={len(experts)} to_write={len(todo)}")
    if not dry_run:
        results = [await match_doc.write_for(expert_id) for expert_id in todo]
        print(f"written={sum(results)} failed={len(results) - sum(results)}")
    await db_manager.engine.dispose()


if __name__ == "__main__":
    args = sys.argv[1:]
    try:
        asyncio.run(main("--production" in args, "--dry-run" in args))
    except RuntimeError as error:
        sys.exit(str(error))
