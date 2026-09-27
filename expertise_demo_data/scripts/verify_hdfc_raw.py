import asyncio
from datetime import datetime, timezone

from sqlalchemy import select

from wi_data_access.models import FinancialTransaction
from wi_data_access.utils.database import db_manager


async def main():
    since = datetime(2026, 9, 18, tzinfo=timezone.utc)
    until = datetime(2026, 9, 25, tzinfo=timezone.utc)
    async with db_manager.session() as session:
        rows = (await session.execute(
            select(FinancialTransaction).where(
                FinancialTransaction.bank.ilike("%HDFC%"),
                FinancialTransaction.occurred_at >= since,
                FinancialTransaction.occurred_at < until,
            )
        )).scalars().all()
    for r in rows:
        print(r.merchant, r.amount, r.occurred_at)
    print("TOTAL:", sum(float(r.amount) for r in rows))


asyncio.run(main())
