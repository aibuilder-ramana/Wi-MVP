"""Expert chats: a user talks to an expert's AI twin (and to the expert) in
the Wi app (wi_common.db.models.expert_chat). Additive: new tables only,
nothing reads them until the chat API ships behind EXPERT_CHATS_ENABLED.

Hand-reviewed: the autogenerate output also carried unrelated drift
(LangGraph checkpoint tables, server defaults, users/waitlist uniques) that
is NOT part of this change and was removed.

Revision ID: b3f7c1a9d2e6
Revises: f2c4a6e8b1d3
Create Date: 2026-12-06 20:18:16.148473

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'b3f7c1a9d2e6'
down_revision: Union[str, None] = 'f2c4a6e8b1d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "chat_list_prefs",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("wi_pinned_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )
    op.create_table(
        "expert_twins",
        sa.Column("expert_id", sa.UUID(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["expert_id"], ["experts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("expert_id"),
    )
    op.create_table(
        "expert_chats",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("expert_id", sa.UUID(), nullable=False),
        sa.Column("twin_id", sa.UUID(), nullable=False),
        sa.Column("expertise_id", sa.String(length=64), nullable=True),
        sa.Column("topic", sa.String(length=120), nullable=False),
        sa.Column("twin_enabled", sa.Boolean(), nullable=False),
        sa.Column("twin_turns", sa.SmallInteger(), nullable=False),
        sa.Column("twin_stop_at", sa.SmallInteger(), nullable=False),
        sa.Column("twin_extended", sa.Boolean(), nullable=False),
        sa.Column("first_reply_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("one_to_one_offered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("booked_simulated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("user_pinned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expert_pinned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("user_delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("user_read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expert_delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expert_read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("twin_read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("twin_stop_at BETWEEN 1 AND 12", name="ck_expert_chats_twin_stop_at"),
        sa.CheckConstraint("twin_turns >= 0", name="ck_expert_chats_twin_turns"),
        sa.ForeignKeyConstraint(["expert_id"], ["experts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["expertise_id"], ["taxonomy_expertises.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["twin_id"], ["expert_twins.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "expert_id", name="uq_expert_chats_user_expert"),
    )
    op.create_index(
        "ix_expert_chats_expert_last_message", "expert_chats", ["expert_id", sa.text("last_message_at DESC")], unique=False
    )
    op.create_index(
        "ix_expert_chats_user_last_message", "expert_chats", ["user_id", sa.text("last_message_at DESC")], unique=False
    )
    op.create_table(
        "chat_links",
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("chat_id", sa.UUID(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["chat_id"], ["expert_chats.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("token_hash"),
    )
    op.create_table(
        "expert_chat_messages",
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("chat_id", sa.UUID(), nullable=False),
        sa.Column("sender", sa.String(length=8), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("meta", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("client_id", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.CheckConstraint("kind IN ('text', 'system', 'slots')", name="ck_expert_chat_messages_kind"),
        sa.CheckConstraint("sender IN ('user', 'twin', 'expert', 'system')", name="ck_expert_chat_messages_sender"),
        sa.CheckConstraint("status IN ('done', 'pending', 'failed')", name="ck_expert_chat_messages_status"),
        sa.ForeignKeyConstraint(["chat_id"], ["expert_chats.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("chat_id", "client_id", name="uq_expert_chat_messages_client_id"),
    )
    op.create_index("ix_expert_chat_messages_chat_seq", "expert_chat_messages", ["chat_id", "seq"], unique=False)


def downgrade() -> None:
    op.drop_index('ix_expert_chat_messages_chat_seq', table_name='expert_chat_messages')
    op.drop_table('expert_chat_messages')
    op.drop_table('chat_links')
    op.drop_index('ix_expert_chats_user_last_message', table_name='expert_chats')
    op.drop_index('ix_expert_chats_expert_last_message', table_name='expert_chats')
    op.drop_table('expert_chats')
    op.drop_table('expert_twins')
    op.drop_table('chat_list_prefs')
