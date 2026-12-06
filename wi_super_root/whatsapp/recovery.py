"""Messages a restart cut off: the webhook already told Meta 200 (so Meta
won't send them again) and the turn ran in this process's memory, so when
the process stopped (a crash, an out-of-memory kill, a deploy that didn't
wait) the person never got an answer.

inbound_messages is the durable record (webhook.py): RECEIVED when a
message arrives, REPLIED as soon as its answer is sent (turns.py), DONE or
FAILED when its turn ends. Only RECEIVED is recovered, so a restart during
the demo cards or the log after an answer never causes an apology. A sweep every
RECOVERY_SWEEP_SECONDS takes over the ones still RECEIVED after longer
than any turn may run (turn timeout + a margin, so a turn still finishing
on another instance during a deploy is never touched), from the last
RECOVERY_WINDOW only - after that the person has moved on:

- the run stopped partway (its checkpoint has a next step) -> continued
  from the checkpoint (graph.resume_interrupted_run) and the answer sent;
- otherwise (it never reached the agent, or the reply was ready but not
  sent) -> one short apology asking them to send it again.

Claiming is one UPDATE ... RETURNING, so two instances never take the same
message. One reply per person per sweep, inside their turn lock.
"""
import asyncio
import contextlib
import logging
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from wi_common.db.session import db_manager
from wi_common.utils.phone import find_user_by_phone
from wi_super_root import telemetry
from wi_super_root.agent.graph import resume_interrupted_run
from wi_super_root.agent.waiting import undo_send
from wi_super_root.config import get_settings
from wi_super_root.whatsapp import inbound
from wi_super_root.whatsapp.send import send_reply_buttons_message, send_text_message
from wi_super_root.whatsapp.turns import _one_turn_at_a_time, send_agent_reply

logger = logging.getLogger("wi_super_root.whatsapp.recovery")

RECOVERY_SWEEP_SECONDS = 60.0
RECOVERY_WINDOW = timedelta(minutes=30)
_MARGIN = timedelta(seconds=60)
RECOVERING = "RECOVERING"     # fits inbound_messages.status (String(10))

APOLOGY = "Sorry - I restarted while I was answering your last message and lost it. Could you send it again?"
APOLOGY_SEVERAL = "Sorry - I restarted while I was answering your last messages and lost them. Could you send them again?"


def _stale_after() -> timedelta:
    return timedelta(seconds=get_settings().agent.turn_timeout_seconds) + _MARGIN


async def claim_cut_off(now: datetime) -> list[tuple[str, str, datetime]]:
    """Takes over every message whose turn a restart cut off: (wamid,
    from_number, received_at), oldest first."""
    async with db_manager.session() as session:
        rows = (await session.execute(text(
            "UPDATE inbound_messages SET status = :recovering "
            "WHERE status = 'RECEIVED' AND received_at < :stale AND received_at > :oldest "
            "RETURNING wamid, from_number, received_at"
        ), {"recovering": RECOVERING, "stale": now - _stale_after(), "oldest": now - RECOVERY_WINDOW})).all()
        await session.commit()
    return sorted(((r[0], r[1], r[2]) for r in rows), key=lambda r: r[2])


async def _user_id(from_number: str) -> uuid.UUID | None:
    async with db_manager.session() as session:
        user = await find_user_by_phone(session, from_number)
    return user.id if user is not None else None


async def recover_number(from_number: str, wamids: list[str]) -> str:
    """One person's cut-off messages: continue the latest run if it can be,
    else apologise once. Returns the outcome, for the metric."""
    outcome = "apologised"
    async with _one_turn_at_a_time(from_number):
        user_id = await _user_id(from_number)
        reply = await resume_interrupted_run(user_id, from_number, wamids[-1]) if user_id is not None else None
        if reply is not None and reply.messages:
            await send_agent_reply(send_text_message, send_reply_buttons_message, from_number, reply)
            outcome = "resumed"
            if len(wamids) > 1:          # the earlier ones are lost: say so once
                await asyncio.to_thread(send_text_message, from_number, APOLOGY_SEVERAL)
        else:
            await asyncio.to_thread(send_text_message, from_number, APOLOGY_SEVERAL if len(wamids) > 1 else APOLOGY)
    for wamid in wamids:
        await inbound.finish_inbound(wamid)
    return outcome


async def sweep(now: datetime | None = None) -> dict[str, int]:
    claimed = await claim_cut_off(now or datetime.now(UTC))
    by_number: dict[str, list[str]] = defaultdict(list)
    for wamid, from_number, _ in claimed:
        by_number[from_number].append(wamid)
    outcomes: dict[str, int] = defaultdict(int)
    for from_number, wamids in by_number.items():
        try:
            outcome = await recover_number(from_number, wamids)
        except Exception:
            logger.error("could not recover a cut-off turn", exc_info=True, extra={"messages": len(wamids)})
            for wamid in wamids:
                with contextlib.suppress(Exception):
                    await inbound.fail_inbound(wamid)
            outcome = "failed"
        outcomes[outcome] += 1
        telemetry.turns_recovered.add(1, {"outcome": outcome})
    if claimed:
        logger.warning("recovered turns a restart cut off", extra={"messages": len(claimed), **outcomes})
    return dict(outcomes)


async def run(stop: asyncio.Event, first_delay_seconds: float = 30.0) -> None:
    """The background loop wi-super-root starts at boot."""
    delay = first_delay_seconds
    while not stop.is_set():
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=delay)
        if stop.is_set():
            return
        try:
            await sweep()
        except Exception:
            logger.error("turn recovery sweep failed", exc_info=True)
        try:
            await undo_send.sweep()      # emails whose Undo window ended during a restart
        except Exception:
            logger.error("queued email sweep failed", exc_info=True)
        delay = RECOVERY_SWEEP_SECONDS
