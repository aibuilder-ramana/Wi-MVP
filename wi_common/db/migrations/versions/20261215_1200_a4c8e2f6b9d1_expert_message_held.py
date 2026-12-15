"""expert_chat_messages.status may be 'held': the question an expert card
prepared, kept from the expert until the person opens the chat
(wi_expert/expert_chats/suggest.py, service.release_held). Only the check
constraint changes; no row is read or changed. Apply it before the code that
writes 'held' (the old code never does).

Revision ID: a4c8e2f6b9d1
Revises: f7c2a9e4b1d8
Create Date: 2026-12-15 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


revision: str = 'a4c8e2f6b9d1'
down_revision: Union[str, None] = 'f7c2a9e4b1d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint('ck_expert_chat_messages_status', 'expert_chat_messages', type_='check')
    op.create_check_constraint('ck_expert_chat_messages_status', 'expert_chat_messages',
                               "status IN ('done', 'pending', 'failed', 'held')")


def downgrade() -> None:
    # Held questions were never seen by anyone but their author: drop them first.
    op.execute("DELETE FROM expert_chat_messages WHERE status = 'held'")
    op.drop_constraint('ck_expert_chat_messages_status', 'expert_chat_messages', type_='check')
    op.create_check_constraint('ck_expert_chat_messages_status', 'expert_chat_messages',
                               "status IN ('done', 'pending', 'failed')")
