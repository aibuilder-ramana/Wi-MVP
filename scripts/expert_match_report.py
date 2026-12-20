"""Per expert, for the last N days (owner, 2026-12-20): how many times Wi
recommended them (an expert card under an answer) and how many calls were
booked with them - from a card, the expert chat or their public page, all the
same. Canceled calls are left out. Read-only; prints counts and headlines only.

    python scripts/expert_match_report.py              # last 30 days, local DATABASE_URL
    python scripts/expert_match_report.py --days 7

In production, inside wi-expert (the image has no scripts/; pass it on stdin):
    railway ssh --service wi-expert -- "sh -c 'cd /tmp && python - --days 30'" < scripts/expert_match_report.py
"""
import asyncio
import sys

from sqlalchemy import text

from wi_common.db.session import db_manager

_REPORT = text("""
SELECT coalesce(e.profile->>'headline', '') AS headline, e.is_dummy,
    (SELECT count(*) FROM expert_suggestions s
     WHERE s.expert_id = e.id AND s.created_at > now() - make_interval(days => :days)) AS recommended,
    (SELECT count(*) FROM expert_consultations c
     WHERE c.expert_id = e.id AND c.status = 'booked'
       AND c.created_at > now() - make_interval(days => :days)) AS booked
FROM experts e
WHERE e.lifecycle <> 'onboarding'
ORDER BY recommended DESC, booked DESC, headline
""")


async def main(days: int) -> None:
    async with db_manager.session() as session:
        rows = (await session.execute(_REPORT, {"days": days})).all()
    await db_manager.engine.dispose()
    print(f"Last {days} days: times recommended and calls booked, per expert")
    print(f"{'recommended':>12}{'booked':>8}  expert")
    for headline, dummy, recommended, booked in rows:
        if recommended or booked:
            print(f"{recommended:>12}{booked:>8}  {headline[:60]}{' (demo)' if dummy else ''}")
    print(f"{sum(r[2] for r in rows):>12}{sum(r[3] for r in rows):>8}  total")


if __name__ == "__main__":
    args = sys.argv[1:]
    asyncio.run(main(int(args[args.index("--days") + 1]) if "--days" in args else 30))
