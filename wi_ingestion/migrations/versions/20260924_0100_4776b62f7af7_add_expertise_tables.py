"""add expertise recommendation tables

Revision ID: 4776b62f7af7
Revises: 4b7f2a9d1e63
Create Date: 2026-09-24 01:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '4776b62f7af7'
down_revision: Union[str, None] = '4b7f2a9d1e63'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'expertise_topics',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('label', sa.String(length=255), nullable=False),
        sa.Column('category', sa.String(length=64), nullable=True),
        sa.Column('parent_topic_id', sa.String(length=64), nullable=True),
        sa.Column('aliases', postgresql.JSONB(), nullable=False),
        sa.Column('related_topic_ids', postgresql.JSONB(), nullable=False),
        sa.Column('default_expertise_kind', sa.String(length=32), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    )
    op.create_index('ix_expertise_topics_user_id', 'expertise_topics', ['user_id'])

    op.create_table(
        'expertise_persons',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('phone', sa.String(length=20), nullable=True),
        sa.Column('email', sa.String(length=320), nullable=True),
        sa.Column('location', postgresql.JSONB(), nullable=True),
        sa.Column('relationship', postgresql.JSONB(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    )
    op.create_index('ix_expertise_persons_user_id', 'expertise_persons', ['user_id'])

    op.create_table(
        'expertise_source_objects',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('source_type', sa.String(length=32), nullable=False),
        sa.Column('object_type', sa.String(length=32), nullable=False),
        sa.Column('thread_id', sa.String(length=64), nullable=True),
        sa.Column('author_person_id', sa.String(length=64), nullable=True),
        sa.Column('participant_person_ids', postgresql.JSONB(), nullable=False),
        sa.Column('subject', sa.String(length=500), nullable=True),
        sa.Column('event_title', sa.String(length=500), nullable=True),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('location', postgresql.JSONB(), nullable=True),
        sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('ingested_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('content_hash', sa.String(length=128), nullable=True),
        sa.Column('synthetic', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('shared', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['author_person_id'], ['expertise_persons.id'], ondelete='SET NULL'),
    )
    op.create_index('ix_expertise_source_objects_user_id', 'expertise_source_objects', ['user_id'])
    op.create_index(
        'ix_expertise_source_objects_user_occurred', 'expertise_source_objects', ['user_id', 'occurred_at'],
    )

    op.create_table(
        'expertise_claims',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('subject_type', sa.String(length=32), nullable=False),
        sa.Column('subject_id', sa.String(length=64), nullable=False),
        sa.Column('predicate', sa.String(length=64), nullable=False),
        sa.Column('object_type', sa.String(length=32), nullable=False),
        sa.Column('object_id', sa.String(length=64), nullable=False),
        sa.Column('object_value', sa.String(length=255), nullable=True),
        sa.Column('claim_role', sa.String(length=32), nullable=False),
        sa.Column('contribution_weight', sa.Float(), nullable=False),
        sa.Column('confidence', sa.Float(), nullable=False),
        sa.Column('observed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('valid_from', sa.DateTime(timezone=True), nullable=True),
        sa.Column('valid_until', sa.DateTime(timezone=True), nullable=True),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('extractor_model', sa.String(length=64), nullable=True),
        sa.Column('extractor_version', sa.String(length=32), nullable=True),
        sa.Column('prompt_version', sa.String(length=64), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['subject_id'], ['expertise_persons.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['object_id'], ['expertise_topics.id'], ondelete='CASCADE'),
    )
    op.create_index('ix_expertise_claims_user_id', 'expertise_claims', ['user_id'])
    op.create_index(
        'ix_expertise_claims_subject_object', 'expertise_claims', ['user_id', 'subject_id', 'object_id'],
    )

    op.create_table(
        'expertise_claim_evidence',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('claim_id', sa.String(length=64), nullable=False),
        sa.Column('source_object_id', sa.String(length=64), nullable=False),
        sa.Column('evidence_type', sa.String(length=64), nullable=False),
        sa.Column('evidence_strength', sa.Float(), nullable=False),
        sa.Column('evidence_strength_label', sa.String(length=32), nullable=True),
        sa.Column('evidence_span', postgresql.JSONB(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['claim_id'], ['expertise_claims.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['source_object_id'], ['expertise_source_objects.id'], ondelete='CASCADE'),
    )
    op.create_index('ix_expertise_claim_evidence_user_id', 'expertise_claim_evidence', ['user_id'])
    op.create_index('ix_expertise_claim_evidence_claim_id', 'expertise_claim_evidence', ['claim_id'])

    op.create_table(
        'expertise_person_topic_scores',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('person_id', sa.String(length=64), nullable=False),
        sa.Column('topic_id', sa.String(length=64), nullable=False),
        sa.Column('expertise_kind', sa.String(length=32), nullable=False),
        sa.Column('claim_ids', postgresql.JSONB(), nullable=False),
        sa.Column('expertise_score', sa.Float(), nullable=False),
        sa.Column('confidence', sa.Float(), nullable=False),
        sa.Column('direct_evidence_score', sa.Float(), nullable=False),
        sa.Column('peer_evidence_score', sa.Float(), nullable=False),
        sa.Column('public_evidence_score', sa.Float(), nullable=False),
        sa.Column('source_diversity_score', sa.Float(), nullable=False),
        sa.Column('recency_score', sa.Float(), nullable=False),
        sa.Column('evidence_count', sa.Integer(), nullable=False),
        sa.Column('first_seen_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['person_id'], ['expertise_persons.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['topic_id'], ['expertise_topics.id'], ondelete='CASCADE'),
    )
    op.create_index(
        'ix_expertise_scores_topic', 'expertise_person_topic_scores', ['user_id', 'topic_id', 'expertise_score'],
    )
    op.create_index(
        'ix_expertise_scores_person', 'expertise_person_topic_scores', ['user_id', 'person_id'],
    )


def downgrade() -> None:
    op.drop_table('expertise_person_topic_scores')
    op.drop_table('expertise_claim_evidence')
    op.drop_table('expertise_claims')
    op.drop_table('expertise_source_objects')
    op.drop_table('expertise_persons')
    op.drop_table('expertise_topics')
