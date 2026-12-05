"""users.sessions_revoked_at - sign-out ends sessions server-side

Session JWTs are stateless and otherwise valid until they expire. Sign-out
stamps this column; any token issued at or before it is refused (OWASP ASVS
3.3.1, CASA). Additive and nullable: existing rows and sessions are
unaffected until their user next signs out.

Revision ID: e4b7c1a9d2f3
Revises: d8a1f3c7b562
Create Date: 2026-11-20 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e4b7c1a9d2f3'
down_revision: Union[str, None] = 'd8a1f3c7b562'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('sessions_revoked_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'sessions_revoked_at')
