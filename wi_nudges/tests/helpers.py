from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select

from wi_data_access.models import Nudge, NudgeOccurrence

from wi_nudges.schemas import NudgeCommand, NudgeContext

NOW = datetime(2026, 10, 29, 22, 0, tzinfo=timezone.utc)   # Thu 3:00 PM Pacific (PDT)


def ctx(user_id, phone="+14155550100", msg="wamid.in.1", now=NOW) -> NudgeContext:
    return NudgeContext(user_id, phone, msg, now)


def cmd(action="create", request="", **kw) -> NudgeCommand:
    return NudgeCommand(action=action, request=request or action, **kw)


async def occurrences(db, user_id, nudge_title: Optional[str] = None):
    async with db.session() as session:
        stmt = select(NudgeOccurrence, Nudge).join(Nudge, Nudge.id == NudgeOccurrence.nudge_id).where(
            NudgeOccurrence.user_id == user_id).order_by(NudgeOccurrence.due_at)
        rows = (await session.execute(stmt)).all()
    return [(o, n) for o, n in rows if nudge_title is None or n.title == nudge_title]


async def only_occurrence(db, user_id, title=None):
    rows = await occurrences(db, user_id, title)
    assert len(rows) == 1, f"expected 1 occurrence, got {len(rows)}"
    return rows[0]


async def set_occurrence(db, occurrence_id, **fields):
    async with db.session() as session:
        occurrence = await session.get(NudgeOccurrence, occurrence_id)
        for key, value in fields.items():
            setattr(occurrence, key, value)


def at(hours=0, minutes=0, base=NOW):
    return base + timedelta(hours=hours, minutes=minutes)


async def make_nudge(db, user_id, title="call Mom", due=None, kind="todo", recurrence=None,
                     tz="America/Los_Angeles", fired=False, ends_on=None):
    """Inserts a nudge + its first occurrence directly (bypassing the
    command flow) so a test can start from an exact state."""
    from zoneinfo import ZoneInfo

    from wi_nudges import repository as repo

    due = due or at(hours=24)
    async with db.session() as session:
        nudge = await repo.create_nudge(session, user_id, title, kind, tz, recurrence, ends_on)
        occurrence = await repo.create_occurrence(
            session, nudge, due.astimezone(ZoneInfo(tz)).replace(tzinfo=None), due)
        if fired:
            occurrence.state, occurrence.fired_at, occurrence.fire_count, occurrence.next_fire_at = "OPEN", NOW, 1, None
        return nudge.id, occurrence.id


async def get_occurrence_row(db, occurrence_id):
    from wi_data_access.models import NudgeOccurrence

    async with db.session() as session:
        return await session.get(NudgeOccurrence, occurrence_id)
