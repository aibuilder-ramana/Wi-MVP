"""expert_recommendations.expert_profile: the expert Wi generated for the
question (wi_common.experts.generated), as JSON. Additive and nullable:
older rows keep pointing at the fixed pool, and nothing writes it until
the code that generates experts is deployed.

Revision ID: f3c8a1d5e7b9
Revises: d5f1a3c7e9b2
Create Date: 2026-12-02 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = 'f3c8a1d5e7b9'
down_revision: Union[str, None] = 'd5f1a3c7e9b2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('expert_recommendations', sa.Column('expert_profile', postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column('expert_recommendations', 'expert_profile')
