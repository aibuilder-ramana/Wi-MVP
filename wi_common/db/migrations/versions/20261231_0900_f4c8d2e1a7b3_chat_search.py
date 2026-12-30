"""Search over kept chats (owner, 2026-12-30, Step 3): chat_search_entries.

Adds one table, drops nothing. The user's own words and Wi's replies from kept
conversations, never Gmail or Calendar content, with a keyword index
(wi_super_root/agent/memory/chat/search.py). Deploy the code first, then
migrate: the code reads and writes it only when it exists.
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f4c8d2e1a7b3"
down_revision = "e3b7c1d9f4a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_search_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("thread_id", sa.String(80), nullable=False),
        sa.Column("message_id", sa.String(80), nullable=False),
        sa.Column("role", sa.String(8), nullable=False),
        sa.Column("said_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("text", sa.String(2000), nullable=False),
        sa.Column("search", postgresql.TSVECTOR(),
                  sa.Computed("to_tsvector('english'::regconfig, text)", persisted=True), nullable=True),
        sa.CheckConstraint("role IN ('user', 'wi')", name="ck_chat_search_entries_role"),
        sa.UniqueConstraint("thread_id", "message_id", name="uq_chat_search_entries_message"),
    )
    op.create_index("ix_chat_search_entries_search", "chat_search_entries", ["search"], postgresql_using="gin")
    op.create_index("ix_chat_search_entries_user_time", "chat_search_entries", ["user_id", "said_at"])


def downgrade() -> None:
    op.drop_index("ix_chat_search_entries_user_time", table_name="chat_search_entries")
    op.drop_index("ix_chat_search_entries_search", table_name="chat_search_entries")
    op.drop_table("chat_search_entries")
