"""add deadline_suggestions and deadline_intake_stats

Nudges Phase 2.a (deadline reminders from email) - see
wi_data_access/models/nudge.py (DeadlineSuggestion, DeadlineIntakeStat). Two
additive tables; nothing existing changes.

Run this BEFORE deploying the nudges worker with the deadlines code.

Revision ID: b7d3f1a9c2e4
Revises: c9a4e7f21d38
Create Date: 2026-11-01 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b7d3f1a9c2e4'
down_revision: Union[str, None] = 'c9a4e7f21d38'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'deadline_suggestions',
        sa.Column('id', sa.UUID(as_uuid=True), nullable=False),
        sa.Column('user_id', sa.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('source_type', sa.String(length=32), nullable=False),
        sa.Column('source_id', sa.UUID(as_uuid=True), nullable=False),
        sa.Column('gmail_thread_id', sa.String(length=128), nullable=True),
        sa.Column('content_hash', sa.String(length=128), nullable=True),
        sa.Column('content_location', sa.String(length=512), nullable=True),
        sa.Column('email_received_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('sender_domain', sa.String(length=255), nullable=True),
        sa.Column('sender_display', sa.String(length=320), nullable=True),
        sa.Column('extractor_version', sa.String(length=32), nullable=True),
        sa.Column('model_name', sa.String(length=64), nullable=True),
        sa.Column('confidence', sa.String(length=8), nullable=True),
        sa.Column('kind', sa.String(length=8), nullable=True),
        sa.Column('action', sa.Text(), nullable=True),
        sa.Column('amount_text', sa.String(length=64), nullable=True),
        sa.Column('amount_norm', sa.String(length=32), nullable=True),
        sa.Column('account_ref', sa.String(length=64), nullable=True),
        sa.Column('due_date', sa.Date(), nullable=True),
        sa.Column('evidence', sa.Text(), nullable=True),
        sa.Column('deadline_key', sa.String(length=64), nullable=True),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('suppressed_reason', sa.String(length=16), nullable=True),
        sa.Column('tz', sa.String(length=64), nullable=True),
        sa.Column('remind_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('answered_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('pending_action_id', sa.UUID(as_uuid=True), nullable=True),
        sa.Column('nudge_id', sa.UUID(as_uuid=True), nullable=True),
        sa.Column('delivery_state', sa.String(length=10), nullable=False),
        sa.Column('claimed_by', sa.String(length=64), nullable=True),
        sa.Column('lease_until', sa.DateTime(timezone=True), nullable=True),
        sa.Column('attempt_count', sa.Integer(), nullable=False),
        sa.Column('last_attempt_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('wamid', sa.String(length=128), nullable=True),
        sa.Column('wa_status', sa.String(length=12), nullable=True),
        sa.Column('last_error_code', sa.String(length=32), nullable=True),
        sa.Column('last_error_message', sa.Text(), nullable=True),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', 'source_id', name='uq_deadline_suggestion_source'),
        sa.UniqueConstraint('wamid'),
    )
    op.create_index('ix_deadline_suggestions_nudge', 'deadline_suggestions', ['nudge_id'])
    op.create_index('ix_deadline_suggestions_status_created', 'deadline_suggestions', ['status', 'created_at'])
    op.create_index(
        'ix_deadline_suggestions_user_sender_due', 'deadline_suggestions', ['user_id', 'sender_domain', 'due_date'],
    )

    op.create_table(
        'deadline_intake_stats',
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('outcome', sa.String(length=64), nullable=False),
        sa.Column('count', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('day', 'outcome'),
    )


def downgrade() -> None:
    op.drop_table('deadline_intake_stats')
    op.drop_index('ix_deadline_suggestions_nudge', table_name='deadline_suggestions')
    op.drop_index('ix_deadline_suggestions_user_sender_due', table_name='deadline_suggestions')
    op.drop_index('ix_deadline_suggestions_status_created', table_name='deadline_suggestions')
    op.drop_table('deadline_suggestions')
