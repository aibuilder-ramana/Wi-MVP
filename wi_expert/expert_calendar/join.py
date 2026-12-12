"""When the Google Meet room of a consultation can be entered (D41).

One rule, one place: the room opens 10 minutes before the start and closes
15 minutes after the end, and the link is only handed out while it is open.
The front uses the server's seconds (not the device clock) to refresh its
state at each boundary. A canceled consultation never hands out the link.
"""
import math
from datetime import datetime, timedelta

from wi_common.db.models import ExpertConsultation

from .schemas import JoinOut, JoinState

JOIN_OPENS_BEFORE = timedelta(minutes=10)
JOIN_CLOSES_AFTER = timedelta(minutes=15)


def _seconds(delta: timedelta) -> int:
    """Whole seconds left, rounded up, never negative (the front schedules with these).

    Rounded up so that 0 means the boundary has passed: with a floor, a request
    0.4 s before the boundary got "0 seconds left" and a state not yet changed,
    and the front had nothing to wait for.
    """
    return max(0, math.ceil(delta.total_seconds()))


def join_state(consultation: ExpertConsultation, now: datetime) -> JoinOut | None:
    """The consultation's room state at `now`; None when there is no Meet link."""
    if not consultation.meet_url:
        return None
    opens_at = consultation.starts_at - JOIN_OPENS_BEFORE
    closes_at = consultation.ends_at + JOIN_CLOSES_AFTER
    if consultation.status == "canceled":
        state: JoinState = "canceled"
    elif now < opens_at:
        state = "not_yet"
    elif now < closes_at:
        state = "open"
    else:
        state = "closed"
    return JoinOut(
        state=state,
        opens_at=opens_at,
        closes_at=closes_at,
        seconds_to_open=_seconds(opens_at - now),
        seconds_to_start=_seconds(consultation.starts_at - now),
        seconds_to_close=_seconds(closes_at - now),
        seconds_to_end=_seconds(consultation.ends_at - now),
        meet_url=consultation.meet_url if state == "open" else None,
    )
