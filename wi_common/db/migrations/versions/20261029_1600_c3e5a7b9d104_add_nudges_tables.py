"""add nudges tables and durable inbound dedupe

Nudges Phase 1 (typed reminders) - see docs/nudges/NUDGES_PHASE1_DESIGN.md and
wi_common/db/models/nudge.py. inbound_messages also replaces
meta_webhook.py's in-memory duplicate-delivery guard.

Run this BEFORE deploying the webhook or the nudges worker.

Revision ID: c3e5a7b9d104
Revises: 1f6be6daa45d
Create Date: 2026-10-29 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'c3e5a7b9d104'
down_revision: Union[str, None] = '1f6be6daa45d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _uuid_pk():
    return sa.Column('id', sa.UUID(as_uuid=True), nullable=False)


def _timestamps():
    return [
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    ]


def _user_fk(name='user_id'):
    return sa.Column(name, sa.UUID(as_uuid=True), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)


def upgrade() -> None:
    op.create_table(
        'inbound_messages',
        sa.Column('wamid', sa.String(length=128), nullable=False),
        sa.Column('from_number', sa.String(length=32), nullable=False),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('received_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('done_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('wamid'),
    )
    op.create_index('ix_inbound_messages_received_at', 'inbound_messages', ['received_at'])

    op.create_table(
        'nudge_preferences',
        _user_fk(),
        sa.Column('opted_in_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('opted_out_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('timezone', sa.String(length=64), nullable=True),
        sa.Column('timezone_source', sa.String(length=16), nullable=True),
        sa.Column('privacy_mode', sa.String(length=10), nullable=False),
        sa.Column('last_inbound_at', sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint('user_id'),
    )

    op.create_table(
        'nudges',
        _uuid_pk(),
        _user_fk(),
        sa.Column('title', sa.Text(), nullable=False),
        sa.Column('kind', sa.String(length=8), nullable=False),
        sa.Column('recurrence', postgresql.JSONB(), nullable=True),
        sa.Column('ends_on', sa.Date(), nullable=True),
        sa.Column('tz', sa.String(length=64), nullable=False),
        sa.Column('privacy_mode', sa.String(length=10), nullable=True),
        sa.Column('state', sa.String(length=10), nullable=False),
        sa.Column('series_version', sa.Integer(), nullable=False),
        sa.Column('source', sa.String(length=16), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_nudges_user_id_state', 'nudges', ['user_id', 'state'])

    op.create_table(
        'nudge_occurrences',
        _uuid_pk(),
        sa.Column('nudge_id', sa.UUID(as_uuid=True), sa.ForeignKey('nudges.id', ondelete='CASCADE'), nullable=False),
        _user_fk(),
        sa.Column('due_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('due_local', sa.DateTime(), nullable=False),
        sa.Column('next_fire_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('state', sa.String(length=14), nullable=False),
        sa.Column('not_delivered', sa.Boolean(), nullable=False),
        sa.Column('not_delivered_reason', sa.String(length=64), nullable=True),
        sa.Column('disclosed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('fire_count', sa.Integer(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('previous_state', sa.String(length=14), nullable=True),
        sa.Column('undo_until', sa.DateTime(timezone=True), nullable=True),
        sa.Column('fired_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('closed_by', sa.String(length=16), nullable=True),
        sa.Column('closed_reason', sa.String(length=16), nullable=True),
        sa.Column('claimed_by', sa.String(length=64), nullable=True),
        sa.Column('lease_until', sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('nudge_id', 'due_at', name='uq_nudge_occurrence_due'),
    )
    op.create_index('ix_nudge_occurrences_user_id_state', 'nudge_occurrences', ['user_id', 'state'])
    op.create_index('ix_nudge_occurrences_nudge_id', 'nudge_occurrences', ['nudge_id'])
    op.create_index(
        'ix_nudge_occurrences_next_fire_at', 'nudge_occurrences', ['next_fire_at'],
        postgresql_where=sa.text('next_fire_at IS NOT NULL'),
    )

    op.create_table(
        'nudge_operations',
        _uuid_pk(),
        _user_fk(),
        sa.Column('inbound_message_id', sa.String(length=128), nullable=False),
        sa.Column('operation_kind', sa.String(length=32), nullable=False),
        sa.Column('command_key', sa.String(length=64), nullable=False),
        sa.Column('result', postgresql.JSONB(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'user_id', 'inbound_message_id', 'operation_kind', 'command_key', name='uq_nudge_operation_key',
        ),
    )

    op.create_table(
        'nudge_delivery_attempts',
        _uuid_pk(),
        sa.Column(
            'occurrence_id', sa.UUID(as_uuid=True),
            sa.ForeignKey('nudge_occurrences.id', ondelete='CASCADE'), nullable=False,
        ),
        sa.Column('attempt_no', sa.Integer(), nullable=False),
        sa.Column('channel', sa.String(length=12), nullable=False),
        sa.Column('template_name', sa.String(length=64), nullable=True),
        sa.Column('state', sa.String(length=12), nullable=False),
        sa.Column('wamid', sa.String(length=128), nullable=True),
        sa.Column('error_code', sa.String(length=32), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('retryable', sa.Boolean(), nullable=True),
        sa.Column('wa_status', sa.String(length=12), nullable=True),
        sa.Column('wa_status_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('wamid'),
    )
    op.create_index('ix_nudge_delivery_attempts_occurrence_id', 'nudge_delivery_attempts', ['occurrence_id'])

    op.create_table(
        'nudge_audit_events',
        _uuid_pk(),
        _user_fk(),
        sa.Column('nudge_id', sa.UUID(as_uuid=True), nullable=True),
        sa.Column('occurrence_id', sa.UUID(as_uuid=True), nullable=True),
        sa.Column('event', sa.String(length=32), nullable=False),
        sa.Column('actor', sa.String(length=12), nullable=False),
        sa.Column('before_state', sa.String(length=14), nullable=True),
        sa.Column('after_state', sa.String(length=14), nullable=True),
        sa.Column('detail', postgresql.JSONB(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_nudge_audit_events_occurrence_id', 'nudge_audit_events', ['occurrence_id'])
    op.create_index('ix_nudge_audit_events_user_id_created_at', 'nudge_audit_events', ['user_id', 'created_at'])

    op.create_table(
        'nudge_list_snapshots',
        _uuid_pk(),
        _user_fk(),
        sa.Column('kind', sa.String(length=8), nullable=False),
        sa.Column('items', postgresql.JSONB(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_nudge_list_snapshots_user_id_created_at', 'nudge_list_snapshots', ['user_id', 'created_at'])

    op.create_table(
        'nudge_status_events',
        _uuid_pk(),
        sa.Column('wamid', sa.String(length=128), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('error_code', sa.String(length=32), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('received_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('applied_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('wamid', 'status', name='uq_nudge_status_event'),
    )
    op.create_index(
        'ix_nudge_status_events_unapplied', 'nudge_status_events', ['received_at'],
        postgresql_where=sa.text('applied_at IS NULL'),
    )

    op.create_table(
        'nudge_runtime_flags',
        sa.Column('key', sa.String(length=64), nullable=False),
        sa.Column('bool_value', sa.Boolean(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('key'),
    )


def downgrade() -> None:
    op.drop_index('ix_nudge_status_events_unapplied', table_name='nudge_status_events')
    op.drop_table('nudge_status_events')
    op.drop_table('nudge_runtime_flags')
    op.drop_index('ix_nudge_list_snapshots_user_id_created_at', table_name='nudge_list_snapshots')
    op.drop_table('nudge_list_snapshots')
    op.drop_index('ix_nudge_audit_events_user_id_created_at', table_name='nudge_audit_events')
    op.drop_index('ix_nudge_audit_events_occurrence_id', table_name='nudge_audit_events')
    op.drop_table('nudge_audit_events')
    op.drop_index('ix_nudge_delivery_attempts_occurrence_id', table_name='nudge_delivery_attempts')
    op.drop_table('nudge_delivery_attempts')
    op.drop_table('nudge_operations')
    op.drop_index('ix_nudge_occurrences_next_fire_at', table_name='nudge_occurrences')
    op.drop_index('ix_nudge_occurrences_nudge_id', table_name='nudge_occurrences')
    op.drop_index('ix_nudge_occurrences_user_id_state', table_name='nudge_occurrences')
    op.drop_table('nudge_occurrences')
    op.drop_index('ix_nudges_user_id_state', table_name='nudges')
    op.drop_table('nudges')
    op.drop_table('nudge_preferences')
    op.drop_index('ix_inbound_messages_received_at', table_name='inbound_messages')
    op.drop_table('inbound_messages')
