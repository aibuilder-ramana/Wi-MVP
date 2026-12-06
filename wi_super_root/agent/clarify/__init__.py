"""Clarify: before Wi acts or answers, it asks once for only what it can't
decide itself, all at once, and assumes (and says) the rest. One file per
use case, each with its own strategy:

    question.py         a question (get_answer): understand it, ask only what
                        flips the answer and is costly to guess, Just suggest
    email.py            an email: who it goes to, what it says
    calendar.py         an event: what it is, when
    food.py             a food order: what to order
    missing_details.py  shared: ask, keep the request waiting, fill the
                        fields from the answer, recall what was given
    (reminders still ask inside wi_nudges; they move to reminder.py next)

answer(): the user answered a tool's question (the reply router matched
their message to the waiting request) - the use case finishes it in code
(the draft, or one more question). None: the agent carries it on.
"""
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.runnables import RunnableConfig

from wi_super_root.agent.clarify import calendar, email
from wi_super_root.agent.clarify.missing_details import Waiting

logger = logging.getLogger("wi_super_root.agent.clarify")

Finish = Callable[[uuid.UUID, Waiting, RunnableConfig], Awaitable[tuple[str, dict[str, Any] | None] | None]]
FINISHERS: dict[str, Finish] = {email.TOOL: email.finish, calendar.TOOL: calendar.finish}


async def answer(user_id: uuid.UUID, payload: dict[str, Any], reply: str,
                 config: RunnableConfig) -> tuple[str, dict[str, Any] | None] | None:
    """Wi's reply - a draft with Yes / No, or what is still missing - when
    code can finish the request; None when the agent should."""
    waiting = Waiting.of(payload, reply)
    finish = FINISHERS.get(waiting.tool)
    if finish is None or not reply.strip():
        return None
    try:
        return await finish(user_id, waiting, config)
    except Exception:
        logger.exception("finishing %s in code failed, the agent carries it on", waiting.tool)
        return None
