"""One wallet per account and its append-only, content-free audit trail."""
import uuid
from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin

CREDITS = sa.Numeric(18, 8)


class CreditWallet(Base, TimestampMixin):
    __tablename__ = "credit_wallets"
    __table_args__ = (sa.CheckConstraint("balance >= 0", name="ck_credit_balance"),)

    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    balance: Mapped[Decimal] = mapped_column(CREDITS, server_default="0")
    welcome_pending: Mapped[Decimal] = mapped_column(CREDITS, server_default="0")


class CreditTransaction(Base):
    __tablename__ = "credit_transactions"
    __table_args__ = (
        sa.CheckConstraint("kind IN ('grant','call','charge','topup','purchase')", name="ck_credit_kind"),
        sa.CheckConstraint("kind != 'call' OR (credits = 0 AND cost_usd >= 0 AND cost_usd IS NOT NULL AND request_id IS NOT NULL)",
                           name="ck_credit_call"),
        sa.CheckConstraint("kind != 'charge' OR (credits <= 0 AND request_id IS NOT NULL)", name="ck_credit_charge"),
        sa.Index("uq_credit_grant", "user_id", "activity", unique=True, postgresql_where=sa.text("kind = 'grant'")),
        sa.Index("uq_credit_charge", "request_id", unique=True, postgresql_where=sa.text("kind = 'charge'")),
        sa.Index("uq_credit_call", "reference", unique=True, postgresql_where=sa.text("kind = 'call'")),
        sa.Index("uq_credit_topup", "reference", unique=True, postgresql_where=sa.text("kind = 'topup'")),
        sa.Index("ix_credit_user_time", "user_id", "created_at", "id"),
        sa.Index("ix_credit_request", "request_id", postgresql_where=sa.text("request_id IS NOT NULL")),
    )
    id: Mapped[int] = mapped_column(sa.BigInteger, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(sa.String(12))
    credits: Mapped[Decimal] = mapped_column(CREDITS, server_default="0")
    balance_after: Mapped[Decimal | None] = mapped_column(CREDITS)
    request_id: Mapped[uuid.UUID | None]
    channel: Mapped[str | None] = mapped_column(sa.String(12))
    activity: Mapped[str | None] = mapped_column(sa.String(32))
    feature: Mapped[str | None] = mapped_column(sa.String(64))
    model: Mapped[str | None] = mapped_column(sa.String(128))
    input_tokens: Mapped[int | None]
    cached_tokens: Mapped[int | None]
    cache_write_tokens: Mapped[int | None]
    audio_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    cost_usd: Mapped[Decimal | None] = mapped_column(sa.Numeric(18, 10))
    price_version: Mapped[str | None] = mapped_column(sa.String(16))
    reference: Mapped[str | None] = mapped_column(sa.String(255))
    note: Mapped[str | None] = mapped_column(sa.String(255))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
