"""Best-effort financial-transaction extraction from a Gmail item, run
alongside (never instead of) the normal graph ingestion below - see
wi_ingestion/finance/parser.py's module docstring for why this exists as
a separate, code-level ledger (and why it's an LLM call, not regex)
rather than relying on Graphiti's graph extraction for money amounts.

Reads ctx.raw_item directly (not ctx.processed) so it doesn't depend on
ProcessRawItem having run first, and never sets ctx.result - a miss or
DB hiccup here must never short-circuit or fail the real ingestion
pipeline; the graph write is still what matters for retrieval, this
table is additive.
"""
import logging

from sqlalchemy.dialects.postgresql import insert as pg_insert

from wi_data_access.models import FinancialTransaction
from wi_data_access.pipeline import Step
from wi_data_access.utils.database import db_manager

from ....finance.parser import extract_transaction
from ..context import IngestionContext

logger = logging.getLogger("wi_ingestion")


class ExtractFinancialTransaction(Step[IngestionContext]):
    async def run(self, ctx: IngestionContext) -> None:
        if ctx.connector_type != "gmail" or not isinstance(ctx.raw_item, dict):
            return
        try:
            extracted = await extract_transaction(
                subject=ctx.raw_item.get("subject", ""),
                body=ctx.raw_item.get("body_text") or ctx.raw_item.get("snippet", ""),
                sender=ctx.raw_item.get("from", ""),
            )
            if extracted is None:
                return
            raw_item_id = str(ctx.raw_item.get("id"))
            async with db_manager.session() as session:
                stmt = pg_insert(FinancialTransaction).values(
                    user_id=ctx.user_id,
                    connection_id=ctx.connection_id,
                    raw_item_id=raw_item_id,
                    bank=extracted.bank,
                    merchant=extracted.merchant,
                    amount=extracted.amount,
                    currency=extracted.currency,
                    transaction_type=extracted.transaction_type,
                    occurred_at=extracted.occurred_at,
                ).on_conflict_do_nothing(
                    index_elements=["connection_id", "raw_item_id"],
                )
                await session.execute(stmt)
        except Exception:
            logger.exception(
                "ExtractFinancialTransaction failed for item %s",
                ctx.raw_item.get("id") if isinstance(ctx.raw_item, dict) else None,
            )
