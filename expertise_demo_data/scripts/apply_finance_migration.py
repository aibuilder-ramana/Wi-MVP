"""Applies the exact DDL from
wi_ingestion/migrations/versions/20260924_1700_9e2c7b41a5d3_add_financial_transactions.py
directly via SQLAlchemy, and stamps alembic_version so a later real
`alembic upgrade head` recognizes this revision as already applied
instead of trying (and failing) to recreate the table.
"""
import asyncio
import os

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine


async def main():
    engine = create_async_engine(os.environ["DATABASE_URL"])
    async with engine.begin() as conn:
        current = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar()
        print(f"Current alembic version: {current}")
        if current != "4776b62f7af7":
            print("UNEXPECTED current version - not proceeding, check manually.")
            return

        await conn.execute(text("""
            CREATE TABLE financial_transactions (
                id UUID NOT NULL,
                user_id UUID NOT NULL,
                connection_id UUID NOT NULL,
                raw_item_id VARCHAR(255) NOT NULL,
                bank VARCHAR(100),
                merchant VARCHAR(255) NOT NULL,
                amount NUMERIC(12, 2) NOT NULL,
                currency VARCHAR(10) NOT NULL,
                transaction_type VARCHAR(20) NOT NULL,
                occurred_at TIMESTAMP WITH TIME ZONE NOT NULL,
                created_at TIMESTAMP WITH TIME ZONE NOT NULL,
                updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
                PRIMARY KEY (id),
                FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
                FOREIGN KEY(connection_id) REFERENCES google_connections (id) ON DELETE CASCADE,
                CONSTRAINT uq_connection_raw_item_finance UNIQUE (connection_id, raw_item_id)
            )
        """))
        await conn.execute(text(
            "CREATE INDEX ix_financial_transactions_user_id ON financial_transactions (user_id)"
        ))
        await conn.execute(text(
            "CREATE INDEX ix_financial_transactions_occurred_at ON financial_transactions (occurred_at)"
        ))
        await conn.execute(text(
            "CREATE INDEX ix_financial_transactions_merchant ON financial_transactions (merchant)"
        ))
        await conn.execute(text(
            "UPDATE alembic_version SET version_num = '9e2c7b41a5d3'"
        ))
        print("Table created, indexes created, alembic_version stamped to 9e2c7b41a5d3.")

    await engine.dispose()


asyncio.run(main())
