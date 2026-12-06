from datetime import UTC, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select

from wi_common.db.models import Nudge, NudgeOccurrence
from wi_nudges.schemas import NudgeCommand, NudgeContext

NOW = datetime(2026, 10, 29, 22, 0, tzinfo=UTC)   # Thu 3:00 PM Pacific (PDT)


def ctx(user_id, phone="+14155550100", msg="wamid.in.1", now=NOW) -> NudgeContext:
    return NudgeContext(user_id, phone, msg, now)


def cmd(action="create", request="", **kw) -> NudgeCommand:
    return NudgeCommand(action=action, request=request or action, **kw)


async def occurrences(db, user_id, nudge_title: str | None = None):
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
    from wi_common.db.models import NudgeOccurrence

    async with db.session() as session:
        return await session.get(NudgeOccurrence, occurrence_id)


# A test stand-in for the agent's one yes/no step (wi_super_root
# agent/reply/router.py), which reads a typed answer with a model:
# here a few fixed phrasings map to the answer code it would pick.
_CODES = {
    "y": "y", "yes": "y", "yeah": "y", "yep": "y", "sure": "y", "ok": "y", "okay": "y", "go ahead": "y",
    "yes please": "y", "do it": "y", "sounds good": "y", "confirm": "y", "please do": "y",
    "n": "n", "no": "n", "nope": "n", "nah": "n", "no thanks": "n", "not now": "n", "never mind": "n",
    "nevermind": "n", "skip": "n", "skip it": "n", "cancel": "n", "don't": "n", "no thank you": "n",
    "details": "d", "detail": "d", "why": "d", "more details": "d", "tell me more": "d", "what is this about": "d",
    "1": "1", "one": "1", "first": "1", "the first one": "1", "2": "2", "two": "2", "second": "2",
    "the second one": "2", "don't suggest again": "s", "stop suggesting": "s", "no more suggestions": "s",
}


# The settings the agent sets for these words (manage_reminders setting=...).
_SETTINGS = {"stop suggesting promises": "promises_off", "suggest promises again": "promises_on",
             "stop suggesting deadlines": "deadlines_off", "suggest deadlines again": "deadlines_on"}


def answer_code(text: str) -> str | None:
    return _CODES.get(" ".join((text or "").lower().strip(" .!?").split()))


async def typed_answer(user_id, phone, text, wamid="wamid.in.1", now=NOW, llm_complete=None):
    """A typed answer to the newest waiting question, the way the agent's
    yes/no step hands it to wi_nudges (service.answer_pending). None when
    nothing is waiting or the text isn't an answer (the agent would handle
    it as a new request)."""
    from wi_common.db.session import db_manager
    from wi_nudges import repository as repo
    from wi_nudges import service

    if (setting := _SETTINGS.get(text.lower().strip(" .!"))) is not None:      # the agent's manage_reminders call
        return await service.handle_command(ctx(user_id, phone, wamid or "wamid.in.1", now),
                                            cmd("settings", text, setting=setting))
    code = answer_code(text)
    async with db_manager.session() as session:
        live = await repo.live_pending(session, user_id, now)
    if code is None or not live:
        return None
    return await service.answer_pending(user_id, phone, wamid, live[0].id, code, now, llm_complete)
