"""Code-level financial transaction ledger - the source of truth for any
question that requires an exact count/sum/comparison over money.

Exists because Graphiti's LLM entity extraction was found (2026-09, via
direct graph inspection) to never create a typed Transaction node for any
real payment - it models "who paid whom" as a plain Organization-to-
Organization edge instead, leaving the rupee amount trapped inside a
free-text fact string with no queryable numeric field.

The ingestion-time extractor that used to populate this table
(wi_ingestion/finance/parser.py, a narrow per-email LLM call) was removed
2026-09-30 - not required for now. This model and the query-side reader
(wi_super_root/query/structured/finance.py) stay, since existing rows
already in Postgres are still real data a "how much did I spend" question
should be able to read; only the write path is gone until re-added.
"""
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin, UUIDMixin


class FinancialTransaction(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "financial_transactions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("google_connections.id", ondelete="CASCADE"), nullable=False
    )
    # The source email's id - unique per connection, used for idempotent
    # upsert (same email re-ingested on a repeat sync must not double-count).
    raw_item_id: Mapped[str] = mapped_column(String(255), nullable=False)
    bank: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    merchant: Mapped[str] = mapped_column(String(255), nullable=False)
    amount: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    # No default - the (now-removed) extractor refused to guess a currency
    # it wasn't sure of (an earlier version defaulted to INR, which
    # silently mislabeled non-Indian amounts); a row only ever got
    # inserted once a real currency was actually stated or inferable from
    # a symbol.
    currency: Mapped[str] = mapped_column(String(10), nullable=False)
    transaction_type: Mapped[str] = mapped_column(String(20), nullable=False)  # debit | credit | upi | refund
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("connection_id", "raw_item_id", name="uq_connection_raw_item_finance"),
        Index("ix_financial_transactions_user_id", "user_id"),
        Index("ix_financial_transactions_occurred_at", "occurred_at"),
        Index("ix_financial_transactions_merchant", "merchant"),
    )
