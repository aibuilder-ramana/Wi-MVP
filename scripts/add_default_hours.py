"""Gives every finished expert who never set their weekly hours the default
hours (owner, 2026-12-20: Monday to Friday, 9:00-17:00 in their own time zone,
2 hours' notice, 14 days ahead; wi_expert/expert_calendar/default_hours.py).
Experts with hours are skipped, so a second run changes nothing.

    python scripts/add_default_hours.py --dry-run       # only counts
    python scripts/add_default_hours.py --production    # a real database, only with this flag

In production it runs inside the wi-expert container (railway ssh, passed on
stdin) and is recorded in docs/security/ACCESS_LOG.md. Prints only counts.
"""
import asyncio
import sys
from collections import Counter

from sqlalchemy import exists, select
from sqlalchemy.engine import make_url

from wi_common.config import get_settings
from wi_common.db.models import Expert, ExpertAvailability, User
from wi_common.db.session import db_manager
from wi_expert.expert_calendar import default_hours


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
            select(Expert.id, Expert.market, User.timezone).join(User, User.id == Expert.user_id).where(
                Expert.lifecycle != "onboarding",
                ~exists().where(ExpertAvailability.expert_id == Expert.id),
            )
        )).all()
        zones = Counter(default_hours.zone_for(zone, market) for _, market, zone in rows)
        print(f"experts_without_hours={len(rows)} zones={dict(zones)}")
        if dry_run:
            await session.rollback()
        else:
            session.add_all([default_hours.row_for(expert_id, default_hours.zone_for(zone, market))
                             for expert_id, market, zone in rows])
            print(f"added default hours for {len(rows)} experts")
    await db_manager.engine.dispose()


if __name__ == "__main__":
    args = sys.argv[1:]
    try:
        asyncio.run(main("--production" in args, "--dry-run" in args))
    except RuntimeError as error:
        sys.exit(str(error))
