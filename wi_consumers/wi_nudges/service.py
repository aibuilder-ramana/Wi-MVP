"""wi_nudges' public API - what the agent tool, the WhatsApp webhook and
the worker call. Everything here owns its own transaction.

Idempotency: every command and tap is keyed by (user, inbound message id,
kind, command key) in nudge_operations, written in the same transaction
as its effect. A webhook retry or a restart mid-processing replays the
stored reply instead of acting twice; a concurrent duplicate loses the
unique-constraint race and returns the winner's stored reply.
"""
import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timezone
from typing import Awaitable, Callable, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from wi_common.config import get_settings
from wi_common.db.session import db_manager

from . import commands, delivery, payloads, presentation, taps
from . import repository as repo
from .common import reply
from .deadlines import answers as deadline_answers
from .deadlines import texts as deadline_texts
from .schemas import NudgeCommand, NudgeContext, NudgeReply, NudgeStatus

logger = logging.getLogger("wi_nudges.service")

LlmComplete = Callable[[str, str], Awaitable[str]] | None
_MAX_TRIES = 3


def command_key(command: NudgeCommand) -> str:
    """Identity of a command inside one message. Content-based rather than
    positional: parallel tool calls run in nondeterministic order, so an
    index could pair a retry's command with the wrong stored result."""
    def norm(value: str | None) -> str:
        return " ".join((value or "").lower().split())

    material = json.dumps([
        command.action, norm(command.title), command.kind, norm(command.when_text),
        norm(command.target_text), command.scope,
    ])
    return hashlib.sha1(material.encode(), usedforsecurity=False).hexdigest()[:24]


def nudges_enabled_for(phone_number: str) -> bool:
    return get_settings().feature_flags.nudges_enabled_for(phone_number)


async def _idempotent(
    ctx: NudgeContext, kind: str, key: str, run: Callable[[AsyncSession], Awaitable[NudgeReply]],
) -> NudgeReply:
    if ctx.inbound_message_id is None:
        async with db_manager.session() as session:
            return await run(session)
    last_error: Exception | None = None
    for _ in range(_MAX_TRIES):
        try:
            async with db_manager.session() as session:
                operation = repo.OperationKey(ctx.user_id, ctx.inbound_message_id, kind, key)
                stored = await repo.get_operation(session, operation)
                if stored is not None:
                    return NudgeReply.model_validate(stored.result)
                result = await run(session)
                repo.add_operation(session, operation, result.model_dump(mode="json"))
                return result
        except IntegrityError as error:
            # A concurrent duplicate committed first; loop and read its result.
            last_error = error
    if last_error is None:
        raise RuntimeError("idempotent command loop ended without a result or an error")
    raise last_error


async def handle_command(
    ctx: NudgeContext, command: NudgeCommand, llm_complete: LlmComplete = None,
) -> NudgeReply:
    return await _idempotent(
        ctx, "command", command_key(command), lambda session: commands.dispatch(session, ctx, command, llm_complete),
    )


async def handle_tap(  # noqa: PLR0913 - entry point the webhook and tests call; now/llm_complete are optional test seams
    user_id: uuid.UUID, from_number: str, raw_payload: str, wamid: str | None,
    now: datetime | None = None, llm_complete: LlmComplete = None,
) -> NudgeReply:
    """A button tap (template quick-reply or interactive reply - the
    webhook normalises both to the raw payload string)."""
    decoded = payloads.decode(raw_payload)
    if decoded is None:
        return reply(NudgeStatus.NOT_FOUND, "That button is no longer valid.")
    ctx = NudgeContext(user_id, from_number, wamid, now or datetime.now(UTC))
    return await _idempotent(
        ctx, "tap", hashlib.sha1(raw_payload.encode(), usedforsecurity=False).hexdigest()[:24],
        lambda session: taps.handle(session, ctx, decoded, llm_complete),
    )


def is_deadline_reply_candidate(text: str) -> bool:
    """A bare yes / no / details - cheap enough to test before any lookup, so
    ordinary messages never cost a database round trip."""
    return deadline_answers.classify_reply(text) is not None or deadline_answers.classify_toggle(text) is not None


async def handle_deadline_reply(  # noqa: PLR0913 - entry point the webhook and tests call; now/llm_complete are optional test seams
    user_id: uuid.UUID, from_number: str, text: str, wamid: str | None,
    now: datetime | None = None, llm_complete: LlmComplete = None,
) -> NudgeReply | None:
    """A typed yes / no / details to a deadline suggestion, routed before the
    model: the agent's conversation never saw the question (Wi sent it from
    the worker), so a bare "yes" would otherwise mean nothing to it.

    Returns None when this is not an answer to an open suggestion - nothing
    is waiting, or something else was asked more recently (an email draft) and
    the agent's own arbitration should pick - so the caller sends the message
    to the agent as usual. An OLDER unrelated pending question never blocks it."""
    toggle = deadline_answers.classify_toggle(text)
    if toggle is not None:
        # "stop suggesting promises" / "suggest promises again": a setting, valid with or without an open question.
        now = now or datetime.now(UTC)
        ctx = NudgeContext(user_id, from_number, wamid, now)
        return await _idempotent(
            ctx, "suggestion_toggle", hashlib.sha1(f"toggle:{toggle}".encode(), usedforsecurity=False).hexdigest()[:24],
            lambda session: deadline_answers.toggle_category(session, ctx, *toggle),
        )
    answer = deadline_answers.classify_reply(text)
    if answer is None:
        return None
    now = now or datetime.now(UTC)
    key = hashlib.sha1(f"deadline_reply:{answer}".encode(), usedforsecurity=False).hexdigest()[:24]
    async with db_manager.session() as session:
        if wamid is not None:                    # a redelivered message replays its first answer
            stored = await repo.get_operation(session, repo.OperationKey(user_id, wamid, "deadline_reply", key))
            if stored is not None:
                return NudgeReply.model_validate(stored.result)
        live = await repo.live_pending(session, user_id, now)
    ours = [p for p in live if p.kind == deadline_texts.NUDGE_PENDING_KIND]
    if not ours:
        logger.info("deadline reply not routed user_id=%s reason=no_open_question", user_id)
        return None
    if live[0].kind != deadline_texts.NUDGE_PENDING_KIND:
        # Something else (an email draft, a reminder question) was asked more recently:
        # a bare "yes" most likely answers that, and the agent's own arbitration decides.
        logger.info("deadline reply not routed user_id=%s reason=newer_pending_of_another_kind kind=%s", user_id, live[0].kind)
        return None
    pending_id = ours[0].id                      # newest first
    ctx = NudgeContext(user_id, from_number, wamid, now)

    async def run(session: AsyncSession) -> NudgeReply:
        pending = await repo.get_pending(session, pending_id, for_update=True)
        if pending is None or pending.user_id != user_id:
            return reply(NudgeStatus.NOT_FOUND, "That question is no longer valid - just ask me again.")
        return await commands.resolve_pending(session, ctx, pending, answer, llm_complete)

    return await _idempotent(ctx, "deadline_reply", key, run)


@dataclass(frozen=True)
class Disclosure:
    occurrence_id: str
    text: str


async def pending_disclosures(user_id: uuid.UUID, now: datetime | None = None) -> list[Disclosure]:
    """Reminders that failed to deliver and haven't been mentioned yet - the
    webhook sends these before handling the user's next message."""
    now = now or datetime.now(UTC)
    async with db_manager.session() as session:
        rows = await repo.undisclosed_failures(session, user_id)
    out = []
    for occurrence, nudge in rows:
        when = presentation.format_when(occurrence.due_at, nudge.tz, now)
        title = presentation.truncate(presentation.clean_title(nudge.title), presentation.MAX_TITLE_IN_REPLY)
        out.append(Disclosure(
            str(occurrence.id),
            f"I tried to remind you about \"{title}\" ({when}) but it may not have reached you. "
            "It's still open - say \"done\", or tell me when to remind you again.",
        ))
    return out


async def mark_disclosed(occurrence_ids: list[str], now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    async with db_manager.session() as session:
        for occurrence_id in occurrence_ids:
            found = await repo.get_occurrence(session, uuid.UUID(occurrence_id), for_update=True)
            if found is not None and found[0].disclosed_at is None:
                found[0].disclosed_at = now


async def touch_inbound(user_id: uuid.UUID, now: datetime | None = None) -> None:
    """Records that the user just messaged us - starts the 24h window in
    which free-form reminder buttons can be sent."""
    async with db_manager.session() as session:
        await repo.touch_inbound(session, user_id, now or datetime.now(UTC))


apply_status = delivery.apply_status
record_status = delivery.record_status
