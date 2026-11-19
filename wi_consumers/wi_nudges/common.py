"""Helpers shared by the command and tap handlers: reply construction,
list rendering with snapshots, and resolving "which reminder do you
mean" (a list number, the one just discussed, or words from the title).
"""
import re
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import List, Optional, Sequence, Tuple, Union

from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import Nudge, NudgeOccurrence, OccurrenceState

from . import presentation
from . import repository as repo
from .config import get_config
from .recurrence import describe
from .schemas import ButtonSpec, NudgeContext, NudgeReply, NudgeStatus
from .state_machine import LIVE


@dataclass
class Target:
    occurrence: NudgeOccurrence
    nudge: Nudge


def reply(  # noqa: PLR0913 - the reply's fields; 280+ call sites pass them positionally
    status: NudgeStatus, text: str, buttons: Sequence[ButtonSpec] | None = None,
    nudge_id: uuid.UUID | None = None, occurrence_ids: Sequence[uuid.UUID] | None = None,
    pending_id: uuid.UUID | None = None,
) -> NudgeReply:
    return NudgeReply(
        status=status, text=text, buttons=list(buttons or []),
        nudge_id=str(nudge_id) if nudge_id else None,
        occurrence_ids=[str(o) for o in (occurrence_ids or [])],
        pending_action_id=str(pending_id) if pending_id else None,
    )


def line_for(occurrence: NudgeOccurrence, nudge: Nudge, ctx: NudgeContext) -> str:
    """One list line: when it is due (or what it is waiting on)."""
    when = presentation.format_when(occurrence.due_at, nudge.tz, ctx.now, zone=False)
    if occurrence.state == OccurrenceState.OPEN.value:
        line = f"Was due {when} - not marked done yet"
    elif occurrence.state == OccurrenceState.SNOOZED.value and occurrence.next_fire_at:
        line = f"Snoozed until {presentation.format_when(occurrence.next_fire_at, nudge.tz, ctx.now, zone=False)}"
    elif occurrence.state == OccurrenceState.PAUSED.value:
        line = f"Paused (was {when})"
    else:
        line = when[:1].upper() + when[1:]
    if nudge.recurrence:
        line += f" - {describe(nudge.recurrence)}"
    return line


async def list_reply(
    session: AsyncSession, ctx: NudgeContext, rows: list[tuple[NudgeOccurrence, Nudge]],
    lead: str = "", status: NudgeStatus = NudgeStatus.LISTED,
) -> NudgeReply:
    """Renders up to five numbered reminders and records a snapshot so a
    following "cancel 3" resolves against exactly what was shown."""
    cfg = get_config()
    shown = rows[: presentation.MAX_LIST_ITEMS]
    items: list[presentation.ListItem] = [{"title": n.title, "line": line_for(o, n, ctx)} for o, n in shown]
    if shown:
        repo.add_snapshot(session, ctx.user_id, "list", [
            {"n": index, "occurrence_id": str(o.id), "version": o.version}
            for index, (o, _n) in enumerate(shown, 1)
        ], ctx.now + timedelta(hours=cfg.snapshot_ttl_hours))
    text = presentation.list_text(items, len(rows))
    return reply(status, (lead + "\n" if lead else "") + text, occurrence_ids=[o.id for o, _ in shown])


def set_focus(session: AsyncSession, ctx: NudgeContext, occurrence: NudgeOccurrence) -> None:
    """Remembers the occurrence being discussed so "move it to 5pm" works."""
    cfg = get_config()
    repo.add_snapshot(session, ctx.user_id, "focus", [
        {"n": 1, "occurrence_id": str(occurrence.id), "version": occurrence.version},
    ], ctx.now + timedelta(minutes=cfg.focus_ttl_minutes))


_STOPWORDS = frozenset(
    "the a an my me to for of about on at in it that this one reminder reminders remind nudge nudges "
    "please cancel delete remove done finish finished complete snooze move reschedule change skip mark "
    "and or is are was".split()
)
_THAT = frozenset({"it", "that", "this", "this one", "that one", "the last one", "last one", "the reminder", "that reminder"})


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9']+", (text or "").lower()) if t not in _STOPWORDS and len(t) > 1}


def rank_matches(query: str, rows: list[tuple[NudgeOccurrence, Nudge]]) -> list[tuple[int, NudgeOccurrence, Nudge]]:
    wanted = _tokens(query)
    if not wanted:
        return []
    scored = []
    lowered = (query or "").lower().strip()
    for occurrence, nudge in rows:
        title = (nudge.title or "").lower()
        score = len(wanted & _tokens(title))
        if lowered and lowered in title:
            score += 2
        if score:
            scored.append((score, occurrence, nudge))
    return sorted(scored, key=lambda item: -item[0])


def _parse_number(text: str) -> int | None:
    match = re.fullmatch(r"(?:#|no\.?\s*|number\s*|item\s*)?(\d{1,2})(?:st|nd|rd|th)?(?:\s+one)?", (text or "").lower().strip())
    return int(match.group(1)) if match else None


async def _by_number(session: AsyncSession, ctx: NudgeContext, number: int) -> Target | NudgeReply:
    """"cancel 3": the third line of the list last shown, if it has not changed since."""
    snapshot = await repo.latest_snapshot(session, ctx.user_id, "list", ctx.now)
    item = next((i for i in (snapshot.items if snapshot else []) if i["n"] == number), None)
    if item is None:
        live = await repo.live_occurrences(session, ctx.user_id)
        return await list_reply(
            session, ctx, live,
            lead="I'm not sure which reminder you mean by that number - here's your current list:" if snapshot is None
            else f"There's no number {number} on the list I sent - here it is again:",
            status=NudgeStatus.NEEDS_CLARIFICATION,
        )
    found = await repo.get_occurrence(session, uuid.UUID(item["occurrence_id"]), for_update=True)
    if found is None or found[0].version != item["version"] or found[0].state not in LIVE:
        live = await repo.live_occurrences(session, ctx.user_id)
        return await list_reply(
            session, ctx, live, lead="That list has changed since I sent it - here's the current one:",
            status=NudgeStatus.CONFLICT,
        )
    return Target(*found)


async def _by_focus(
    session: AsyncSession, ctx: NudgeContext, live: list[tuple[NudgeOccurrence, Nudge]],
) -> Target | NudgeReply:
    """"it" / "that one": the reminder in focus, else the only open (or only live) one, else ask."""
    focus = await repo.latest_snapshot(session, ctx.user_id, "focus", ctx.now)
    if focus and focus.items:
        found = await repo.get_occurrence(session, uuid.UUID(focus.items[0]["occurrence_id"]), for_update=True)
        if found:
            return Target(*found)
    opens = [(o, n) for o, n in live if o.state == OccurrenceState.OPEN.value]
    if len(opens) == 1:
        return Target(*opens[0])
    if len(live) == 1:
        return Target(*live[0])
    if not live:
        return reply(NudgeStatus.NOT_FOUND, "You don't have any open reminders.")
    return await list_reply(session, ctx, live, lead="Which one do you mean?", status=NudgeStatus.NEEDS_CLARIFICATION)


async def _by_title(
    session: AsyncSession, ctx: NudgeContext, text: str, live: list[tuple[NudgeOccurrence, Nudge]],
) -> Target | NudgeReply:
    """The one reminder whose title best matches `text`, or a short list to choose from."""
    matches = rank_matches(text, live)
    if not matches:
        return await list_reply(
            session, ctx, live, lead=f"I couldn't find a reminder matching \"{text}\".",
            status=NudgeStatus.NOT_FOUND,
        ) if live else reply(NudgeStatus.NOT_FOUND, "You don't have any open reminders.")
    if len(matches) == 1 or matches[0][0] > matches[1][0]:
        return Target(matches[0][1], matches[0][2])
    return await list_reply(
        session, ctx, [(o, n) for _s, o, n in matches[:3]], lead="Which one did you mean?",
        status=NudgeStatus.NEEDS_CLARIFICATION,
    )


async def resolve_target(
    session: AsyncSession, ctx: NudgeContext, target_text: str | None, scope: str = "unspecified",
    allow_all: bool = False,
) -> Target | list[Target] | NudgeReply:
    """Returns the occurrence(s) the user means, or a NudgeReply that asks
    / explains instead. A numbered reference whose occurrence changed
    since the list was shown is refused (CONFLICT) and the current list
    sent, never acted on. The occurrence found is locked for update."""
    text = (target_text or "").strip()

    number = _parse_number(text)
    if number is not None:
        return await _by_number(session, ctx, number)

    live = await repo.live_occurrences(session, ctx.user_id)

    if allow_all and (scope == "all" or text.lower() in {"all", "all of them", "everything", "all reminders"}):
        return [Target(o, n) for o, n in live]

    if not text or text.lower() in _THAT:
        return await _by_focus(session, ctx, live)
    return await _by_title(session, ctx, text, live)
