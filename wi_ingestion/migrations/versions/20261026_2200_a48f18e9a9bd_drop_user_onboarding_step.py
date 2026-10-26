"""drop users.onboarding_step

The post-signup "want to connect Google now?" onboarding step this
column tracked (onboarding_graph.py) was removed 2026-10-26: asking to
connect right after signup, before the user had tried anything, was
confirmed live as a bad experience and contradicted this codebase's own
"ask only when needed" pattern used everywhere else (not_connected_
message / connect_account). Nothing sets this column anymore - see
wi_super_root/agent/onboarding.py and presignup_graph.py.

Revision ID: a48f18e9a9bd
Revises: 0f49829cba4a
Create Date: 2026-10-26 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a48f18e9a9bd'
down_revision: Union[str, None] = '0f49829cba4a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_column('users', 'onboarding_step')


def downgrade() -> None:
    op.add_column('users', sa.Column('onboarding_step', sa.String(length=30), nullable=True))
