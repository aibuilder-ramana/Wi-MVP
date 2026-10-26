"""add social_match_candidates

Replaces meta_webhook.py's in-memory _SOCIAL_MATCHES dict - that was only
correct for a single Railway replica and silently dropped every pending
match on a redeploy mid-flow (same class of risk PendingAgentAction's own
docstring describes for drafted write actions, just for this demo-only
Social carousel handoff instead). See wi_data_access/models/operational.py's
SocialMatchCandidate docstring.

Revision ID: 0f49829cba4a
Revises: 27e757231021
Create Date: 2026-10-26 20:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '0f49829cba4a'
down_revision: Union[str, None] = '27e757231021'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'social_match_candidates',
        sa.Column('match_id', sa.String(length=16), nullable=False),
        sa.Column('from_number', sa.String(length=20), nullable=False),
        sa.Column('candidate', postgresql.JSONB(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('match_id'),
    )


def downgrade() -> None:
    op.drop_table('social_match_candidates')
