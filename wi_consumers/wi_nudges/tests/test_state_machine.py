import pytest

from wi_nudges.state_machine import Event, IllegalTransition, apply, can_apply, is_noop


def test_a_fired_reminder_stays_open_until_the_user_acts():
    assert apply("SCHEDULED", Event.FIRE) == "OPEN"
    assert apply("OPEN", Event.FIRE) if can_apply("OPEN", Event.FIRE) else True
    assert not can_apply("OPEN", Event.FIRE)


def test_done_and_got_it_are_different_end_states():
    assert apply("OPEN", Event.DONE) == "DONE"
    assert apply("OPEN", Event.ACK) == "ACKNOWLEDGED"


def test_snooze_and_refire():
    assert apply("OPEN", Event.SNOOZE) == "SNOOZED"
    assert apply("SNOOZED", Event.FIRE) == "OPEN"
    assert apply("SNOOZED", Event.SNOOZE) == "SNOOZED"


def test_skip_and_cancel_close_the_occurrence():
    assert apply("OPEN", Event.SKIP) == "CANCELLED"
    assert apply("SCHEDULED", Event.CANCEL) == "CANCELLED"


def test_missed_only_from_live_open_states_and_still_completable_late():
    assert apply("OPEN", Event.MISS) == "MISSED"
    assert apply("SNOOZED", Event.MISS) == "MISSED"
    assert apply("MISSED", Event.DONE) == "DONE"
    with pytest.raises(IllegalTransition):
        apply("DONE", Event.MISS)


def test_pause_and_resume():
    assert apply("SCHEDULED", Event.PAUSE) == "PAUSED"
    assert apply("PAUSED", Event.RESUME) == "SCHEDULED"


@pytest.mark.parametrize("state", ["DONE", "ACKNOWLEDGED", "CANCELLED"])
def test_closed_states_accept_nothing_but_undo_handled_by_the_caller(state):
    for event in Event:
        assert not can_apply(state, event)


def test_a_repeated_tap_is_a_noop_not_an_error():
    assert is_noop("DONE", Event.DONE)
    assert is_noop("ACKNOWLEDGED", Event.ACK)
    assert is_noop("CANCELLED", Event.SKIP)
    assert not is_noop("OPEN", Event.DONE)
    assert not is_noop("DONE", Event.ACK)


def test_illegal_transitions_raise():
    with pytest.raises(IllegalTransition):
        apply("DONE", Event.SNOOZE)
