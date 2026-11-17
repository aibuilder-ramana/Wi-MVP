"""One time zone per user, on users: timezone + timezone_source

Until now there were two: users.preferences["timezone"] (website, WhatsApp
set_timezone, Google Calendar, signup) and nudge_preferences.timezone
(reminders). They are merged into users.timezone / users.timezone_source
(user | calendar | phone), best source first:

    1. one the user chose: users.preferences (source user) or a Nudges
       answer (explicit / asked / stored)
    2. one from Google Calendar (either place)
    3. one from the phone's country code (single-zone countries)

Then the preferences keys and nudge_preferences' two columns are dropped.
Downgrade puts the columns back and copies the value into both places.

Revision ID: c5e9a2d4f7b1
Revises: b3d7f1c9e2a4
Create Date: 2026-11-18 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from wi_common.utils.timezones import e164, phone_timezone, valid_timezone

revision: str = 'c5e9a2d4f7b1'
down_revision: Union[str, None] = 'b3d7f1c9e2a4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_RANK = {"phone": 1, "calendar": 2, "user": 3}
_FROM_NUDGES = {"explicit": "user", "asked": "user", "stored": "user", "calendar": "calendar"}


def upgrade() -> None:
    op.add_column('users', sa.Column('timezone', sa.String(length=64), nullable=True))
    op.add_column('users', sa.Column('timezone_source', sa.String(length=16), nullable=True))

    conn = op.get_bind()
    rows = conn.execute(sa.text(
        """
        SELECT u.id, u.phone_number, u.preferences->>'timezone', u.preferences->>'timezone_source',
               n.timezone, n.timezone_source
        FROM users u LEFT JOIN nudge_preferences n ON n.user_id = u.id
        """
    )).fetchall()
    for user_id, phone, pref_zone, pref_source, nudge_zone, nudge_source in rows:
        candidates = []
        if pref_zone and valid_timezone(pref_zone):
            candidates.append((pref_zone, pref_source if pref_source in _RANK else "user"))
        if nudge_zone and valid_timezone(nudge_zone) and nudge_source in _FROM_NUDGES:
            candidates.append((nudge_zone, _FROM_NUDGES[nudge_source]))
        from_phone = phone_timezone(e164(phone))
        if from_phone:
            candidates.append((from_phone, "phone"))
        if not candidates:
            continue
        zone, source = max(candidates, key=lambda c: _RANK[c[1]])  # first of the best rank wins
        conn.execute(
            sa.text("UPDATE users SET timezone = :z, timezone_source = :s WHERE id = :id"),
            {"z": zone, "s": source, "id": user_id},
        )

    op.execute("UPDATE users SET preferences = preferences - 'timezone' - 'timezone_source'")
    op.drop_column('nudge_preferences', 'timezone_source')
    op.drop_column('nudge_preferences', 'timezone')


def downgrade() -> None:
    op.add_column('nudge_preferences', sa.Column('timezone', sa.String(length=64), nullable=True))
    op.add_column('nudge_preferences', sa.Column('timezone_source', sa.String(length=16), nullable=True))
    op.execute(
        """
        UPDATE nudge_preferences n SET timezone = u.timezone,
            timezone_source = CASE u.timezone_source WHEN 'user' THEN 'asked' WHEN 'calendar' THEN 'calendar' END
        FROM users u WHERE u.id = n.user_id AND u.timezone_source IN ('user', 'calendar')
        """
    )
    op.execute(
        """
        UPDATE users SET preferences = preferences
            || jsonb_build_object('timezone', timezone, 'timezone_source', timezone_source)
        WHERE timezone IS NOT NULL
        """
    )
    op.drop_column('users', 'timezone_source')
    op.drop_column('users', 'timezone')
