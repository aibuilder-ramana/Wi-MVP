"""Structured LLM fallback for a when-phrase the deterministic grammar
could not place. It is deliberately boxed in: it returns a candidate
wall-clock time (never a timestamp the model computed with its own idea
of "now" - the current local time is handed in), the candidate is
validated by the same rules as any other, and the caller ALWAYS confirms
it with the user before creating anything.
"""
import json
import logging
import re
import uuid
from datetime import date, datetime, timedelta
from typing import Awaitable, Callable, Optional
from zoneinfo import ZoneInfo

from llm_gateway.usage import Feature, LLMUsage

from . import schemas
from .recurrence import rule_needs_month_end_policy
from .time_rules import Resolved, localize

logger = logging.getLogger("wi_nudges.parser_fallback")

LlmComplete = schemas.LlmComplete

MAX_DURATION_MINUTES = 7 * 24 * 60   # longer spans are dates, so they go through the confirmed "local" path

_SYSTEM = """You convert a reminder time phrase into a structured schedule. You are given the user's current local date/time and a phrase. Reply with ONLY a JSON object, nothing else:
{"in_minutes": integer or null, "local": "YYYY-MM-DDTHH:MM" or null, "recurrence": null or {"freq": "daily"|"weekly"|"monthly", "interval": 1, "byday": [0-6, Monday=0], "month_day": 1-31 or "last"}, "ends_on": "YYYY-MM-DD" or null}
Use "in_minutes" ONLY when the phrase is a plain length of time from now, however it is worded ("in 5 mins", "another 5 minutes", "after an hour", "a couple of hours from now" -> 120, "half an hour" -> 30); never compute a clock time for it. Otherwise "local" is the FIRST time the reminder should fire, in the user's local time, strictly in the future. If a date is given with no time use 09:00. If you cannot determine a time, return {"local": null, "in_minutes": null}."""


async def parse(
    when_text: str, now_utc: datetime, tz_name: str, llm_complete: LlmComplete, *, user_id: uuid.UUID,
) -> Resolved | None:
    tz = ZoneInfo(tz_name)
    now_local = now_utc.astimezone(tz).replace(tzinfo=None, second=0, microsecond=0)
    user = f"Now: {now_local:%Y-%m-%d %H:%M} ({now_local:%A}). Phrase: {when_text!r}"
    try:
        raw = await llm_complete(_SYSTEM, user, LLMUsage(Feature.NUDGES_TIME_PARSING, user_id))
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        data = json.loads(match.group(0)) if match else {}
        minutes = data.get("in_minutes")
        if isinstance(minutes, (int, float)) and not isinstance(minutes, bool) and 1 <= minutes <= MAX_DURATION_MINUTES:
            # A duration is added to "now" by code - the model never does the clock arithmetic.
            due_utc = now_utc.replace(second=0, microsecond=0) + timedelta(minutes=int(minutes))
            return Resolved(
                due_local=due_utc.astimezone(tz).replace(tzinfo=None), due_utc=due_utc, tz=tz_name,
                explicit_time=True, confirm=False,
            )
        local = data.get("local")
        if not local:
            return None
        # Deliberately naive: a wall-clock time in the user's zone, compared to the
        # equally naive now_local and localized to UTC by localize() below.
        due_local = datetime.strptime(local, "%Y-%m-%dT%H:%M")  # noqa: DTZ007
        if due_local <= now_local or due_local > now_local + timedelta(days=366 * 5):
            return None
        recurrence = data.get("recurrence")
        if recurrence is not None:
            if recurrence.get("freq") not in ("daily", "weekly", "monthly"):
                return None
            recurrence = {k: v for k, v in recurrence.items() if k in ("freq", "interval", "byday", "month_day", "month_end") and v is not None}
            recurrence["interval"] = max(1, int(recurrence.get("interval", 1)))
            if rule_needs_month_end_policy(recurrence):
                recurrence["month_end"] = "last_day"
        ends_on = date.fromisoformat(data["ends_on"]) if data.get("ends_on") else None
        return Resolved(
            due_local=due_local, due_utc=localize(due_local, tz), tz=tz_name,
            recurrence=recurrence, ends_on=ends_on, explicit_time=True, confirm=True,
        )
    except Exception:
        logger.warning("llm fallback parse failed", exc_info=True)
        return None
