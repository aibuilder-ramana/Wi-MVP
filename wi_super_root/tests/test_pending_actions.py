"""Covers _pending_actions._resolve_pending - the actual ambiguous/expiry
decision logic behind confirm_send_email/confirm_create_event's shared
resolve_pending (see agent/helpers/_pending_actions.py's module docstring),
pulled out as a pure function specifically so it's testable without a
database.

The case test_a_lone_expired_action_does_not_count_as_pending covers a
real, previously-permanently-stuck bug: a stale PENDING row whose TTL had
passed used to keep counting toward "more than one kind is pending",
permanently blocking every future confirm of a different kind with a
false AMBIGUOUS.
"""
from datetime import datetime, timedelta, timezone

from wi_data_access.models import PendingActionStatus, PendingAgentAction
from wi_super_root.agent.helpers._pending_actions import _resolve_pending

_NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _action(kind: str, minutes_until_expiry: int) -> PendingAgentAction:
    return PendingAgentAction(
        kind=kind,
        payload={},
        status=PendingActionStatus.PENDING,
        expires_at=_NOW + timedelta(minutes=minutes_until_expiry),
    )


def test_nothing_pending_is_not_ambiguous():
    action, ambiguous = _resolve_pending([], _NOW)
    assert action is None
    assert ambiguous is False


def test_single_pending_action_resolves_cleanly():
    only = _action("send_email", minutes_until_expiry=30)
    action, ambiguous = _resolve_pending([only], _NOW)
    assert action is only
    assert ambiguous is False


def test_two_different_kinds_pending_is_ambiguous():
    newer_email = _action("send_email", minutes_until_expiry=30)
    older_event = _action("create_event", minutes_until_expiry=30)
    # Caller always passes newest-first (matches find_pending_action's
    # own ORDER BY created_at DESC).
    action, ambiguous = _resolve_pending([newer_email, older_event], _NOW)
    assert ambiguous is True
    assert action is newer_email


def test_two_pending_of_the_same_kind_is_not_ambiguous_latest_wins():
    newer = _action("send_email", minutes_until_expiry=30)
    older = _action("send_email", minutes_until_expiry=45)
    action, ambiguous = _resolve_pending([newer, older], _NOW)
    assert ambiguous is False
    assert action is newer


def test_a_lone_expired_action_does_not_count_as_pending():
    expired = _action("send_email", minutes_until_expiry=-5)
    action, ambiguous = _resolve_pending([expired], _NOW)
    assert action is None
    assert ambiguous is False


def test_an_expired_action_of_one_kind_does_not_make_the_other_kind_ambiguous():
    # The bug this guards against: a stale, never-revisited draft that's
    # past its TTL must NOT block a confirm of a different, genuinely
    # live kind by looking "ambiguous".
    stale_email = _action("send_email", minutes_until_expiry=-120)
    live_event = _action("create_event", minutes_until_expiry=30)
    action, ambiguous = _resolve_pending([stale_email, live_event], _NOW)
    assert ambiguous is False
    assert action is live_event


# ---- reminder (wi_nudges) questions share the same arbitration -----------

def test_a_nudge_question_and_an_email_draft_together_are_ambiguous():
    nudge = _action("nudge_cancel", minutes_until_expiry=30)
    email = _action("send_email", minutes_until_expiry=30)
    action, ambiguous = _resolve_pending([nudge, email], _NOW)
    assert ambiguous is True and action is nudge


def test_two_nudge_kinds_pending_are_ambiguous_but_one_kind_is_not():
    assert _resolve_pending([_action("nudge_cancel", 30), _action("nudge_pending_create", 30)], _NOW)[1] is True
    assert _resolve_pending([_action("nudge_cancel", 30), _action("nudge_cancel", 45)], _NOW)[1] is False


def test_an_expired_nudge_question_does_not_block_an_email_confirmation():
    live_email = _action("send_email", minutes_until_expiry=30)
    stale_nudge = _action("nudge_cancel", minutes_until_expiry=-5)
    action, ambiguous = _resolve_pending([live_email, stale_nudge], _NOW)
    assert action is live_email and ambiguous is False


def test_nudge_kinds_are_described_for_the_confirmation_classifier():
    from wi_super_root.agent.helpers._pending_actions import NUDGE_KINDS, _describe, label_for

    pending = PendingAgentAction(kind="nudge_cancel", payload={"summary": "cancel the reminder: call Mom"},
                                 status=PendingActionStatus.PENDING, expires_at=_NOW)
    assert _describe(pending) == "a reminder question - cancel the reminder: call Mom"
    assert all(label_for(kind) == "reminder question" for kind in NUDGE_KINDS)
    assert label_for("send_email") == "email draft" and label_for("create_event") == "calendar event draft"


def test_the_email_and_calendar_descriptions_are_unchanged():
    from wi_super_root.agent.helpers._pending_actions import _describe

    email = PendingAgentAction(kind="send_email", payload={"to": "a@b.c", "subject": "hi"},
                               status=PendingActionStatus.PENDING, expires_at=_NOW)
    event = PendingAgentAction(kind="create_event", payload={"summary": "Standup", "start_iso": "s", "end_iso": "e"},
                               status=PendingActionStatus.PENDING, expires_at=_NOW)
    assert _describe(email) == "an email to a@b.c with subject 'hi'"
    assert _describe(event) == "a calendar event 'Standup' from s to e"
