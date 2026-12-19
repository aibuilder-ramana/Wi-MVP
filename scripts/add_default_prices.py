"""Gives every finished expert with no price the default prices (owner,
2026-12-19: $100 an hour, ₹8,500 in India; 30 and 60 minutes). Experts who
already have any price are skipped, so a second run changes nothing.

    python scripts/add_default_prices.py                 # local Postgres (DATABASE_URL)
    python scripts/add_default_prices.py --dry-run       # only counts
    python scripts/add_default_prices.py --production    # a real database, only with this flag

In production it runs inside the wi-expert container (railway ssh) and is
recorded in docs/security/ACCESS_LOG.md. Prints only counts.
"""
import asyncio
import sys

from sqlalchemy import exists, select
from sqlalchemy.engine import make_url

from wi_common.config import get_settings
from wi_common.db.models import Expert, ExpertOffering
from wi_common.db.session import db_manager
from wi_expert.expert_onboarding import default_prices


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
        rows = (await session.execute(
            select(Expert.id, Expert.market).where(
                Expert.lifecycle != "onboarding",
                ~exists().where(ExpertOffering.expert_id == Expert.id),
            ).with_for_update()
        )).all()
        markets = {m: sum(1 for _, x in rows if x == m) for m in {m for _, m in rows}}
        print(f"experts_without_prices={len(rows)} by_market={markets}")
        if dry_run:
            await session.rollback()
        else:
            for expert_id, market in rows:
                session.add_all(default_prices.offerings_for(expert_id, market))
            print(f"added prices for {len(rows)} experts")
    await db_manager.engine.dispose()


if __name__ == "__main__":
    args = sys.argv[1:]
    try:
        asyncio.run(main("--production" in args, "--dry-run" in args))
    except RuntimeError as error:
        sys.exit(str(error))
