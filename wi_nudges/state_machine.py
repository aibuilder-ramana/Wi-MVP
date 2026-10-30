"""The occurrence lifecycle as a pure transition table - no I/O. Spec
v1.2 sections 2.2-2.4: a fired reminder stays OPEN until the user acts;
Done (finished) and Got it (acknowledged) are different end states;
Skip closes one occurrence of a series without completing it.
"""
import enum
from typing import Optional

from wi_data_access.models import OccurrenceState

S = OccurrenceState


class Event(str, enum.Enum):
    FIRE = "fire"
    DONE = "done"
    ACK = "ack"
    SNOOZE = "snooze"
    SKIP = "skip"
    CANCEL = "cancel"
    PAUSE = "pause"
    RESUME = "resume"
    MISS = "miss"
    RESCHEDULE = "reschedule"


class IllegalTransition(Exception):
    def __init__(self, state: str, event: Event):
        super().__init__(f"{event.value} is not allowed from {state}")
        self.state = state
        self.event = event


CLOSED = frozenset({S.DONE.value, S.ACKNOWLEDGED.value, S.CANCELLED.value})
LIVE = frozenset({S.SCHEDULED.value, S.OPEN.value, S.SNOOZED.value, S.PAUSED.value})
# States the delivery worker may fire from.
FIREABLE = frozenset({S.SCHEDULED.value, S.SNOOZED.value})

_CLOSE_EVENTS = {
    Event.DONE: S.DONE,
    Event.ACK: S.ACKNOWLEDGED,
    Event.SKIP: S.CANCELLED,
    Event.CANCEL: S.CANCELLED,
}

_TABLE = {
    S.SCHEDULED: {
        Event.FIRE: S.OPEN, Event.DONE: S.DONE, Event.ACK: S.ACKNOWLEDGED, Event.SKIP: S.CANCELLED,
        Event.CANCEL: S.CANCELLED, Event.PAUSE: S.PAUSED, Event.RESCHEDULE: S.SCHEDULED,
    },
    S.OPEN: {
        Event.DONE: S.DONE, Event.ACK: S.ACKNOWLEDGED, Event.SNOOZE: S.SNOOZED, Event.SKIP: S.CANCELLED,
        Event.CANCEL: S.CANCELLED, Event.MISS: S.MISSED, Event.RESCHEDULE: S.SCHEDULED,
        Event.PAUSE: S.PAUSED,
    },
    S.SNOOZED: {
        Event.FIRE: S.OPEN, Event.DONE: S.DONE, Event.ACK: S.ACKNOWLEDGED, Event.SNOOZE: S.SNOOZED,
        Event.SKIP: S.CANCELLED, Event.CANCEL: S.CANCELLED, Event.MISS: S.MISSED,
        Event.RESCHEDULE: S.SCHEDULED, Event.PAUSE: S.PAUSED,
    },
    # Resume lands on SCHEDULED; the caller moves it straight to OPEN
    # (no notification) when the due time passed while paused.
    S.PAUSED: {
        Event.RESUME: S.SCHEDULED, Event.CANCEL: S.CANCELLED, Event.SKIP: S.CANCELLED,
        Event.RESCHEDULE: S.SCHEDULED,
    },
    # A late "Done"/"Got it" on an old message is accepted - the user
    # really did it - and a reschedule reopens it.
    S.MISSED: {
        Event.DONE: S.DONE, Event.ACK: S.ACKNOWLEDGED, Event.RESCHEDULE: S.SCHEDULED,
    },
    S.DONE: {},
    S.ACKNOWLEDGED: {},
    S.CANCELLED: {},
}


def apply(state: str, event: Event) -> str:
    try:
        return _TABLE[S(state)][event].value
    except KeyError:
        raise IllegalTransition(state, event) from None


def can_apply(state: str, event: Event) -> bool:
    return event in _TABLE[S(state)]


def is_noop(state: str, event: Event) -> bool:
    """True when the occurrence is already where `event` would put it -
    an old or repeated button tap is then a harmless success, not an error.
    """
    target: Optional[OccurrenceState] = _CLOSE_EVENTS.get(event)
    return target is not None and state == target.value
