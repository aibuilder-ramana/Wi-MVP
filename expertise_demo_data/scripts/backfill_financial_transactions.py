"""One-off backfill: the new ExtractFinancialTransaction ingestion step
only fires on NEW syncs going forward - the 18 real financial emails
already ingested earlier today need this run once, directly against the
same raw source data, to populate the ledger table so it actually has
something to query.

Idempotent (same ON CONFLICT DO NOTHING as the real ingestion step) -
safe to re-run.
"""
import asyncio
import json
import uuid

from sqlalchemy.dialects.postgresql import insert as pg_insert

from wi_data_access.models import FinancialTransaction
from wi_data_access.utils.database import db_manager
from wi_ingestion.finance.parser import extract_transaction

USER_ID = uuid.UUID("1ae4fb5e-2c1c-4044-86ba-8a2ce0909a74")
CONNECTION_ID = uuid.UUID("c5695941-51a6-4783-817e-60e0d38b8e30")


async def main():
    with open("financial_emails.json") as f:
        emails = json.load(f)
    with open("noise_stress_emails.json") as f:
        emails += json.load(f)

    inserted = 0
    skipped = 0
    for e in emails:
        extracted = await extract_transaction(
            subject=e.get("subject", ""),
            body=e.get("body_text") or e.get("snippet", ""),
            sender=e.get("from", ""),
        )
        if extracted is None:
            print(f"  SKIP (no transaction found): {e['id']}")
            skipped += 1
            continue
        async with db_manager.session() as session:
            stmt = pg_insert(FinancialTransaction).values(
                user_id=USER_ID,
                connection_id=CONNECTION_ID,
                raw_item_id=str(e["id"]),
                bank=extracted.bank,
                merchant=extracted.merchant,
                amount=extracted.amount,
                currency=extracted.currency,
                transaction_type=extracted.transaction_type,
                occurred_at=extracted.occurred_at,
            ).on_conflict_do_nothing(index_elements=["connection_id", "raw_item_id"])
            await session.execute(stmt)
        print(f"  OK: {e['id']} -> {extracted.merchant} {extracted.amount} {extracted.currency}")
        inserted += 1

    print(f"\nDone: {inserted} inserted/upserted, {skipped} skipped (no transaction detected).")


asyncio.run(main())
