"""The command handlers behind manage_reminders: create, list, modify,
snooze, complete, skip, cancel, undo and settings, plus resolve_pending:
the answer to a parked question (a tapped button, or a typed answer the
agent's one yes/no step worked out - service.answer_pending). Each runs inside the caller's transaction and returns a
NudgeReply - it never raises for a user-level problem (unknown reminder,
illegal state, stale list); those become replies.

Multi-step flows (first-use opt-in, unknown timezone, "which day?", a
month without the 31st, an AI-interpreted time, cancel scope) park the
original command in a PendingAgentAction (kind nudge_pending_create /
nudge_cancel / nudge_modify_series) and resume it when the user answers -
by tapping a button (the payload carries the pending id) or by typing.
"""
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Awaitable, Callable, List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.db.models import (
    Nudge,
    NudgeOccurrence,
    NudgePreference,
    NudgeState,
    OccurrenceState,
    PendingActionStatus,
    PendingAgentAction,
)
from wi_common.utils.timezones import e164, phone_zone_choices

from . import payloads, presentation, reading, schemas, time_rules
from . import repository as repo
from .commitments import texts as commitment_texts
from .common import Target, list_reply, rank_matches, reply, resolve_target, set_focus
from .config import get_config
from .deadlines import answers as deadline_answers
from .deadlines import store as deadline_store
from .deadlines import texts as deadline_texts
from .lifecycle import (
    Closing,
    close_occurrence,
    ensure_next_occurrence,
    reschedule_occurrence,
    restore_occurrence,
    snooze_occurrence,
)
from .recurrence import describe
from .schemas import ButtonSpec, NudgeCommand, NudgeContext, NudgeReply, NudgeStatus
from .state_machine import Event, can_apply, is_noop
from .state_machine import apply as apply_event
from .time_rules import Resolved, localize, phone_timezone

LlmComplete = schemas.LlmComplete | None
S = NudgeStatus


@dataclass
class Overrides:
    month_end: str | None = None
    forced: Resolved | None = None


# ------------------------------------------------------------------ helpers

def _resolved_to_dict(resolved: Resolved) -> dict[str, Any]:
    return {
        "due_local": resolved.due_local.isoformat() if resolved.due_local else None,
        "tz": resolved.tz,
        "recurrence": resolved.recurrence,
        "ends_on": resolved.ends_on.isoformat() if resolved.ends_on else None,
        "assumptions": resolved.assumptions,
    }


def _resolved_from_dict(data: dict[str, Any]) -> Resolved:
    due_local = datetime.fromisoformat(data["due_local"])
    return Resolved(
        due_local=due_local, due_utc=localize(due_local, ZoneInfo(data["tz"])), tz=data["tz"],
        recurrence=data.get("recurrence"),
        ends_on=date.fromisoformat(data["ends_on"]) if data.get("ends_on") else None,
        assumptions=list(data.get("assumptions") or []), explicit_time=True,
    )


def _short_when(local: datetime) -> str:
    hour12 = local.hour % 12 or 12
    return f"{presentation.format_date(local.date())} {hour12}:{local.minute:02d}{'AM' if local.hour < 12 else 'PM'}"


ASK_ZONE = "What time zone are you in? (For example \"Pacific\", \"New York\", \"London\" or \"India\".)"


def _zone_question(zones: tuple[str, ...], now: datetime) -> str:
    """The time-zone question; with the phone country's main zones, each
    with the time there now, so the user can tell which is theirs."""
    if not zones:
        return ASK_ZONE
    def clock(zone: str) -> str:
        local = now.astimezone(ZoneInfo(zone))
        return f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"
    times = ", ".join(f"{time_rules.friendly_tz(z)} {clock(z)}" for z in zones)
    return f"What time zone are you in? Right now it's {times} - tap yours, or type your city."


def _zone_buttons(pid: str, zones: list[str] | tuple[str, ...]) -> list[ButtonSpec]:
    return [ButtonSpec(id=payloads.encode("cf", pid, str(i + 1)), title=time_rules.friendly_tz(z)[:20])
            for i, z in enumerate(zones)]


@dataclass(frozen=True)
class _Question:
    """A question to park as a pending action: its kind, the payload stored
    with it, the text and status of the reply, and how to build its buttons
    once the pending id exists."""
    kind: str
    payload: dict[str, Any]
    text: str
    status: NudgeStatus
    buttons_for: Callable[[str], list[ButtonSpec]] | None = None


async def _ask(session: AsyncSession, ctx: NudgeContext, question: _Question) -> NudgeReply:
    """Parks a question: persists the pending action (superseding an older
    one of the same kind) and returns the question with its buttons."""
    cfg = get_config()
    await repo.supersede_pending(session, ctx.user_id, question.kind, ctx.now)
    payload = {**question.payload, "label": "reminder", "question": question.text}
    pending = repo.add_pending(
        session, ctx.user_id, question.kind, payload, ctx.now + timedelta(minutes=cfg.confirmation_ttl_minutes),
    )
    await session.flush()
    buttons = question.buttons_for(str(pending.id)) if question.buttons_for else []
    return reply(question.status, question.text, buttons, pending_id=pending.id)


def _buttons_for_pending(pending: PendingAgentAction) -> list[ButtonSpec]:
    """Rebuilds a pending question's buttons (when a typed reply is
    ambiguous and the question is asked again)."""
    pid = str(pending.id)
    payload = pending.payload
    if pending.kind == "nudge_pending_create":
        awaiting = payload.get("awaiting")
        if awaiting == "optin":
            return presentation.confirm_buttons(pid, "Yes, remind me", "No thanks")
        if awaiting == "confirm_time":
            return presentation.confirm_buttons(pid, "Yes", "No")
        if awaiting == "month_end":
            return presentation.confirm_buttons(pid, "Last day", "Skip them")
        if awaiting == "timezone":
            return _zone_buttons(pid, (payload.get("extra") or {}).get("zones") or [])
        if awaiting == "which_day":
            labels = [_short_when(datetime.fromisoformat(c)) for c in payload["extra"]["candidates"]]
            return [ButtonSpec(id=payloads.encode("cf", pid, str(i + 1)), title=label) for i, label in enumerate(labels)]
        return []
    if payload.get("awaiting_scope"):
        return [
            ButtonSpec(id=payloads.encode("cf", pid, "1"), title="This one"),
            ButtonSpec(id=payloads.encode("cf", pid, "2"), title="All future"),
            ButtonSpec(id=payloads.encode("cf", pid, "n"), title="Keep it" if pending.kind == "nudge_cancel" else "Never mind"),
        ]
    if pending.kind == "nudge_cancel":
        return presentation.confirm_buttons(pid, "Yes, cancel", "Keep it")
    return presentation.confirm_buttons(pid)


def _first_pending_scope_buttons(pid: str, cancel: bool) -> list[ButtonSpec]:
    return [
        ButtonSpec(id=payloads.encode("cf", pid, "1"), title="This one"),
        ButtonSpec(id=payloads.encode("cf", pid, "2"), title="All future"),
        ButtonSpec(id=payloads.encode("cf", pid, "n"), title="Keep it" if cancel else "Never mind"),
    ]


# ------------------------------------------------------------------- create

@dataclass(frozen=True)
class _Draft:
    """The reminder being created, as the steps of `create` pass it along."""
    command: NudgeCommand
    title: str
    when_text: str
    tz_name: str = ""

    @property
    def command_dump(self) -> dict[str, Any]:
        return self.command.model_dump()

    def question(
        self, awaiting: str, text: str, status: NudgeStatus,
        buttons_for: Callable[[str], list[ButtonSpec]] | None = None, extra: dict[str, Any] | None = None,
    ) -> _Question:
        """A pending-create question that resumes this draft once answered."""
        payload = {"awaiting": awaiting, "command": self.command_dump, "summary": f"set a reminder: {self.title}"}
        if extra is not None:
            payload["extra"] = extra
        return _Question("nudge_pending_create", payload, text, status, buttons_for)


def _store_zone(prefs: NudgePreference, zone: str, source: str) -> None:
    """Into the user's one zone (users.timezone) by the same rule as
    everywhere else: never a weaker source over a stronger one."""
    if prefs.user is not None:
        prefs.user.set_timezone(zone, source)


async def _pick_timezone(
    session: AsyncSession, ctx: NudgeContext, prefs: NudgePreference, explicit_tz: str | None,
) -> tuple[str | None, str | None]:
    """The zone for this reminder, by the same rules as the agent
    (user_attributes.resolve_timezone): a zone named in the request (for this
    reminder; stored only if none is) > the user's one stored zone > their
    Calendar's > their phone country's when it has one zone. Calendar and
    phone are said in the reply. Returns (zone, note); no zone (a phone
    country with several, e.g. +1) means the user must be asked."""
    if explicit_tz:
        if not prefs.timezone:
            _store_zone(prefs, explicit_tz, "user")
        return explicit_tz, None
    if prefs.timezone:
        return prefs.timezone, None
    change = ' - say "change my time zone" if that\'s wrong.'
    calendar_tz = await repo.calendar_timezone(session, ctx.user_id)
    if calendar_tz:
        _store_zone(prefs, calendar_tz, "calendar")
        return calendar_tz, f"Using {time_rules.friendly_tz(calendar_tz)} time from your calendar{change}"
    phone_tz = phone_timezone(e164(ctx.from_number))
    if phone_tz:
        _store_zone(prefs, phone_tz, "phone")
        return phone_tz, f"Using {time_rules.friendly_tz(phone_tz)} time{change}"
    return None, None


async def _settle_time(
    session: AsyncSession, ctx: NudgeContext, draft: _Draft, resolved: Resolved,
) -> Resolved | NudgeReply:
    """A resolved time ready to store, or the question to ask about it
    ("which day?", month-end policy, or confirming a reading the model
    wasn't sure of)."""
    tz_name = draft.tz_name
    if resolved.needs == "which_day":
        a, b = (time_rules_candidate_text(c, tz_name, ctx) for c in resolved.candidates)
        return await _ask(session, ctx, draft.question(
            "which_day", f"Which do you mean: {a}, or {b}?", S.NEEDS_CLARIFICATION,
            lambda pid: [
                ButtonSpec(id=_cf(pid, str(i + 1)), title=_short_when(c)) for i, c in enumerate(resolved.candidates)
            ],
            extra={"candidates": [c.isoformat() for c in resolved.candidates], "tz": tz_name},
        ))
    if resolved.needs == "month_end":
        return await _ask(session, ctx, draft.question(
            "month_end", resolved.question or "Use the last day of shorter months, or skip them?", S.NEEDS_CLARIFICATION,
            lambda pid: presentation.confirm_buttons(pid, "Last day", "Skip them"),
        ))
    if resolved.confirm and not resolved.needs and resolved.due_utc is not None:
        # The model wasn't sure what the phrase means: say how it was read first.
        when = presentation.format_when(resolved.due_utc, tz_name, ctx.now)
        cadence = f", {describe(resolved.recurrence)}" if resolved.recurrence else ""
        return await _ask(session, ctx, draft.question(
            "confirm_time", f"I read that as {when}{cadence}. Is that right?", S.NEEDS_CONFIRMATION,
            lambda pid: presentation.confirm_buttons(pid, "Yes", "No"), extra=_resolved_to_dict(resolved),
        ))
    if resolved.needs:
        return reply(S.NEEDS_CLARIFICATION, resolved.question or "When should I remind you?")
    return resolved


async def _store_reminder(
    session: AsyncSession, ctx: NudgeContext, draft: _Draft, resolved: Resolved, note: str | None,
) -> NudgeReply:
    """Creates the nudge and its first occurrence, and confirms it."""
    due_utc = resolved.due_utc
    if due_utc is None or resolved.due_local is None:
        raise RuntimeError("resolver returned no due time without asking for clarification")
    if due_utc <= ctx.now:
        return reply(S.NEEDS_CLARIFICATION, "That time has already passed - when should I remind you instead?")
    nudge = await repo.create_nudge(
        session, ctx.user_id, draft.title, draft.command.kind, draft.tz_name, resolved.recurrence, resolved.ends_on,
    )
    occurrence = await repo.create_occurrence(session, nudge, resolved.due_local, due_utc)
    if occurrence is None:
        raise RuntimeError("create_occurrence returned no row for a new nudge")
    repo.audit(session, ctx.user_id, "created", "user", nudge.id, occurrence.id, None, occurrence.state)
    set_focus(session, ctx, occurrence)
    ends_text = presentation.format_date(resolved.ends_on) if resolved.ends_on else None
    text = presentation.created_text(
        draft.title, presentation.format_when(due_utc, draft.tz_name, ctx.now), resolved.recurrence,
        resolved.assumptions, note, ends_text, kind=draft.command.kind,
    )
    return reply(S.COMPLETED, text, nudge_id=nudge.id, occurrence_ids=[occurrence.id])


async def create(
    session: AsyncSession, ctx: NudgeContext, command: NudgeCommand, llm_complete: LlmComplete,
    overrides: Overrides | None = None,
) -> NudgeReply:
    overrides = overrides or Overrides()
    title = presentation.clean_title(command.title or "")
    if not title:
        return reply(S.NEEDS_CLARIFICATION, "What should I remind you about?")
    when_text = command.when_text or ""
    prefs = await repo.get_or_create_preferences(session, ctx.user_id)
    draft = _Draft(command, title, when_text)

    # 1. Read the time phrase (reading.py) - it may name its own time zone -
    #    then the time zone (see _pick_timezone).
    read_in = prefs.timezone or "UTC"
    phrase = None if overrides.forced else await reading.read(when_text, ctx.now, read_in, llm_complete, user_id=ctx.user_id)
    tz_name, tz_note = await _pick_timezone(session, ctx, prefs, phrase.timezone if phrase else None)
    if tz_name is None:
        zones = phone_zone_choices(e164(ctx.from_number))
        return await _ask(session, ctx, draft.question(
            "timezone", _zone_question(zones, ctx.now), S.NEEDS_CLARIFICATION,
            (lambda pid: _zone_buttons(pid, zones)) if zones else None,
            extra={"zones": list(zones)} if zones else None,
        ))
    draft = _Draft(command, title, when_text, tz_name)

    # 2. Consent to proactive messages (spec 5.5). Asking for a reminder IS
    #    the opt-in - the confirmation says Wi will message them and how to
    #    stop, so there is no separate Yes/No first. Only someone who turned
    #    reminders off is asked again.
    consent_note: str | None = None
    if prefs.opted_out_at is not None:
        return await _ask(session, ctx, _Question(
            "nudge_pending_create",
            {"awaiting": "optin", "command": draft.command_dump, "summary": f"turn on reminders and set: {title}"},
            "You've turned reminders off. Want me to turn them back on and set this one?",
            S.NEEDS_CONFIRMATION, lambda pid: presentation.confirm_buttons(pid, "Yes, remind me", "No thanks"),
        ))
    if prefs.opted_in_at is None:
        prefs.opted_in_at = ctx.now
        repo.audit(session, ctx.user_id, "opted_in", "user")
        consent_note = "I'll message you here when it's due - say \"stop messaging me\" any time to turn reminders off."

    # 3. Place the time (time_rules.py). Read in another zone than the
    #    reminder's ("tomorrow" near midnight): read again in the right one.
    if not when_text.strip() and overrides.forced is None:
        return reply(S.NEEDS_CLARIFICATION, "When should I remind you?")
    if phrase is not None and tz_name != read_in and not phrase.timezone:
        phrase = await reading.read(when_text, ctx.now, tz_name, llm_complete, user_id=ctx.user_id)
    settled = await _settle_time(
        session, ctx, draft, overrides.forced or time_rules.resolve(phrase, ctx.now, tz_name, overrides.month_end),
    )
    if isinstance(settled, NudgeReply):
        return settled

    # 4. Create.
    return await _store_reminder(session, ctx, draft, settled, "\n".join(n for n in (tz_note, consent_note) if n) or None)


def _cf(pending_id: str, arg: str) -> str:
    return payloads.encode("cf", pending_id, arg)


def time_rules_candidate_text(local: datetime, tz_name: str, ctx: NudgeContext) -> str:
    return presentation.format_when(localize(local, ZoneInfo(tz_name)), tz_name, ctx.now)


# --------------------------------------------------------------------- list

async def list_nudges(session: AsyncSession, ctx: NudgeContext, command: NudgeCommand) -> NudgeReply:
    if command.why:
        # "Why did you remind me?" - Phase 1 reminders only ever come from
        # the user typing them (no Gmail/Calendar source), so say when.
        target = await resolve_target(session, ctx, command.target_text)
        if isinstance(target, Target):
            title = presentation.truncate(presentation.clean_title(target.nudge.title), presentation.MAX_TITLE_IN_REPLY)
            created = presentation.format_when(target.nudge.created_at, target.nudge.tz, ctx.now)
            if target.nudge.source == "commitment_email":
                found = await deadline_store.get_by_nudge(session, target.nudge.id)
                if found is not None:
                    return reply(S.COMPLETED, commitment_texts.why(
                        title, found.counterparty_display, found.email_received_at, found.tz, found.evidence, created),
                        None, target.nudge.id, [target.occurrence.id])
            if target.nudge.source == "deadline_email":
                found = await deadline_store.get_by_nudge(session, target.nudge.id)
                if found is not None:
                    return reply(S.COMPLETED, deadline_texts.why(title, found.sender_display or found.sender_domain,
                                                                found.email_received_at, created),
                                 None, target.nudge.id, [target.occurrence.id])
            return reply(S.COMPLETED, f"You asked me to remind you about \"{title}\" - you set it {created}.",
                         None, target.nudge.id, [target.occurrence.id])
        return target if isinstance(target, NudgeReply) else reply(S.NEEDS_CLARIFICATION, "Which reminder do you mean?")
    rows = await repo.live_occurrences(session, ctx.user_id)
    # A reminder that already fired and was never marked done is in the past: listing it as
    # "Was due Fri ... not marked done yet" just clutters the list (2026-11-08). It stays
    # open underneath, so it can still be closed ("done", or the Done button on the nudge).
    rows = [(o, n) for o, n in rows if o.state != OccurrenceState.OPEN.value]
    if command.target_text and command.target_text.strip():
        matched = rank_matches(command.target_text, rows)
        rows = [(o, n) for _s, o, n in matched] if matched else rows
    result = await list_reply(session, ctx, rows)
    if len(rows) == 1:
        # The list told the user to just say "done" / "cancel" / "move to 5pm", so those must mean
        # this reminder - not an older fired one that is hidden from the list.
        set_focus(session, ctx, rows[0][0])
    return result


# ------------------------------------------------------------ close actions

def _verb(event: Event) -> str:
    return {Event.DONE: "marked done", Event.ACK: "acknowledged", Event.SKIP: "skipped", Event.CANCEL: "cancelled"}[event]


async def close_target(
    session: AsyncSession, ctx: NudgeContext, target: Target, event: Event, reason: str | None = None,
) -> NudgeReply:
    """Done / Got it / Skip / Cancel for one occurrence, by the user, with the
    old-tap rules: already in the target state is a harmless success; an
    illegal move is explained, not raised."""
    occurrence, nudge = target.occurrence, target.nudge
    title = presentation.truncate(presentation.clean_title(nudge.title), presentation.MAX_TITLE_IN_REPLY)
    if is_noop(occurrence.state, event):
        return reply(S.COMPLETED, f"Already {_verb(event)}: {title}.", presentation.undo_button(str(occurrence.id)),
                     nudge.id, [occurrence.id])
    if not can_apply(occurrence.state, event):
        state = occurrence.state.lower()
        return reply(S.CONFLICT, f"\"{title}\" is {state} - there's nothing to {event.value} there.", None, nudge.id, [occurrence.id])
    close_occurrence(session, occurrence, Closing(event, "user", reason), ctx.now)
    next_text = ""
    if nudge.recurrence:
        following = await ensure_next_occurrence(session, nudge, occurrence, ctx.now)
        if following is not None:
            next_text = f" Next: {presentation.format_when(following.due_at, nudge.tz, ctx.now, zone=False)}."
    if event is Event.DONE:
        text = f"Marked \"{title}\" as done.{next_text}"
    elif event is Event.ACK:
        text = f"Got it - \"{title}\".{next_text}"
    elif event is Event.SKIP:
        text = f"Skipped this one: \"{title}\".{next_text}"
    else:
        text = f"Cancelled \"{title}\"."
    return reply(S.COMPLETED, text, presentation.undo_button(str(occurrence.id)), nudge.id, [occurrence.id])


async def complete(session: AsyncSession, ctx: NudgeContext, command: NudgeCommand) -> NudgeReply:
    target = await resolve_target(session, ctx, command.target_text)
    if not isinstance(target, Target):
        return target if isinstance(target, NudgeReply) else reply(S.NEEDS_CLARIFICATION, "Which reminder?")
    event = Event.DONE if target.nudge.kind == "todo" else Event.ACK
    return await close_target(session, ctx, target, event)


async def skip(session: AsyncSession, ctx: NudgeContext, command: NudgeCommand) -> NudgeReply:
    target = await resolve_target(session, ctx, command.target_text)
    if not isinstance(target, Target):
        return target if isinstance(target, NudgeReply) else reply(S.NEEDS_CLARIFICATION, "Which reminder?")
    if not target.nudge.recurrence:
        return reply(S.CONFLICT, "That's a one-time reminder - say \"cancel\" to drop it, or tell me a new time.")
    return await close_target(session, ctx, target, Event.SKIP, reason="skipped")


# ------------------------------------------------------------------- snooze

async def read_time(when_text: str, ctx: NudgeContext, tz_name: str, llm_complete: LlmComplete) -> Resolved:
    """A new time for an existing reminder (snooze, move): read and placed.
    Not confirmed first - the reply states the exact time, and it can be
    moved again."""
    phrase = await reading.read(when_text, ctx.now, tz_name, llm_complete, user_id=ctx.user_id)
    resolved = time_rules.resolve(phrase, ctx.now, tz_name)
    resolved.confirm = False
    return resolved


def apply_snooze(
    session: AsyncSession, ctx: NudgeContext, target: Target, until_utc: datetime,
) -> NudgeReply:
    """A snooze is the user's own instruction ("In 1 hour" at 11:59 PM means
    12:59 AM), so it is honoured exactly - quiet hours never move it."""
    occurrence, nudge = target.occurrence, target.nudge
    title = presentation.truncate(presentation.clean_title(nudge.title), presentation.MAX_TITLE_IN_REPLY)
    cfg = get_config()
    if (
        occurrence.state in (OccurrenceState.OPEN.value, OccurrenceState.SNOOZED.value)
        and max(occurrence.fire_count - 1, 0) >= cfg.max_refires
    ):
        return reply(
            S.CONFLICT,
            f"I've already nudged you about \"{title}\" {cfg.max_refires} extra times. "
            "I'll leave it open - tell me a new time (\"move it to Friday 9am\") or say \"done\".",
            None, nudge.id, [occurrence.id],
        )
    when = presentation.format_when(until_utc, nudge.tz, ctx.now, zone=occurrence.state == OccurrenceState.SCHEDULED.value)
    if occurrence.state == OccurrenceState.SCHEDULED.value:
        reschedule_occurrence(session, occurrence, until_utc.astimezone(ZoneInfo(nudge.tz)).replace(tzinfo=None), until_utc, "user")
        return reply(S.COMPLETED, f"Moved - I'll remind you about \"{title}\" {when}.", None, nudge.id, [occurrence.id])
    snooze_occurrence(session, occurrence, until_utc, "user")
    return reply(S.COMPLETED, f"Snoozed \"{title}\" until {when}.", None, nudge.id, [occurrence.id])


async def snooze(
    session: AsyncSession, ctx: NudgeContext, command: NudgeCommand, llm_complete: LlmComplete = None,
) -> NudgeReply:
    target = await resolve_target(session, ctx, command.target_text)
    if not isinstance(target, Target):
        return target if isinstance(target, NudgeReply) else reply(S.NEEDS_CLARIFICATION, "Which reminder?")
    if not command.when_text or not command.when_text.strip():
        set_focus(session, ctx, target.occurrence)
        return reply(S.NEEDS_CLARIFICATION, "Snooze for how long? (For example \"an hour\" or \"tomorrow 9am\".)",
                     presentation.snooze_buttons(str(target.occurrence.id), bool(target.nudge.recurrence)),
                     target.nudge.id, [target.occurrence.id])
    resolved = await read_time(command.when_text, ctx, target.nudge.tz, llm_complete)
    if resolved.needs or resolved.due_utc is None:
        return reply(S.NEEDS_CLARIFICATION, resolved.question or "Snooze for how long?")
    return apply_snooze(session, ctx, target, resolved.due_utc)


# ------------------------------------------------------------------- cancel

async def cancel(session: AsyncSession, ctx: NudgeContext, command: NudgeCommand) -> NudgeReply:
    resolved = await resolve_target(session, ctx, command.target_text, command.scope, allow_all=True)
    if isinstance(resolved, NudgeReply):
        return resolved
    targets: list[Target] = resolved if isinstance(resolved, list) else [resolved]
    if not targets:
        return reply(S.NOT_FOUND, "You don't have any open reminders to cancel.")
    items = [{"occurrence_id": str(t.occurrence.id), "version": t.occurrence.version} for t in targets]

    if len(targets) > 1:
        scope, question = "all", f"Cancel all {len(targets)} of your open reminders?"
        return await _ask(session, ctx, _Question(
            "nudge_cancel",
            {"scope": scope, "items": items, "summary": f"cancel all {len(targets)} reminders"},
            question, S.NEEDS_CONFIRMATION, lambda pid: presentation.confirm_buttons(pid, "Yes, cancel all", "Keep them"),
        ))

    target = targets[0]
    title = presentation.truncate(presentation.clean_title(target.nudge.title), presentation.MAX_TITLE_IN_REPLY)
    if target.nudge.recurrence and command.scope == "unspecified":
        return await _ask(session, ctx, _Question(
            "nudge_cancel",
            {"scope": "ask", "awaiting_scope": True, "items": items, "summary": f"cancel the reminder: {title}"},
            f"\"{title}\" repeats {describe_rule(target.nudge)}. Cancel just this one, or all future ones?",
            S.NEEDS_CONFIRMATION, lambda pid: _first_pending_scope_buttons(pid, cancel=True),
        ))
    scope = "series" if (target.nudge.recurrence and command.scope in ("series", "all")) else "occurrence"
    when = presentation.format_when(target.occurrence.due_at, target.nudge.tz, ctx.now)
    return await _ask(session, ctx, _Question(
        "nudge_cancel",
        {"scope": scope, "items": items, "summary": f"cancel the reminder: {title}"},
        f"Cancel \"{title}\" ({when})?", S.NEEDS_CONFIRMATION,
        lambda pid: presentation.confirm_buttons(pid, "Yes, cancel", "Keep it"),
    ))


def describe_rule(nudge: Nudge) -> str:
    return describe(nudge.recurrence)


async def _apply_cancel(session: AsyncSession, ctx: NudgeContext, pending: PendingAgentAction, scope: str) -> NudgeReply:
    items = pending.payload["items"]
    cancelled: list[uuid.UUID] = []
    title = ""
    for item in items:
        found = await repo.get_occurrence(session, uuid.UUID(item["occurrence_id"]), for_update=True)
        if found is None:
            continue
        occurrence, nudge = found
        if occurrence.version != item["version"] and len(items) == 1:
            return reply(S.CONFLICT, "That reminder changed since I asked - tell me again if you still want to cancel it.")
        if not can_apply(occurrence.state, Event.CANCEL):
            continue
        title = title or presentation.clean_title(nudge.title)
        if scope in ("series", "all") and nudge.recurrence:
            live_rows = [o for o, n in await repo.live_occurrences(session, ctx.user_id) if o.nudge_id == nudge.id]
            for sibling in live_rows:
                if can_apply(sibling.state, Event.CANCEL):
                    close_occurrence(session, sibling, Closing(Event.CANCEL, "user", "series_cancel"), ctx.now)
                    cancelled.append(sibling.id)
            locked = await repo.lock_nudge(session, nudge.id)
            locked.state = NudgeState.ENDED.value
            locked.series_version += 1
        else:
            close_occurrence(session, occurrence, Closing(Event.CANCEL, "user", "cancelled"), ctx.now)
            cancelled.append(occurrence.id)
            if nudge.recurrence:
                await ensure_next_occurrence(session, nudge, occurrence, ctx.now)
    pending.status = PendingActionStatus.EXECUTED
    if not cancelled:
        return reply(S.NOT_FOUND, "Those reminders were already closed.")
    text = f"Cancelled {len(cancelled)} reminders." if len(cancelled) > 1 and scope == "all" else (
        f"Cancelled \"{presentation.truncate(title, presentation.MAX_TITLE_IN_REPLY)}\" and all future ones."
        if scope == "series" else f"Cancelled \"{presentation.truncate(title, presentation.MAX_TITLE_IN_REPLY)}\".")
    buttons = presentation.undo_button(str(cancelled[0])) if scope != "all" else []
    return reply(S.COMPLETED, text, buttons, occurrence_ids=cancelled)


# ------------------------------------------------------------ pause / resume

async def pause(session: AsyncSession, ctx: NudgeContext, command: NudgeCommand) -> NudgeReply:
    """Stops a reminder (a whole series) from firing without deleting it."""
    resolved = await resolve_target(session, ctx, command.target_text, command.scope, allow_all=True)
    if isinstance(resolved, NudgeReply):
        return resolved
    targets: list[Target] = resolved if isinstance(resolved, list) else [resolved]
    live = await repo.live_occurrences(session, ctx.user_id)
    titles: list[str] = []
    paused_ids: list[uuid.UUID] = []
    for target in targets:
        nudge = await repo.lock_nudge(session, target.nudge.id)
        pausable = [o for o, n in live if n.id == nudge.id and can_apply(o.state, Event.PAUSE)
                    and o.state in (OccurrenceState.SCHEDULED.value, OccurrenceState.SNOOZED.value)]
        if not pausable or nudge.state == NudgeState.PAUSED.value:
            continue
        for occurrence in pausable:
            before = occurrence.state
            occurrence.state = apply_event(before, Event.PAUSE)
            occurrence.next_fire_at = None
            occurrence.claimed_by = occurrence.lease_until = None
            occurrence.version += 1
            repo.audit(session, ctx.user_id, "paused", "user", nudge.id, occurrence.id, before, occurrence.state)
            paused_ids.append(occurrence.id)
        nudge.state = NudgeState.PAUSED.value
        nudge.series_version += 1
        titles.append(presentation.truncate(presentation.clean_title(nudge.title), 60))
    if not titles:
        return reply(S.COMPLETED, "Nothing to pause - that reminder has already gone out or is already paused.")
    names = ", ".join(f"\"{t}\"" for t in titles)
    return reply(S.COMPLETED, f"Paused {names}. Say \"resume\" when you want {'it' if len(titles) == 1 else 'them'} back.",
                 None, occurrence_ids=paused_ids)


async def _choose_paused(
    session: AsyncSession, ctx: NudgeContext, command: NudgeCommand, paused: list[tuple[NudgeOccurrence, Nudge]],
) -> list[tuple[NudgeOccurrence, Nudge]] | NudgeReply:
    """The paused occurrences the user means ("all", the only one, or by title), or a reply that asks."""
    text = (command.target_text or "").strip()
    if command.scope == "all" or text.lower() in {"all", "all of them", "everything"}:
        return paused
    if not text:
        if len({n.id for _o, n in paused}) > 1:
            return await list_reply(session, ctx, paused, lead="Which one should I resume?", status=S.NEEDS_CLARIFICATION)
        return paused
    matches = rank_matches(text, paused)
    if not matches:
        return await list_reply(session, ctx, paused, lead=f"I couldn't find a paused reminder matching \"{text}\".",
                                status=S.NOT_FOUND)
    top_nudge = matches[0][2].id
    return [(o, n) for _s, o, n in matches if n.id == top_nudge]


def _resume_occurrence(session: AsyncSession, ctx: NudgeContext, nudge: Nudge, occurrence: NudgeOccurrence) -> str:
    """Turns one paused occurrence back on - or, if its time passed, back to open. Returns its note."""
    before = occurrence.state
    occurrence.state = apply_event(before, Event.RESUME)
    if occurrence.due_at > ctx.now:
        occurrence.next_fire_at = occurrence.due_at
        note = (f"\"{presentation.truncate(presentation.clean_title(nudge.title), 60)}\" - "
                f"{presentation.format_when(occurrence.due_at, nudge.tz, ctx.now)}")
    else:
        occurrence.state = OccurrenceState.OPEN.value
        occurrence.next_fire_at = None
        note = (f"\"{presentation.truncate(presentation.clean_title(nudge.title), 60)}\" - was due while paused, "
                "so it's back on your list as open (I won't send it late)")
    occurrence.version += 1
    repo.audit(session, ctx.user_id, "resumed", "user", nudge.id, occurrence.id, before, occurrence.state)
    return note


async def resume(session: AsyncSession, ctx: NudgeContext, command: NudgeCommand) -> NudgeReply:
    """Turns paused reminders back on. A reminder whose time passed while
    it was paused goes back on the list as open - it is never sent late."""
    live = await repo.live_occurrences(session, ctx.user_id)
    paused = [(o, n) for o, n in live if o.state == OccurrenceState.PAUSED.value]
    if not paused:
        return reply(S.NOT_FOUND, "You don't have any paused reminders.")
    chosen = await _choose_paused(session, ctx, command, paused)
    if isinstance(chosen, NudgeReply):
        return chosen
    resumed_ids: list[uuid.UUID] = []
    notes: list[str] = []
    for nudge_id in dict.fromkeys(n.id for _o, n in chosen):
        nudge = await repo.lock_nudge(session, nudge_id)
        nudge.state = NudgeState.ACTIVE.value
        nudge.series_version += 1
        anchor = None
        for occurrence, _n in [(o, n) for o, n in chosen if n.id == nudge_id]:
            locked = await repo.get_occurrence(session, occurrence.id, for_update=True)
            if locked is None:
                continue
            anchor = locked[0]
            notes.append(_resume_occurrence(session, ctx, nudge, anchor))
            resumed_ids.append(anchor.id)
        if nudge.recurrence and anchor is not None:
            await ensure_next_occurrence(session, nudge, anchor, ctx.now)
    return reply(S.COMPLETED, "Resumed: " + "; ".join(notes) + ".", None, occurrence_ids=resumed_ids)


# ------------------------------------------------------------------- modify

async def modify(
    session: AsyncSession, ctx: NudgeContext, command: NudgeCommand, llm_complete: LlmComplete = None,
) -> NudgeReply:
    target = await resolve_target(session, ctx, command.target_text)
    if not isinstance(target, Target):
        return target if isinstance(target, NudgeReply) else reply(S.NEEDS_CLARIFICATION, "Which reminder?")
    new_title = presentation.clean_title(command.title or "")
    when_text = (command.when_text or "").strip()
    if not new_title and not when_text:
        set_focus(session, ctx, target.occurrence)
        return reply(S.NEEDS_CLARIFICATION, "What should I change - the time or the wording?", None,
                     target.nudge.id, [target.occurrence.id])
    nudge, occurrence = target.nudge, target.occurrence
    if when_text and nudge.recurrence and command.scope == "unspecified":
        title = presentation.truncate(presentation.clean_title(nudge.title), presentation.MAX_TITLE_IN_REPLY)
        return await _ask(session, ctx, _Question(
            "nudge_modify_series",
            {"awaiting_scope": True, "occurrence_id": str(occurrence.id), "version": occurrence.version,
             "when_text": when_text, "title": new_title, "summary": f"change the reminder: {title}"},
            f"\"{title}\" repeats {describe_rule(nudge)}. Change just this one, or all future ones?",
            S.NEEDS_CONFIRMATION, lambda pid: _first_pending_scope_buttons(pid, cancel=False),
        ))
    scope = "series" if command.scope in ("series", "all") else "occurrence"
    return await apply_modify(session, ctx, target, Change(when_text, new_title, scope), llm_complete)


@dataclass(frozen=True)
class Change:
    """What to change on a reminder: a new time (words), a new title, and
    whether it applies to this occurrence or the whole series."""
    when_text: str
    new_title: str
    scope: str


async def apply_modify(
    session: AsyncSession, ctx: NudgeContext, target: Target, change: Change, llm_complete: LlmComplete = None,
) -> NudgeReply:
    nudge, occurrence = target.nudge, target.occurrence
    when_text, new_title, scope = change.when_text, change.new_title, change.scope
    resolved: Resolved | None = None
    if when_text:
        resolved = await read_time(when_text, ctx, nudge.tz, llm_complete)
        if resolved.needs == "which_day":
            return reply(S.NEEDS_CLARIFICATION,
                         "Do you mean tonight or tomorrow night? Say it with a day, like \"tomorrow at 1am\".")
        if resolved.needs:
            return reply(S.NEEDS_CLARIFICATION, resolved.question or "When should I move it to?")
    if new_title:
        nudge.title = new_title
        nudge.series_version += 1
        repo.audit(session, ctx.user_id, "retitled", "user", nudge.id, occurrence.id)
    if resolved is not None and resolved.due_utc is not None and resolved.due_local is not None:
        if not can_apply(occurrence.state, Event.RESCHEDULE):
            return reply(S.CONFLICT, "That one is already closed - say \"reopen\" first, or create a new reminder.")
        reschedule_occurrence(session, occurrence, resolved.due_local, resolved.due_utc, "user")
        if scope == "series" and nudge.recurrence is not None:
            if resolved.recurrence:
                nudge.recurrence, nudge.ends_on = resolved.recurrence, resolved.ends_on
            nudge.series_version += 1
    title = presentation.truncate(presentation.clean_title(nudge.title), presentation.MAX_TITLE_IN_REPLY)
    set_focus(session, ctx, occurrence)
    if resolved is not None and resolved.due_utc is not None:
        when = presentation.format_when(resolved.due_utc, nudge.tz, ctx.now)
        tail = " That applies to all future ones too." if scope == "series" and nudge.recurrence else ""
        return reply(S.COMPLETED, f"Updated - I'll remind you to {title} {when}.{tail}", None, nudge.id, [occurrence.id])
    return reply(S.COMPLETED, f"Updated - it's now \"{title}\".", None, nudge.id, [occurrence.id])


# --------------------------------------------------------------------- undo

async def undo(session: AsyncSession, ctx: NudgeContext, command: NudgeCommand) -> NudgeReply:
    found = await repo.recently_closed(session, ctx.user_id, ctx.now)
    reopen = False
    if found is None:
        # Past the undo window (or nothing recent): an explicit "reopen" of
        # something closed earlier, matched by its words.
        candidates = await repo.recent_closed_any(session, ctx.user_id)
        matches = rank_matches(command.target_text or command.request or "", candidates)
        if not matches:
            return reply(S.NOT_FOUND, "There's nothing recent to undo. If you mean an older reminder, tell me which one to reopen.")
        found = (matches[0][1], matches[0][2])
        reopen = True
    return await restore_found(session, ctx, found[0].id, reopen)


async def restore_found(
    session: AsyncSession, ctx: NudgeContext, occurrence_id: uuid.UUID, reopen: bool,
) -> NudgeReply:
    """Brings a closed occurrence back (Undo inside the window, reopen after
    it) - and, for a cancelled series, every sibling cancelled with it -
    without replaying any old notification."""
    locked = await repo.get_occurrence(session, occurrence_id, for_update=True)
    if locked is None or locked[0].user_id != ctx.user_id:
        return reply(S.NOT_FOUND, "I can't find that reminder any more.")
    occurrence, nudge = locked
    if occurrence.state in (OccurrenceState.SCHEDULED.value, OccurrenceState.OPEN.value, OccurrenceState.SNOOZED.value):
        return reply(S.COMPLETED, "That one is already back on your list.", None, nudge.id, [occurrence.id])
    restored = [occurrence]
    if occurrence.closed_reason == "series_cancel" and occurrence.closed_at is not None:
        restored = await repo.series_cancelled_siblings(session, nudge.id, occurrence.closed_at)
        series = await repo.lock_nudge(session, nudge.id)
        series.state = NudgeState.ACTIVE.value
        series.series_version += 1
    for item in restored:
        restore_occurrence(session, item, "user", ctx.now, reopen)
    title = presentation.truncate(presentation.clean_title(nudge.title), presentation.MAX_TITLE_IN_REPLY)
    if occurrence.state == OccurrenceState.OPEN.value:
        text = f"Back on your list: {title}. Its time has passed, so I won't re-send it - say \"done\" or give me a new time."
    else:
        when = presentation.format_when(occurrence.due_at, nudge.tz, ctx.now)
        text = f"{'Reopened' if reopen else 'Restored'}: {title} - I'll remind you {when}."
    set_focus(session, ctx, occurrence)
    return reply(S.COMPLETED, text, None, nudge.id, [o.id for o in restored])


# ----------------------------------------------------------------- settings

_SETTING_OFF_ON = {"promises_off": ("off", "commitment"), "promises_on": ("on", "commitment"),
                   "deadlines_off": ("off", "deadline"), "deadlines_on": ("on", "deadline")}
_WHICH_SETTING = ("What would you like to change - your time zone, whether reminders show their text, "
                  "or turn reminders off/on?")


async def _time_zone(
    session: AsyncSession, ctx: NudgeContext, command: NudgeCommand, prefs: NudgePreference, llm_complete: LlmComplete,
) -> NudgeReply:
    """A new time zone (read like a time phrase: "Pacific", "London") - and
    the reminder parked waiting for it, set now."""
    phrase = await reading.read(command.when_text or command.target_text or command.request, ctx.now,
                                prefs.timezone or "UTC", llm_complete, user_id=ctx.user_id)
    zone = phrase.timezone if phrase else None
    if zone is None:
        return reply(S.NEEDS_CLARIFICATION, "Which time zone should I use? (For example \"Pacific\", \"New York\" or \"London\".)")
    _store_zone(prefs, zone, "user")
    pending = await _latest_pending_create(session, ctx, "timezone")
    if pending is not None:
        pending.status = PendingActionStatus.EXECUTED
        resumed = await create(session, ctx, NudgeCommand(**pending.payload["command"]), llm_complete)
        return resumed.model_copy(update={"text": f"Got it - using {time_rules.friendly_tz(zone)} time.\n{resumed.text}"})
    return reply(S.COMPLETED, f"Done - I'll use {time_rules.friendly_tz(zone)} time for your reminders.")


async def settings(
    session: AsyncSession, ctx: NudgeContext, command: NudgeCommand, llm_complete: LlmComplete,
) -> NudgeReply:
    """The setting the tool call names (command.setting). No setting: a
    waiting time zone question makes the message its answer; otherwise one
    narrow call reads it from their words (reading.read_setting); still
    unclear, they are asked."""
    prefs = await repo.get_or_create_preferences(session, ctx.user_id)
    setting = command.setting
    if setting is None and await _latest_pending_create(session, ctx, "timezone") is not None:
        setting = "time_zone"
    if setting is None:
        # The agent's call didn't name one: read it from their words.
        setting = await reading.read_setting(command.request, llm_complete, user_id=ctx.user_id)
    if setting == "time_zone":
        return await _time_zone(session, ctx, command, prefs, llm_complete)
    if setting == "reminders_off":
        prefs.opted_out_at = ctx.now
        repo.audit(session, ctx.user_id, "opted_out", "user")
        return reply(S.COMPLETED, "Okay - I won't message you reminders. They stay saved; say \"turn reminders back on\" any time.")
    if setting == "reminders_on":
        prefs.opted_out_at, prefs.opted_in_at = None, prefs.opted_in_at or ctx.now
        repo.audit(session, ctx.user_id, "opted_in", "user")
        return reply(S.COMPLETED, "Reminders are back on - I'll message you here when they're due.")
    if setting == "show_text":
        prefs.privacy_mode = "detailed"
        return reply(S.COMPLETED, "Okay - reminders will show their text.")
    if setting == "hide_text":
        prefs.privacy_mode = "private"
        return reply(S.COMPLETED, "Okay - reminder notifications won't show their text; tap Ask Wi to see it.")
    if setting in _SETTING_OFF_ON:
        return await deadline_answers.toggle_category(session, ctx, *_SETTING_OFF_ON[setting])
    return reply(S.NEEDS_CLARIFICATION, _WHICH_SETTING)


async def _latest_pending_create(session: AsyncSession, ctx: NudgeContext, awaiting: str) -> PendingAgentAction | None:
    for pending in await repo.live_pending(session, ctx.user_id, ctx.now):
        if pending.kind == "nudge_pending_create" and pending.payload.get("awaiting") == awaiting:
            return pending
    return None


# ----------------------------------------------------- answer a pending question

def _ask_again(pending: PendingAgentAction, fallback: str) -> NudgeReply:
    """The parked question again, with its buttons, when the answer did not fit it."""
    return reply(S.NEEDS_CLARIFICATION, pending.payload.get("question", fallback), _buttons_for_pending(pending), pending_id=pending.id)


async def _answer_cancel(session: AsyncSession, ctx: NudgeContext, pending: PendingAgentAction, answer: str) -> NudgeReply:
    """An answer to "cancel it?" (and, for a series, "this one or all future?")."""
    if answer == "n":
        pending.status = PendingActionStatus.CANCELLED
        return reply(S.COMPLETED, "Okay, I'll keep it.")
    scope = pending.payload["scope"]
    if scope == "ask":
        if answer not in ("1", "2"):
            return _ask_again(pending, "This one, or all future?")
        scope = "occurrence" if answer == "1" else "series"
    return await _apply_cancel(session, ctx, pending, scope)


async def _answer_modify_series(
    session: AsyncSession, ctx: NudgeContext, pending: PendingAgentAction, answer: str, llm_complete: LlmComplete,
) -> NudgeReply:
    """An answer to "change just this one, or all future ones?"."""
    payload = pending.payload
    if answer == "n":
        pending.status = PendingActionStatus.CANCELLED
        return reply(S.COMPLETED, "Okay, I'll leave it as it is.")
    if answer not in ("1", "2"):
        return _ask_again(pending, "This one, or all future?")
    found = await repo.get_occurrence(session, uuid.UUID(payload["occurrence_id"]), for_update=True)
    if found is None or found[0].version != payload["version"]:
        pending.status = PendingActionStatus.CANCELLED
        return reply(S.CONFLICT, "That reminder changed since I asked - tell me again what to change.")
    pending.status = PendingActionStatus.EXECUTED
    change = Change(payload["when_text"], payload.get("title", ""), "occurrence" if answer == "1" else "series")
    return await apply_modify(session, ctx, Target(*found), change, llm_complete)


async def resolve_pending(
    session: AsyncSession, ctx: NudgeContext, pending: PendingAgentAction, answer: str, llm_complete: LlmComplete,
) -> NudgeReply:
    """Applies an answer (y / n / 1 / 2) to a parked question. Used for a
    tapped button (the payload names the pending id) and a typed reply."""
    if pending.kind == deadline_texts.NUDGE_PENDING_KIND:
        # Handled before the generic expiry check: a repeated yes after accepting,
        # or a late one, gets its own sensible answer instead of "expired".
        return await deadline_answers.resolve(session, ctx, pending, answer)
    if pending.status != PendingActionStatus.PENDING or pending.expires_at < ctx.now:
        return reply(S.NOT_FOUND, "That question has expired - just ask me again.")
    if pending.kind == "nudge_cancel":
        return await _answer_cancel(session, ctx, pending, answer)
    if pending.kind == "nudge_modify_series":
        return await _answer_modify_series(session, ctx, pending, answer, llm_complete)
    if pending.kind == "nudge_pending_create":
        return await _resume_create(session, ctx, pending, answer, llm_complete)

    return reply(S.NOT_FOUND, "I can't act on that one.")


async def _resume_create(
    session: AsyncSession, ctx: NudgeContext, pending: PendingAgentAction, answer: str, llm_complete: LlmComplete,
) -> NudgeReply:
    payload = pending.payload
    awaiting = payload.get("awaiting")
    command = NudgeCommand(**payload["command"])
    if answer == "n" and awaiting in ("optin", "confirm_time"):
        pending.status = PendingActionStatus.CANCELLED
        return reply(S.COMPLETED, "No problem - I won't set that reminder." if awaiting == "optin"
                     else "Okay - tell me the time again and I'll set it.")
    overrides = Overrides()
    if awaiting == "optin":
        prefs = await repo.get_or_create_preferences(session, ctx.user_id)
        prefs.opted_in_at, prefs.opted_out_at = ctx.now, None
        repo.audit(session, ctx.user_id, "opted_in", "user")
    elif awaiting == "month_end":
        overrides.month_end = "skip" if answer == "n" else "last_day"
    elif awaiting == "which_day":
        if answer not in ("1", "2"):
            return reply(S.NEEDS_CLARIFICATION, payload.get("question", "Which one?"), _buttons_for_pending(pending), pending_id=pending.id)
        extra = payload["extra"]
        local = datetime.fromisoformat(extra["candidates"][int(answer) - 1])
        overrides.forced = Resolved(
            due_local=local, due_utc=localize(local, ZoneInfo(extra["tz"])), tz=extra["tz"], explicit_time=True,
        )
    elif awaiting == "confirm_time":
        overrides.forced = _resolved_from_dict(payload["extra"])
    elif awaiting == "timezone":
        return await _zone_tapped(session, ctx, pending, answer, llm_complete)
    pending.status = PendingActionStatus.EXECUTED
    return await create(session, ctx, command, llm_complete, overrides)


async def _zone_tapped(
    session: AsyncSession, ctx: NudgeContext, pending: PendingAgentAction, answer: str, llm_complete: LlmComplete,
) -> NudgeReply:
    """A zone button (1-3) on "what time zone are you in?": stored as the
    user's own, then the parked reminder is set. Anything else asks again -
    a typed city goes through the agent to settings (_time_zone)."""
    zones = (pending.payload.get("extra") or {}).get("zones") or []
    if not (answer.isdigit() and 1 <= int(answer) <= len(zones)):
        return _ask_again(pending, ASK_ZONE)
    zone = zones[int(answer) - 1]
    prefs = await repo.get_or_create_preferences(session, ctx.user_id)
    _store_zone(prefs, zone, "user")
    pending.status = PendingActionStatus.EXECUTED
    resumed = await create(session, ctx, NudgeCommand(**pending.payload["command"]), llm_complete)
    return resumed.model_copy(update={"text": f"Got it - using {time_rules.friendly_tz(zone)} time.\n{resumed.text}"})


# ----------------------------------------------------------------- dispatch

# Handlers that may read a time with the model, and those that never do.
_WITH_MODEL: dict[str, Callable[..., Awaitable[NudgeReply]]] = {"create": create, "modify": modify, "snooze": snooze, "settings": settings}
_PLAIN: dict[str, Callable[..., Awaitable[NudgeReply]]] = {
    "list": list_nudges, "complete": complete, "skip": skip, "cancel": cancel,
    "pause": pause, "resume": resume, "undo": undo,
}


async def dispatch(
    session: AsyncSession, ctx: NudgeContext, command: NudgeCommand, llm_complete: LlmComplete,
) -> NudgeReply:
    action = command.action
    if action in _WITH_MODEL:
        return await _WITH_MODEL[action](session, ctx, command, llm_complete)
    if action in _PLAIN:
        return await _PLAIN[action](session, ctx, command)
    return reply(S.NEEDS_CLARIFICATION, "I can set, list, move, snooze, finish or cancel reminders - what would you like to do?")
