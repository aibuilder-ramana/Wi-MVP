"""service.handle_command / handle_tap: list, done, snooze, skip, cancel,
modify, undo, settings, and confirmation arbitration."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from wi_common.db.models import (
    Nudge, NudgeOccurrence, NudgePreference, PendingActionStatus, PendingAgentAction,
)
from wi_nudges import payloads, service
from wi_nudges.schemas import NudgeStatus

from .helpers import NOW, at, cmd, ctx, get_occurrence_row, make_nudge, occurrences, set_occurrence

pytestmark = pytest.mark.asyncio
S = NudgeStatus
WEEKLY = {"freq": "weekly", "interval": 1, "byday": [4]}


async def run(user_id, phone, action, request="", msg=None, **kw):
    return await service.handle_command(
        ctx(user_id, phone, msg or f"wamid.{uuid.uuid4().hex[:8]}"), cmd(action, request or action, **kw))


async def tap(user_id, phone, payload, msg=None):
    return await service.handle_tap(user_id, phone, payload, msg or f"wamid.{uuid.uuid4().hex[:8]}", now=NOW)


# --------------------------------------------------------------------- list

async def test_list_shows_upcoming_reminders_and_hides_past_ones_not_marked_done(db, make_user):
    user_id, phone = await make_user()
    await make_nudge(db, user_id, "later thing", due=at(hours=48))
    await make_nudge(db, user_id, "soon thing", due=at(hours=2))
    await make_nudge(db, user_id, "open thing", due=at(hours=-3), fired=True)
    reply = await run(user_id, phone, "list")
    lines = [l for l in reply.text.splitlines() if l[:2] in ("1.", "2.", "3.")]
    assert lines == ["1. soon thing", "2. later thing"]
    assert reply.text.startswith("You have 2 reminders:")
    assert "open thing" not in reply.text and "not marked done yet" not in reply.text


async def test_empty_list_says_so(db, make_user):
    user_id, phone = await make_user()
    assert "no open reminders" in (await run(user_id, phone, "list")).text


async def test_at_most_five_are_shown_with_a_count_of_the_rest(db, make_user):
    user_id, phone = await make_user()
    for index in range(7):
        await make_nudge(db, user_id, f"item {index}", due=at(hours=index + 1))
    reply = await run(user_id, phone, "list")
    assert len([l for l in reply.text.splitlines() if l[:1].isdigit()]) == 5 and "...and 2 more." in reply.text


# ----------------------------------------------------------- done / got it

async def test_done_and_got_it_produce_different_end_states(db, make_user):
    user_id, phone = await make_user()
    _, todo = await make_nudge(db, user_id, "pay rent", due=at(hours=-1), fired=True)
    _, event = await make_nudge(db, user_id, "dentist", due=at(hours=-1), kind="event", fired=True)
    await tap(user_id, phone, payloads.encode("done", str(todo)))
    await tap(user_id, phone, payloads.encode("ack", str(event)))
    assert (await get_occurrence_row(db, todo)).state == "DONE"
    assert (await get_occurrence_row(db, event)).state == "ACKNOWLEDGED"


async def test_a_repeated_tap_is_a_harmless_noop(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=-1), fired=True)
    first = await tap(user_id, phone, payloads.encode("done", str(occ)))
    second = await tap(user_id, phone, payloads.encode("done", str(occ)))
    assert first.status == second.status == S.COMPLETED and second.text.startswith("Already marked done")
    assert (await get_occurrence_row(db, occ)).state == "DONE"


async def test_done_on_the_original_message_still_works_after_a_snooze(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=-1), fired=True)
    original_done = payloads.encode("done", str(occ))
    await tap(user_id, phone, payloads.encode("snzto", str(occ), "1h"))
    assert (await get_occurrence_row(db, occ)).state == "SNOOZED"
    await tap(user_id, phone, original_done)
    assert (await get_occurrence_row(db, occ)).state == "DONE"


async def test_a_tap_on_a_closed_reminder_explains_instead_of_erroring(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=-1), fired=True)
    await tap(user_id, phone, payloads.encode("done", str(occ)))
    reply = await tap(user_id, phone, payloads.encode("snz", str(occ)))
    assert reply.status == S.CONFLICT and "nothing to snooze" in reply.text


async def test_typed_done_resolves_by_the_words_in_the_title(db, make_user):
    user_id, phone = await make_user()
    _, a = await make_nudge(db, user_id, "pay the electric bill", due=at(hours=-1), fired=True)
    await make_nudge(db, user_id, "call Mom", due=at(hours=-2), fired=True)
    reply = await run(user_id, phone, "complete", "done with the electric bill", target_text="electric bill")
    assert reply.status == S.COMPLETED and "pay the electric bill" in reply.text
    assert (await get_occurrence_row(db, a)).state == "DONE"


async def test_an_ambiguous_target_asks_which_and_a_number_then_resolves(db, make_user):
    user_id, phone = await make_user()
    _, a = await make_nudge(db, user_id, "call Mom", due=at(hours=-1), fired=True)
    _, b = await make_nudge(db, user_id, "call the dentist", due=at(hours=-2), fired=True)
    ask = await run(user_id, phone, "complete", "done with the call", target_text="call")
    assert ask.status == S.NEEDS_CLARIFICATION and "Which one" in ask.text
    resolved = await run(user_id, phone, "complete", "2", target_text="2")
    assert resolved.status == S.COMPLETED
    states = {a: (await get_occurrence_row(db, a)).state, b: (await get_occurrence_row(db, b)).state}
    assert sorted(states.values()) == ["DONE", "OPEN"]


async def test_no_match_lists_what_exists(db, make_user):
    user_id, phone = await make_user()
    await make_nudge(db, user_id, "call Mom")
    reply = await run(user_id, phone, "complete", "x", target_text="tax return")
    assert reply.status == S.NOT_FOUND and "call Mom" in reply.text


# ------------------------------------------------------------------- snooze

async def test_snooze_preserves_the_due_date(db, make_user):
    user_id, phone = await make_user()
    due = at(hours=-1)
    _, occ = await make_nudge(db, user_id, due=due, fired=True)
    reply = await tap(user_id, phone, payloads.encode("snzto", str(occ), "1h"))
    row = await get_occurrence_row(db, occ)
    assert reply.status == S.COMPLETED and row.state == "SNOOZED"
    assert row.due_at == due and row.next_fire_at == NOW + timedelta(hours=1)


async def test_snooze_tap_offers_choices_and_recurring_swaps_in_skip(db, make_user):
    user_id, phone = await make_user()
    _, once = await make_nudge(db, user_id, "one", due=at(hours=-1), fired=True)
    _, repeating = await make_nudge(db, user_id, "two", due=at(hours=-1), fired=True, recurrence=WEEKLY)
    assert [b.title for b in (await tap(user_id, phone, payloads.encode("snz", str(once)))).buttons][-1] == "Pick a time"
    assert [b.title for b in (await tap(user_id, phone, payloads.encode("snz", str(repeating)))).buttons][-1] == "Skip this one"


async def test_typed_snooze_uses_the_users_words_and_the_focus_from_ask_wi(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=-1), fired=True)
    await tap(user_id, phone, payloads.encode("ask", str(occ)))               # sets the focus
    reply = await run(user_id, phone, "snooze", "snooze it two hours", when_text="2 hours")
    assert reply.status == S.COMPLETED
    assert (await get_occurrence_row(db, occ)).next_fire_at == NOW + timedelta(hours=2)


async def test_a_snooze_preset_is_honoured_even_inside_quiet_hours(db, make_user):
    """Tapping "In 1 hour" at 10:30 PM means 11:30 PM - a snooze is the user's
    own instruction, so quiet hours never move it."""
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=-1), fired=True)
    late = datetime(2026, 10, 30, 5, 30, tzinfo=timezone.utc)               # Thu 10:30 PM Pacific
    reply = await service.handle_tap(user_id, phone, payloads.encode("snzto", str(occ), "1h"), "wamid.q", now=late)
    row = await get_occurrence_row(db, occ)
    assert "quiet hours" not in reply.text
    assert row.next_fire_at == late + timedelta(hours=1)


async def test_a_typed_snooze_inside_quiet_hours_is_honoured_too(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=-1), fired=True)
    await run(user_id, phone, "snooze", "snooze it an hour", when_text="1 hour")
    assert (await get_occurrence_row(db, occ)).next_fire_at == NOW + timedelta(hours=1)


async def test_an_explicit_typed_late_time_is_not_moved(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=-1), fired=True)
    await run(user_id, phone, "snooze", "snooze until 11pm", target_text="", when_text="today at 11pm")
    assert (await get_occurrence_row(db, occ)).next_fire_at == datetime(2026, 10, 30, 6, 0, tzinfo=timezone.utc)


async def test_snoozing_is_capped_after_five_refires(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=-1), fired=True)
    await set_occurrence(db, occ, fire_count=6)                              # initial + 5 refires
    reply = await tap(user_id, phone, payloads.encode("snzto", str(occ), "1h"))
    assert reply.status == S.CONFLICT and "5 extra times" in reply.text
    assert (await get_occurrence_row(db, occ)).state == "OPEN"


# ----------------------------------------------------------------- recurring

async def test_done_on_a_recurring_reminder_closes_only_that_occurrence(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "weekly report", due=at(hours=-1), fired=True, recurrence=WEEKLY)
    reply = await tap(user_id, phone, payloads.encode("done", str(occ)))
    rows = await occurrences(db, user_id)
    assert [o.state for o, _ in rows] == ["DONE", "SCHEDULED"]
    assert "Next:" in reply.text
    assert rows[1][0].due_at > NOW and rows[1][0].due_local.weekday() == 4


async def test_skip_closes_one_occurrence_and_the_series_continues(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "weekly report", due=at(hours=-1), fired=True, recurrence=WEEKLY)
    reply = await tap(user_id, phone, payloads.encode("skip", str(occ)))
    rows = await occurrences(db, user_id)
    assert [(o.state, o.closed_reason) for o, _ in rows] == [("CANCELLED", "skipped"), ("SCHEDULED", None)]
    assert reply.text.startswith("Skipped this one")


async def test_skip_on_a_one_time_reminder_is_refused(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=-1), fired=True)
    reply = await tap(user_id, phone, payloads.encode("skip", str(occ)))
    assert reply.status == S.CONFLICT and (await get_occurrence_row(db, occ)).state == "OPEN"


async def test_closing_a_series_early_never_bursts_stale_reminders(db, make_user):
    user_id, phone = await make_user()
    daily = {"freq": "daily", "interval": 1}
    _, occ = await make_nudge(db, user_id, "stretch", due=at(hours=-24 * 20), fired=True, recurrence=daily)
    await tap(user_id, phone, payloads.encode("done", str(occ)))
    rows = await occurrences(db, user_id)
    future = [o for o, _ in rows if o.state == "SCHEDULED"]
    assert len(future) == 1 and future[0].due_at > NOW and future[0].due_at < NOW + timedelta(days=2)


# -------------------------------------------------------------------- cancel

async def test_cancel_asks_first_then_cancels_on_yes(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom")
    ask = await run(user_id, phone, "cancel", "cancel the Mom reminder", target_text="Mom")
    assert ask.status == S.NEEDS_CONFIRMATION and [b.title for b in ask.buttons] == ["Yes, cancel", "Keep it"]
    assert (await get_occurrence_row(db, occ)).state == "SCHEDULED"
    done = await tap(user_id, phone, ask.buttons[0].id)
    assert done.status == S.COMPLETED and (await get_occurrence_row(db, occ)).state == "CANCELLED"


async def test_declining_a_cancel_keeps_the_reminder(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom")
    ask = await run(user_id, phone, "cancel", "x", target_text="Mom")
    await tap(user_id, phone, ask.buttons[1].id)
    assert (await get_occurrence_row(db, occ)).state == "SCHEDULED"


async def test_cancel_n_after_a_list_cancels_that_numbered_item(db, make_user):
    user_id, phone = await make_user()
    _, a = await make_nudge(db, user_id, "first", due=at(hours=1))
    _, b = await make_nudge(db, user_id, "second", due=at(hours=2))
    await run(user_id, phone, "list")
    ask = await run(user_id, phone, "cancel", "cancel 2", target_text="2")
    await tap(user_id, phone, ask.buttons[0].id)
    assert (await get_occurrence_row(db, a)).state == "SCHEDULED"
    assert (await get_occurrence_row(db, b)).state == "CANCELLED"


async def test_with_one_reminder_listed_a_bare_cancel_means_that_one_not_a_hidden_old_one(db, make_user):
    user_id, phone = await make_user()
    _, old = await make_nudge(db, user_id, "old fired one", due=at(hours=-30), fired=True)
    _, shown = await make_nudge(db, user_id, "the listed one", due=at(hours=5))
    listing = await run(user_id, phone, "list")
    assert "old fired one" not in listing.text and 'Reply "done", "cancel" or "move to 5pm".' in listing.text
    ask = await run(user_id, phone, "cancel", "cancel")
    await tap(user_id, phone, ask.buttons[0].id)
    assert (await get_occurrence_row(db, shown)).state == "CANCELLED"
    assert (await get_occurrence_row(db, old)).state == "OPEN"


async def test_a_stale_numbered_list_relists_instead_of_acting(db, make_user):
    user_id, phone = await make_user()
    await make_nudge(db, user_id, "first", due=at(hours=1))
    _, b = await make_nudge(db, user_id, "second", due=at(hours=2))
    await run(user_id, phone, "list")
    await set_occurrence(db, b, version=99)                                   # changed since the list was shown
    reply = await run(user_id, phone, "cancel", "cancel 2", target_text="2")
    assert reply.status == S.CONFLICT and "list has changed" in reply.text and not reply.pending_action_id
    assert (await get_occurrence_row(db, b)).state == "SCHEDULED"


async def test_a_number_with_no_list_asks_instead_of_guessing(db, make_user):
    user_id, phone = await make_user()
    await make_nudge(db, user_id, "first")
    reply = await run(user_id, phone, "cancel", "cancel 3", target_text="3")
    assert reply.status == S.NEEDS_CLARIFICATION and "current list" in reply.text


async def test_cancelling_a_recurring_reminder_asks_this_one_or_all_future(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "weekly report", recurrence=WEEKLY)
    ask = await run(user_id, phone, "cancel", "x", target_text="weekly report")
    assert [b.title for b in ask.buttons] == ["This one", "All future", "Keep it"]
    await tap(user_id, phone, ask.buttons[0].id)                              # this one
    rows = await occurrences(db, user_id)
    assert sorted(o.state for o, _ in rows) == ["CANCELLED", "SCHEDULED"]


async def test_cancelling_all_future_ends_the_series_and_undo_restores_it(db, make_user):
    user_id, phone = await make_user()
    nudge_id, occ = await make_nudge(db, user_id, "weekly report", recurrence=WEEKLY)
    ask = await run(user_id, phone, "cancel", "x", target_text="weekly report")
    done = await tap(user_id, phone, ask.buttons[1].id)                       # all future
    async with db.session() as session:
        assert (await session.get(Nudge, nudge_id)).state == "ENDED"
    assert (await get_occurrence_row(db, occ)).state == "CANCELLED"
    undo_button = done.buttons[0]
    assert undo_button.title == "Undo"
    restored = await tap(user_id, phone, undo_button.id)
    assert restored.status == S.COMPLETED
    async with db.session() as session:
        assert (await session.get(Nudge, nudge_id)).state == "ACTIVE"
    assert (await get_occurrence_row(db, occ)).state == "SCHEDULED"


async def test_cancel_all_asks_with_a_count(db, make_user):
    user_id, phone = await make_user()
    for title in ("a", "b", "c"):
        await make_nudge(db, user_id, title, due=at(hours=len(title) + ord(title)))
    ask = await run(user_id, phone, "cancel", "cancel everything", target_text="all", scope="all")
    assert "Cancel all 3" in ask.text
    await tap(user_id, phone, ask.buttons[0].id)
    assert all(o.state == "CANCELLED" for o, _ in await occurrences(db, user_id))


async def test_a_cancel_confirmation_for_a_changed_reminder_is_a_conflict(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom")
    ask = await run(user_id, phone, "cancel", "x", target_text="Mom")
    await set_occurrence(db, occ, version=50)
    reply = await tap(user_id, phone, ask.buttons[0].id)
    assert reply.status == S.CONFLICT and (await get_occurrence_row(db, occ)).state == "SCHEDULED"


# -------------------------------------------------------------------- modify

async def test_modify_moves_a_one_time_reminder(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom")
    reply = await run(user_id, phone, "modify", "move it to 5pm tomorrow", target_text="Mom", when_text="tomorrow at 5pm")
    assert reply.status == S.COMPLETED and "5:00 PM PDT" in reply.text
    row = await get_occurrence_row(db, occ)
    assert row.due_at == datetime(2026, 10, 31, 0, 0, tzinfo=timezone.utc) and row.next_fire_at == row.due_at


async def test_modify_on_a_recurring_reminder_asks_the_scope(db, make_user):
    user_id, phone = await make_user()
    nudge_id, occ = await make_nudge(db, user_id, "weekly report", recurrence=WEEKLY)
    ask = await run(user_id, phone, "modify", "x", target_text="weekly report", when_text="friday at 3pm")
    assert [b.title for b in ask.buttons] == ["This one", "All future", "Never mind"]
    reply = await tap(user_id, phone, ask.buttons[1].id)                      # all future
    assert reply.status == S.COMPLETED and "all future" in reply.text
    async with db.session() as session:
        assert (await session.get(Nudge, nudge_id)).series_version == 2


async def test_modify_can_retitle(db, make_user):
    user_id, phone = await make_user()
    nudge_id, _ = await make_nudge(db, user_id, "call Mom")
    await run(user_id, phone, "modify", "x", target_text="Mom", title="call Mum")
    async with db.session() as session:
        assert (await session.get(Nudge, nudge_id)).title == "call Mum"


async def test_modify_with_nothing_to_change_asks(db, make_user):
    user_id, phone = await make_user()
    await make_nudge(db, user_id, "call Mom")
    assert (await run(user_id, phone, "modify", "x", target_text="Mom")).status == S.NEEDS_CLARIFICATION


# ---------------------------------------------------------------------- undo

async def test_undo_after_the_fire_time_reopens_without_replaying(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=-2), fired=True)
    await tap(user_id, phone, payloads.encode("done", str(occ)))
    reply = await run(user_id, phone, "undo")
    row = await get_occurrence_row(db, occ)
    assert row.state == "OPEN" and row.next_fire_at is None                  # nothing queued -> no replay
    assert "won't re-send" in reply.text


async def test_undo_before_the_fire_time_reschedules_the_original_notification(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=3))
    await tap(user_id, phone, payloads.encode("done", str(occ)))             # done early
    await tap(user_id, phone, payloads.encode("undo", str(occ)))
    row = await get_occurrence_row(db, occ)
    assert row.state == "SCHEDULED" and row.next_fire_at == row.due_at


async def test_undo_after_24h_is_a_reopen(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "pay rent", due=at(hours=-100), fired=True)
    await tap(user_id, phone, payloads.encode("done", str(occ)))
    later = NOW + timedelta(hours=30)
    nothing = await service.handle_command(ctx(user_id, phone, "wamid.late1", now=later), cmd("undo", "undo"))
    assert nothing.status == S.NOT_FOUND
    reopened = await service.handle_command(
        ctx(user_id, phone, "wamid.late2", now=later), cmd("undo", "reopen pay rent", target_text="pay rent"))
    assert reopened.status == S.COMPLETED and (await get_occurrence_row(db, occ)).state == "OPEN"


# ------------------------------------------------------------------ settings

async def test_stop_messaging_me_opts_out_without_deleting_anything(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id)
    reply = await run(user_id, phone, "settings", "stop messaging me")
    assert "won't message you" in reply.text
    async with db.session() as session:
        assert (await session.get(NudgePreference, user_id)).opted_out_at is not None
    assert (await get_occurrence_row(db, occ)).state == "SCHEDULED"


@pytest.mark.parametrize("phrase", ["turn off reminders", "turn reminders off", "stop reminders", "no more reminders"])
async def test_opt_out_phrasings(db, make_user, phrase):
    user_id, phone = await make_user()
    await run(user_id, phone, "settings", phrase)
    async with db.session() as session:
        assert (await session.get(NudgePreference, user_id)).opted_out_at is not None


async def test_turning_reminders_back_on(db, make_user):
    user_id, phone = await make_user()
    await run(user_id, phone, "settings", "stop messaging me")
    await run(user_id, phone, "settings", "turn reminders back on")
    async with db.session() as session:
        assert (await session.get(NudgePreference, user_id)).opted_out_at is None


async def test_privacy_mode_and_timezone_changes(db, make_user):
    user_id, phone = await make_user()
    await run(user_id, phone, "settings", "hide my reminder text on the lock screen")
    await run(user_id, phone, "settings", "change my time zone to London")
    async with db.session() as session:
        prefs = await session.get(NudgePreference, user_id)
    assert prefs.privacy_mode == "private" and prefs.timezone == "Europe/London"


# ------------------------------------------------- confirmation arbitration

async def _pending_email(db, user_id, minutes_until_expiry=30):
    async with db.session() as session:
        session.add(PendingAgentAction(
            user_id=user_id, kind="send_email", payload={"to": "a@b.c", "subject": "hi"},
            status=PendingActionStatus.PENDING, expires_at=NOW + timedelta(minutes=minutes_until_expiry)))


async def test_a_typed_yes_with_an_email_draft_and_a_nudge_question_asks_which(db, make_user):
    user_id, phone = await make_user()
    await make_nudge(db, user_id, "call Mom")
    await run(user_id, phone, "cancel", "x", target_text="Mom")
    await _pending_email(db, user_id)
    reply = await run(user_id, phone, "confirm", "yes")
    assert reply.status == S.NEEDS_CLARIFICATION and "more than one thing" in reply.text
    async with db.session() as session:
        assert (await session.execute(select(NudgeOccurrence.state))).scalar_one() == "SCHEDULED"


async def test_a_typed_yes_resolves_the_only_pending_nudge_question(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom")
    await run(user_id, phone, "cancel", "x", target_text="Mom")
    reply = await run(user_id, phone, "confirm", "yes")
    assert reply.status == S.COMPLETED and (await get_occurrence_row(db, occ)).state == "CANCELLED"


async def test_a_typed_no_declines_it(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom")
    await run(user_id, phone, "cancel", "x", target_text="Mom")
    await run(user_id, phone, "decline", "no")
    assert (await get_occurrence_row(db, occ)).state == "SCHEDULED"


async def test_an_expired_email_draft_does_not_block_a_nudge_confirmation(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom")
    await _pending_email(db, user_id, minutes_until_expiry=-5)
    await run(user_id, phone, "cancel", "x", target_text="Mom")
    reply = await run(user_id, phone, "confirm", "yes")
    assert reply.status == S.COMPLETED and (await get_occurrence_row(db, occ)).state == "CANCELLED"


async def test_a_typed_yes_when_only_an_email_draft_is_pending_points_to_the_draft(db, make_user):
    user_id, phone = await make_user()
    await _pending_email(db, user_id)
    reply = await run(user_id, phone, "confirm", "yes")
    assert reply.status == S.NOT_FOUND and "email draft" in reply.text


async def test_nothing_pending_says_so(db, make_user):
    user_id, phone = await make_user()
    assert (await run(user_id, phone, "confirm", "yes")).status == S.NOT_FOUND


async def test_a_button_resolves_its_own_question_even_when_others_are_pending(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom")
    ask = await run(user_id, phone, "cancel", "x", target_text="Mom")
    await _pending_email(db, user_id)
    await tap(user_id, phone, ask.buttons[0].id)
    assert (await get_occurrence_row(db, occ)).state == "CANCELLED"


async def test_a_typed_yes_to_a_choice_question_asks_again_with_the_buttons(db, make_user):
    user_id, phone = await make_user()
    await make_nudge(db, user_id, "weekly report", recurrence=WEEKLY)
    await run(user_id, phone, "cancel", "x", target_text="weekly report")
    reply = await run(user_id, phone, "confirm", "yes")
    assert reply.status == S.NEEDS_CLARIFICATION and [b.title for b in reply.buttons] == ["This one", "All future", "Keep it"]


# ----------------------------------------------------------------- ownership

async def test_a_tap_on_another_users_reminder_is_refused(db, make_user):
    owner_id, _ = await make_user()
    intruder_id, intruder_phone = await make_user()
    _, occ = await make_nudge(db, owner_id, due=at(hours=-1), fired=True)
    reply = await tap(intruder_id, intruder_phone, payloads.encode("done", str(occ)))
    assert reply.status == S.NOT_FOUND and (await get_occurrence_row(db, occ)).state == "OPEN"


async def test_another_users_confirmation_payload_is_refused(db, make_user):
    owner_id, owner_phone = await make_user()
    intruder_id, intruder_phone = await make_user()
    _, occ = await make_nudge(db, owner_id, "call Mom")
    ask = await run(owner_id, owner_phone, "cancel", "x", target_text="Mom")
    reply = await tap(intruder_id, intruder_phone, ask.buttons[0].id)
    assert reply.status == S.NOT_FOUND and (await get_occurrence_row(db, occ)).state == "SCHEDULED"


async def test_garbage_payloads_are_refused(db, make_user):
    user_id, phone = await make_user()
    assert (await tap(user_id, phone, "nudge:done:not-a-uuid")).status == S.NOT_FOUND
    assert (await tap(user_id, phone, "social_yes:abc")).status == S.NOT_FOUND
    assert (await tap(user_id, phone, "nudge:done:" + str(uuid.uuid4()))).status == S.NOT_FOUND


# ------------------------------------------------------------ pause / resume

async def test_a_paused_reminder_never_fires_and_resumes_on_request(db, make_user):
    from wi_nudges import delivery
    from .conftest import FakeSender

    user_id, phone = await make_user()
    nudge_id, occ = await make_nudge(db, user_id, "gym", due=at(hours=1))
    reply = await run(user_id, phone, "pause", "pause the gym reminder", target_text="gym")
    assert reply.status == S.COMPLETED and "Paused \"gym\"" in reply.text
    row = await get_occurrence_row(db, occ)
    assert (row.state, row.next_fire_at) == ("PAUSED", None)
    async with db.session() as session:
        assert (await session.get(Nudge, nudge_id)).state == "PAUSED"

    sender = FakeSender()
    await delivery.run_once(sender, "w1", at(hours=2))                         # well past its due time
    assert sender.calls == [] and (await get_occurrence_row(db, occ)).state == "PAUSED"
    assert "Paused" in (await run(user_id, phone, "list")).text

    await run(user_id, phone, "resume", "resume gym", target_text="gym")       # due is still ahead
    # (NOW is 3 PM; the reminder is due 4 PM)
    row = await get_occurrence_row(db, occ)
    assert (row.state, row.next_fire_at) == ("SCHEDULED", row.due_at)
    async with db.session() as session:
        assert (await session.get(Nudge, nudge_id)).state == "ACTIVE"


async def test_resuming_a_reminder_that_came_due_while_paused_is_open_and_never_sent_late(db, make_user):
    from wi_nudges import delivery
    from .conftest import FakeSender

    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "gym", due=at(hours=-1))
    await run(user_id, phone, "pause", "x", target_text="gym")
    reply = await run(user_id, phone, "resume", "x", target_text="gym")
    assert "won't send it late" in reply.text
    assert (await get_occurrence_row(db, occ)).state == "OPEN"
    sender = FakeSender()
    await delivery.run_once(sender, "w1", at(hours=3))
    assert sender.calls == []


async def test_pausing_and_resuming_a_series_keeps_it_going(db, make_user):
    user_id, phone = await make_user()
    nudge_id, occ = await make_nudge(db, user_id, "weekly report", due=at(hours=-24 * 9), recurrence=WEEKLY)
    await run(user_id, phone, "pause", "x", target_text="weekly report")
    await run(user_id, phone, "resume", "x", target_text="weekly report")
    rows = await occurrences(db, user_id)
    assert [o.state for o, _ in rows] == ["OPEN", "SCHEDULED"]                 # past one open, next one queued
    assert rows[1][0].due_at > NOW


async def test_a_fired_reminder_has_nothing_to_pause(db, make_user):
    user_id, phone = await make_user()
    await make_nudge(db, user_id, "gym", due=at(hours=-1), fired=True)
    assert "Nothing to pause" in (await run(user_id, phone, "pause", "x", target_text="gym")).text


async def test_resume_with_nothing_paused_says_so(db, make_user):
    user_id, phone = await make_user()
    assert (await run(user_id, phone, "resume", "x")).status == S.NOT_FOUND


async def test_pause_all_and_resume_all(db, make_user):
    user_id, phone = await make_user()
    for title, hours in (("a", 1), ("b", 2), ("c", 3)):
        await make_nudge(db, user_id, title, due=at(hours=hours))
    await run(user_id, phone, "pause", "pause everything", target_text="all", scope="all")
    assert all(o.state == "PAUSED" for o, _ in await occurrences(db, user_id))
    await run(user_id, phone, "resume", "resume all", target_text="all", scope="all")
    assert all(o.state == "SCHEDULED" for o, _ in await occurrences(db, user_id))


# ---------------------------------------------------------------------- why

async def test_why_says_the_user_set_it(db, make_user):
    user_id, phone = await make_user()
    await make_nudge(db, user_id, "call Mom", due=at(hours=-1), fired=True)
    reply = await run(user_id, phone, "list", "why did you remind me about that?")
    assert reply.status == S.COMPLETED and 'You asked me to remind you about "call Mom"' in reply.text


# ------------------------------- a fresh request mislabelled confirm/decline

async def test_a_list_question_sent_as_confirm_still_lists(db, make_user):
    """Taps never enter the agent's history, so its last message can still be
    an answered reminder question - and "what reminders do I have" then
    arrives as confirm/decline. It must list, not say "nothing waiting"."""
    user_id, phone = await make_user()
    await make_nudge(db, user_id, "call Mom")
    for action in ("confirm", "decline"):
        reply = await run(user_id, phone, action, "what reminders do I have")
        assert reply.status == S.LISTED and "call Mom" in reply.text


async def test_a_list_question_never_answers_a_live_pending_question(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom")
    await run(user_id, phone, "cancel", "x", target_text="Mom")        # leaves a pending "really cancel?"
    reply = await run(user_id, phone, "confirm", "show my reminders")
    assert "call Mom" in reply.text
    assert (await get_occurrence_row(db, occ)).state == "SCHEDULED"    # NOT cancelled by a non-yes
    assert (await run(user_id, phone, "confirm", "yes")).status == S.COMPLETED   # the question is still live


async def test_a_non_answer_with_nothing_pending_gets_a_helpful_reply(db, make_user):
    user_id, phone = await make_user()
    reply = await run(user_id, phone, "decline", "snooze the dentist one")
    assert reply.status == S.NEEDS_CLARIFICATION and "what would you like to do" in reply.text


@pytest.mark.parametrize("text", ["yes", "No", "yeah!", "nope", "cancel it", "ok", "no thanks"])
async def test_a_real_yes_or_no_with_nothing_pending_still_says_nothing_waiting(db, make_user, text):
    user_id, phone = await make_user()
    reply = await run(user_id, phone, "confirm", text)
    assert reply.status == S.NOT_FOUND and "not waiting on an answer" in reply.text


# ------------------------------------------------------------ reply wording

async def test_done_and_snooze_replies_quote_the_title_and_read_naturally(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "payment", due=at(hours=-1), fired=True)
    snoozed = await service.handle_tap(user_id, phone, payloads.encode("snzto", str(occ), "1h"), "wamid.s1", now=NOW)
    assert snoozed.text == 'Snoozed "payment" until today at 4:00 PM.'
    done = await service.handle_tap(user_id, phone, payloads.encode("done", str(occ)), "wamid.d1", now=NOW)
    assert done.text == 'Marked "payment" as done.'
