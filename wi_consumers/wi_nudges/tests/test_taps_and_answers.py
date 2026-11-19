"""Button taps and typed answers the other suites don't reach: the snooze
choices (pick / tomorrow 9am / unknown), a malformed confirmation id,
typed yes/no on create questions (which day, month end, opt-in, a model
reading), and the scope question on a recurring move."""
import uuid
from datetime import UTC, datetime

import pytest

from wi_nudges import payloads, service
from wi_nudges.schemas import NudgeStatus

from .helpers import NOW, at, cmd, ctx, get_occurrence_row, make_nudge, occurrences, only_occurrence

pytestmark = pytest.mark.asyncio
S = NudgeStatus
WEEKLY = {"freq": "weekly", "interval": 1, "byday": [4]}


async def run(user_id, phone, action, request="", llm=None, **kw):
    return await service.handle_command(
        ctx(user_id, phone, f"wamid.{uuid.uuid4().hex[:8]}"), cmd(action, request or action, **kw), llm)


async def tap(user_id, phone, payload):
    return await service.handle_tap(user_id, phone, payload, f"wamid.{uuid.uuid4().hex[:8]}", now=NOW)


async def create(user_id, phone, title, when, llm=None):
    return await run(user_id, phone, "create", f"remind me to {title} {when}", llm, title=title, when_text=when)


# ------------------------------------------------------------------- taps

async def test_snooze_to_tomorrow_9am_uses_the_reminders_own_zone(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "water plants", due=at(hours=-1), fired=True)
    reply = await tap(user_id, phone, payloads.encode("snzto", str(occ), "tm9"))
    assert reply.status == S.COMPLETED and reply.text.startswith('Snoozed "water plants" until tomorrow at 9:00 AM')
    row = await get_occurrence_row(db, occ)
    assert row.state == "SNOOZED" and row.next_fire_at == datetime(2026, 10, 30, 16, 0, tzinfo=UTC)   # 9am PDT


async def test_snooze_pick_asks_for_a_time_and_changes_nothing(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "water plants", due=at(hours=-1), fired=True)
    reply = await tap(user_id, phone, payloads.encode("snzto", str(occ), "pick"))
    assert reply.status == S.NEEDS_CLARIFICATION and "What time?" in reply.text
    assert (await get_occurrence_row(db, occ)).state == "OPEN"
    # ...and the follow-up "in 2 hours" lands on the reminder the tap focused.
    moved = await run(user_id, phone, "snooze", "in 2 hours", when_text="in 2 hours")
    assert moved.status == S.COMPLETED
    assert (await get_occurrence_row(db, occ)).next_fire_at == at(hours=2)


async def test_an_unknown_snooze_option_is_refused(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, due=at(hours=-1), fired=True)
    reply = await tap(user_id, phone, payloads.encode("snzto", str(occ), "3d"))
    assert reply.status == S.NOT_FOUND and (await get_occurrence_row(db, occ)).state == "OPEN"


async def test_a_snooze_tap_on_a_finished_reminder_says_nothing_to_snooze(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "water plants", due=at(hours=-1), fired=True)
    await tap(user_id, phone, payloads.encode("done", str(occ)))
    reply = await tap(user_id, phone, payloads.encode("snzto", str(occ), "1h"))
    assert reply.status == S.CONFLICT and "nothing to snooze" in reply.text
    assert (await get_occurrence_row(db, occ)).state == "DONE"


async def test_a_confirmation_tap_with_a_malformed_id_is_refused(db, make_user):
    user_id, phone = await make_user()
    reply = await tap(user_id, phone, "nudge:cf:not-a-uuid:y")
    assert reply.status == S.NOT_FOUND and "no longer valid" in reply.text


async def test_ask_opens_a_conversation_about_that_reminder(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "renew passport", due=at(hours=-1), fired=True)
    reply = await tap(user_id, phone, payloads.encode("ask", str(occ)))
    assert reply.status == S.COMPLETED and '"renew passport"' in reply.text
    done = await run(user_id, phone, "complete", "done")           # "done" now means this one
    assert done.status == S.COMPLETED and (await get_occurrence_row(db, occ)).state == "DONE"


# --------------------------------------------------- typed answers to create

async def test_a_typed_yes_to_the_month_end_question_asks_again_with_its_buttons(db, make_user):
    user_id, phone = await make_user()
    await create(user_id, phone, "pay the card", "every month on the 31st")
    again = await run(user_id, phone, "confirm", "yes")
    assert again.status == S.NEEDS_CLARIFICATION and [b.title for b in again.buttons] == ["Last day", "Skip them"]
    assert await occurrences(db, user_id) == []


async def test_a_typed_no_to_the_month_end_question_skips_short_months(db, make_user):
    user_id, phone = await make_user()
    await create(user_id, phone, "pay the card", "every month on the 31st")
    done = await run(user_id, phone, "decline", "no")
    assert done.status == S.COMPLETED
    _, nudge = await only_occurrence(db, user_id)
    assert nudge.recurrence["month_end"] == "skip"


async def test_a_typed_yes_to_which_day_asks_again_and_a_typed_no_is_not_an_answer(db, make_user):
    user_id, phone = await make_user()
    ask = await create(user_id, phone, "take meds", "at 1am")
    assert len(ask.buttons) == 2
    again = await run(user_id, phone, "confirm", "yes")
    assert again.status == S.NEEDS_CLARIFICATION and [b.title for b in again.buttons] == [b.title for b in ask.buttons]
    still = await run(user_id, phone, "decline", "no")
    assert still.status == S.NEEDS_CLARIFICATION and len(still.buttons) == 2
    assert await occurrences(db, user_id) == []


async def test_declining_a_model_read_time_creates_nothing(db, make_user):
    user_id, phone = await make_user()

    async def llm(system, user):
        return '{"local": "2026-11-05T10:30", "recurrence": null, "ends_on": null}'

    ask = await create(user_id, phone, "dentist", "the thursday after next", llm)
    assert ask.status == S.NEEDS_CONFIRMATION
    reply = await run(user_id, phone, "decline", "no")
    assert reply.status == S.COMPLETED and "tell me the time again" in reply.text
    assert await occurrences(db, user_id) == []


async def opted_out(db, make_user):
    from wi_common.db.models import NudgePreference

    user_id, phone = await make_user()
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).opted_out_at = NOW
    return user_id, phone


async def test_someone_who_turned_reminders_off_can_turn_them_back_on_by_typing_yes(db, make_user):
    from wi_common.db.models import NudgePreference

    user_id, phone = await opted_out(db, make_user)
    ask = await create(user_id, phone, "call Mom", "tomorrow at 3pm")
    assert ask.status == S.NEEDS_CONFIRMATION and [b.title for b in ask.buttons] == ["Yes, remind me", "No thanks"]
    done = await run(user_id, phone, "confirm", "yes")
    assert done.status == S.COMPLETED
    await only_occurrence(db, user_id)
    async with db.session() as session:
        prefs = await session.get(NudgePreference, user_id)
        assert prefs.opted_out_at is None and prefs.opted_in_at == NOW


async def test_declining_to_turn_reminders_back_on_creates_nothing(db, make_user):
    user_id, phone = await opted_out(db, make_user)
    await create(user_id, phone, "call Mom", "tomorrow at 3pm")
    reply = await run(user_id, phone, "decline", "no")
    assert reply.status == S.COMPLETED and "won't set that reminder" in reply.text
    assert await occurrences(db, user_id) == []


# ------------------------------------------------- modify scope on a series

async def test_a_typed_yes_to_move_this_or_all_future_asks_again_then_no_leaves_it(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "weekly report", recurrence=WEEKLY)
    before = await get_occurrence_row(db, occ)
    ask = await run(user_id, phone, "modify", "move it to 5pm", target_text="weekly report", when_text="5pm")
    assert [b.title for b in ask.buttons] == ["This one", "All future", "Never mind"]
    again = await run(user_id, phone, "confirm", "yes")
    assert again.status == S.NEEDS_CLARIFICATION and [b.title for b in again.buttons] == ["This one", "All future", "Never mind"]
    kept = await run(user_id, phone, "decline", "no")
    assert kept.status == S.COMPLETED and "leave it as it is" in kept.text
    assert (await get_occurrence_row(db, occ)).due_at == before.due_at


async def test_a_move_this_or_all_future_answer_after_the_reminder_changed_is_a_conflict(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "weekly report", recurrence=WEEKLY)
    ask = await run(user_id, phone, "modify", "move it to 5pm", target_text="weekly report", when_text="5pm")
    await tap(user_id, phone, payloads.encode("snzto", str(occ), "1h"))          # changes its version
    reply = await tap(user_id, phone, ask.buttons[0].id)
    assert reply.status == S.CONFLICT and "changed since I asked" in reply.text
