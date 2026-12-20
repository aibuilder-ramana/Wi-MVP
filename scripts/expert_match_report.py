"""How the expert card is doing (owner, 2026-12-19, matching plan 1.4): for the
cards shown in the last N days, how many people opened the chat, wrote to the
expert, and booked a call - real experts and demo stand-ins apart, with the
average fit. Read-only; prints only counts, never a message or a name.

    python scripts/expert_match_report.py              # last 30 days, local DATABASE_URL
    python scripts/expert_match_report.py --days 7

In production, inside wi-expert (the image has no scripts/; pass it on stdin):
    railway ssh --service wi-expert -- "sh -c 'cd /tmp && python - --days 30'" < scripts/expert_match_report.py

Opened = the question the card held reached the expert (the person opened the
chat). Wrote = the person sent a message of their own after the card. Booked =
a consultation in that chat after the card. How often the matcher ran and
found nobody is in the logs ("expert match", picked=null).
"""
import asyncio
import sys

from sqlalchemy import text

from wi_common.db.session import db_manager

_REPORT = text("""
WITH cards AS (
    SELECT s.id, s.created_at, s.fit_score, e.is_dummy, c.id AS chat_id
    FROM expert_suggestions s
    JOIN experts e ON e.id = s.expert_id
    LEFT JOIN expert_chats c ON c.user_id = s.user_id AND c.expert_id = s.expert_id
    WHERE s.created_at > now() - make_interval(days => :days)
)
SELECT
    CASE WHEN is_dummy THEN 'demo' ELSE 'real' END AS kind,
    count(*) AS shown,
    count(*) FILTER (WHERE EXISTS (
        SELECT 1 FROM expert_chat_messages m WHERE m.chat_id = cards.chat_id
        AND m.created_at >= cards.created_at AND m.status <> 'held' AND m.sender = 'user')) AS opened,
    count(*) FILTER (WHERE (
        SELECT count(*) FROM expert_chat_messages m WHERE m.chat_id = cards.chat_id
        AND m.created_at > cards.created_at AND m.sender = 'user') > 1) AS wrote,
    count(*) FILTER (WHERE EXISTS (
        SELECT 1 FROM expert_consultations x WHERE x.chat_id = cards.chat_id
        AND x.created_at >= cards.created_at)) AS booked,
    round(avg(fit_score)::numeric, 2) AS avg_fit
FROM cards GROUP BY 1 ORDER BY 1 DESC
""")


async def main(days: int) -> None:
    async with db_manager.session() as session:
        rows = (await session.execute(_REPORT, {"days": days})).all()
    print(f"Expert cards, last {days} days")
    print(f"{'kind':6}{'shown':>7}{'opened':>8}{'wrote':>7}{'booked':>8}{'avg fit':>9}")
    for kind, shown, opened, wrote, booked, fit in rows:
        print(f"{kind:6}{shown:>7}{opened:>8}{wrote:>7}{booked:>8}{fit if fit is not None else '-':>9}")
    if not rows:
        print("no cards")
    await db_manager.engine.dispose()


if __name__ == "__main__":
    args = sys.argv[1:]
    asyncio.run(main(int(args[args.index("--days") + 1]) if "--days" in args else 30))
