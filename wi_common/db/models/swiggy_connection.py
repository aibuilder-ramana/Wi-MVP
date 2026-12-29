"""REMOVED FEATURE (2026-12-29): Swiggy food ordering is gone from the code;
this model stays only until the next schema cleanup batch drops the
swiggy_connections table (docs/architecture/DATABASE_TABLES.md). Nothing
reads or writes it.

A user's connected Swiggy account - the credential boundary for the
Builders Club MCP integration (search/cart/order/track food on their
behalf). Mirrors GoogleConnection's shape, with one real difference:
Swiggy's access token is short-lived (5 days) AND its refresh token
rotates on every use, so - unlike Google, where only the refresh token
is ever persisted and a fresh access token is minted live on each call -
both tokens are stored here together with the access token's expiry, and
both get overwritten after every refresh.
"""
import uuid
from datetime import UTC, datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base, TimestampMixin
from .enums import SwiggyConnectionStatus


class SwiggyConnection(Base, TimestampMixin):
    """A single Swiggy account connected to a user. A user may have only
    one active one at a time (one real Swiggy account, one real cart)."""

    __tablename__ = "swiggy_connections"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    encrypted_access_token: Mapped[str] = mapped_column(Text, nullable=False)
    encrypted_refresh_token: Mapped[str] = mapped_column(Text, nullable=False)
    access_token_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    granted_scopes: Mapped[list[str]] = mapped_column(ARRAY(String), default=list, nullable=False)
    status: Mapped[SwiggyConnectionStatus] = mapped_column(
        default=SwiggyConnectionStatus.ACTIVE, nullable=False
    )
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    last_token_refresh_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_swiggy_connections_user_id", "user_id"),
        Index("ix_swiggy_connections_status", "status"),
    )
