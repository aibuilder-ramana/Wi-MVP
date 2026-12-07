"""service.handle_command: create, idempotency, timezone and consent flows."""
import asyncio
import uuid
from datetime import UTC, datetime, timezone

import pytest
from sqlalchemy import func, select

from wi_common.db.models import IngestionDocument, Nudge, NudgePreference, SourceType, User
from wi_nudges import service
from wi_nudges.schemas import NudgeStatus

from .helpers import NOW, cmd, ctx, occurrences, only_occurrence

S = NudgeStatus


async def create(user_id, phone, title="call Mom", when="tomorrow at 3pm", msg="wamid.1", **kw):
    return await service.handle_command(
        ctx(user_id, phone, msg), cmd("create", f"remind me to {title} {when}", title=title, when_text=when, **kw))


async def test_remind_me_tomorrow_saves_and_states_the_exact_time(db, make_user):
    user_id, phone = await make_user()
    reply = await create(user_id, phone)
    assert reply.status == S.COMPLETED
    assert reply.text == "Reminder set - I'll remind you about \"call Mom\" tomorrow at 3:00 PM PDT."
    occurrence, nudge = await only_occurrence(db, user_id)
    assert occurrence.due_at == datetime(2026, 10, 30, 22, 0, tzinfo=UTC)
    assert occurrence.next_fire_at == occurrence.due_at
    assert occurrence.state == "SCHEDULED" and nudge.tz == "America/Los_Angeles"


async def test_a_failed_save_never_says_set_and_leaves_nothing_behind(db, make_user, monkeypatch):
    user_id, phone = await make_user()

    async def boom(*args, **kwargs):
        raise RuntimeError("db down")

    from wi_nudges import repository
    monkeypatch.setattr(repository, "create_occurrence", boom)
    with pytest.raises(RuntimeError):
        await create(user_id, phone)
    async with db.session() as session:
        assert (await session.execute(select(func.count()).select_from(Nudge))).scalar_one() == 0


async def test_the_same_inbound_message_twice_creates_one_reminder(db, make_user):
    user_id, phone = await make_user()
    first = await create(user_id, phone, msg="wamid.DUP")
    second = await create(user_id, phone, msg="wamid.DUP")          # webhook retry / restart
    assert second.text == first.text and second.nudge_id == first.nudge_id
    assert len(await occurrences(db, user_id)) == 1


async def test_concurrent_duplicates_race_to_one_reminder(db, make_user):
    user_id, phone = await make_user()
    replies = await asyncio.gather(*[create(user_id, phone, msg="wamid.RACE") for _ in range(5)])
    assert len({r.nudge_id for r in replies}) == 1
    assert len(await occurrences(db, user_id)) == 1


async def test_two_reminders_in_one_message_are_both_created(db, make_user):
    user_id, phone = await make_user()
    await create(user_id, phone, "call Mom", "tomorrow at 3pm", msg="wamid.TWO")
    await create(user_id, phone, "pay rent", "friday at 9am", msg="wamid.TWO")
    assert len(await occurrences(db, user_id)) == 2


async def test_unknown_timezone_asks_once_then_resumes_the_reminder(db, make_user):
    user_id, phone = await make_user(tz=None, opted_in=True)
    ask = await create(user_id, phone)
    assert ask.status == S.NEEDS_CLARIFICATION and "time zone" in ask.text
    assert await occurrences(db, user_id) == []

    done = await service.handle_command(
        ctx(user_id, phone, "wamid.2"), cmd("settings", "Pacific", when_text="Pacific"))
    assert done.status == S.COMPLETED
    assert done.text.startswith("Got it - using Pacific time.") and "call Mom" in done.text
    occurrence, nudge = await only_occurrence(db, user_id)
    assert nudge.tz == "America/Los_Angeles"
    async with db.session() as session:
        prefs = await session.get(NudgePreference, user_id)
    assert (prefs.timezone, prefs.timezone_source) == ("America/Los_Angeles", "user")
    async with db.session() as session:                     # the one stored zone, on the user row
        user = await session.get(User, user_id)
    assert (user.timezone, user.timezone_source) == ("America/Los_Angeles", "user")


async def test_a_brand_new_user_answers_only_the_timezone_question_then_the_reminder_is_set(db, make_user):
    """The thread that read wrongly in production: time zone, then a separate
    "can I message you? Yes/No", then finally "Set". Now: time zone, then set."""
    user_id, phone = await make_user(tz=None, opted_in=False)
    ask = await create(user_id, phone)
    assert ask.status == S.NEEDS_CLARIFICATION and "time zone" in ask.text
    done = await service.handle_command(
        ctx(user_id, phone, "wamid.2"), cmd("settings", "New York", when_text="New York"))
    assert done.status == S.COMPLETED and done.buttons == []
    assert done.text.startswith("Got it - using Eastern time.") and "Reminder set - I'll remind you about" in done.text
    assert "stop messaging me" in done.text
    assert len(await occurrences(db, user_id)) == 1


async def test_a_us_number_is_offered_its_main_zones_as_buttons_and_a_tap_sets_the_reminder(db, make_user):
    user_id, phone = await make_user(tz=None, opted_in=True)
    ask = await create(user_id, phone)
    assert ask.status == S.NEEDS_CLARIFICATION
    assert [b.title for b in ask.buttons] == ["Eastern", "Central", "Pacific"]
    # NOW is 2026-10-29 22:00 UTC: each zone shows its time now.
    assert "Eastern 6:00 PM, Central 5:00 PM, Pacific 3:00 PM - tap yours, or type your city." in ask.text
    done = await service.handle_tap(user_id, phone, ask.buttons[2].id, "wamid.tap", NOW)
    assert done.status == S.COMPLETED and done.text.startswith("Got it - using Pacific time.")
    _, nudge = await only_occurrence(db, user_id)
    assert nudge.tz == "America/Los_Angeles"
    async with db.session() as session:
        user = await session.get(User, user_id)
    assert (user.timezone, user.timezone_source) == ("America/Los_Angeles", "user")


async def test_a_typed_zone_picked_by_the_agent_answers_the_same_way(db, make_user):
    user_id, phone = await make_user(tz=None, opted_in=True)
    ask = await create(user_id, phone)
    done = await service.answer_pending(user_id, phone, "wamid.2", uuid.UUID(ask.pending_action_id), "2", NOW)
    assert done.text.startswith("Got it - using Central time.")
    _, nudge = await only_occurrence(db, user_id)
    assert nudge.tz == "America/Chicago"


async def test_an_answer_that_is_not_one_of_the_zones_asks_again_with_the_buttons(db, make_user):
    user_id, phone = await make_user(tz=None, opted_in=True)
    ask = await create(user_id, phone)
    again = await service.answer_pending(user_id, phone, "wamid.2", uuid.UUID(ask.pending_action_id), "7", NOW)
    assert again.status == S.NEEDS_CLARIFICATION and again.text == ask.text
    assert [b.title for b in again.buttons] == ["Eastern", "Central", "Pacific"]
    assert await occurrences(db, user_id) == []


async def test_a_number_from_an_unknown_country_gets_the_question_without_buttons(db, make_user):
    user_id, phone = await make_user(phone="+2125550100", tz=None, opted_in=True)
    ask = await create(user_id, phone)
    assert ask.status == S.NEEDS_CLARIFICATION and ask.buttons == []
    assert ask.text.startswith("What time zone are you in? (For example")


async def test_calendar_timezone_is_used_and_disclosed(db, make_user):
    user_id, phone = await make_user(tz=None, opted_in=True)
    async with db.session() as session:
        # calendar_timezone() reads IngestionDocument.doc_metadata, not a
        # calendar_events row (dropped 2026-10-31 - see
        # wi_consumers/wi_nudges/repository.py's calendar_timezone).
        for index in range(3):
            session.add(IngestionDocument(
                user_id=user_id, source_type=SourceType.CALENDAR_EVENT, source_id=uuid.uuid4(),
                content_hash=f"h{index}",
                doc_metadata={"timezone": "America/New_York"}))
    reply = await create(user_id, phone, when="tomorrow at 3pm")
    assert reply.status == S.COMPLETED
    assert "Eastern time from your calendar" in reply.text and "3:00 PM EDT" in reply.text
    async with db.session() as session:
        prefs = await session.get(NudgePreference, user_id)
    assert (prefs.timezone, prefs.timezone_source) == ("America/New_York", "calendar")


async def test_an_explicit_zone_in_the_request_applies_to_that_reminder_only(db, make_user):
    user_id, phone = await make_user()
    reply = await create(user_id, phone, when="tomorrow at 9am in london")
    assert reply.status == S.COMPLETED and "BST" in reply.text or "GMT" in reply.text
    _occurrence, nudge = await only_occurrence(db, user_id)
    assert nudge.tz == "Europe/London"
    async with db.session() as session:
        assert (await session.get(NudgePreference, user_id)).timezone == "America/Los_Angeles"


async def test_with_no_zone_a_single_zone_phone_country_is_used_and_said(db, make_user):
    """Same rule as the agent (user_attributes.resolve_timezone): no zone
    chosen and no calendar -> the phone country's one zone, said in the
    reply so a traveller can change it (decided 2026-12-06)."""
    user_id, phone = await make_user(phone="+442071234567", tz=None, opted_in=True)
    reply = await create(user_id, phone)
    assert reply.status == S.COMPLETED and "Using UK time - say \"change my time zone\"" in reply.text
    async with db.session() as session:
        user = await session.get(User, user_id)
    assert (user.timezone, user.timezone_source) == ("Europe/London", "phone")


async def test_a_phone_country_with_several_zones_is_still_asked(db, make_user):
    user_id, phone = await make_user(phone="+14155550123", tz=None, opted_in=True)
    reply = await create(user_id, phone)
    assert reply.status == S.NEEDS_CLARIFICATION and "time zone" in reply.text


async def test_asking_for_a_first_reminder_is_the_opt_in_so_it_is_set_at_once(db, make_user):
    user_id, phone = await make_user(opted_in=False)
    first = await create(user_id, phone)
    assert first.status == S.COMPLETED and first.text.startswith("Reminder set - I'll remind you about") and first.buttons == []
    assert "stop messaging me" in first.text                       # how to turn it off is said once
    async with db.session() as session:
        assert (await session.get(NudgePreference, user_id)).opted_in_at is not None
    assert len(await occurrences(db, user_id)) == 1
    second = await create(user_id, phone, title="pay rent", msg="wamid.in.2")
    assert second.status == S.COMPLETED and "stop messaging me" not in second.text


async def _turn_reminders_off(db, user_id):
    async with db.session() as session:
        prefs = await session.get(NudgePreference, user_id)
        prefs.opted_out_at = NOW


async def test_someone_who_turned_reminders_off_is_asked_before_a_new_one_is_set(db, make_user):
    user_id, phone = await make_user()
    await _turn_reminders_off(db, user_id)
    ask = await create(user_id, phone)
    assert ask.status == S.NEEDS_CONFIRMATION and [b.title for b in ask.buttons] == ["Yes, remind me", "No thanks"]
    assert await occurrences(db, user_id) == []
    done = await service.handle_tap(user_id, phone, ask.buttons[0].id, "wamid.tap1", now=NOW)
    assert done.status == S.COMPLETED and done.text.startswith("Reminder set - I'll remind you about")
    async with db.session() as session:
        prefs = await session.get(NudgePreference, user_id)
        assert prefs.opted_out_at is None and prefs.opted_in_at is not None
    assert len(await occurrences(db, user_id)) == 1


async def test_declining_after_turning_reminders_off_creates_nothing(db, make_user):
    user_id, phone = await make_user()
    await _turn_reminders_off(db, user_id)
    ask = await create(user_id, phone)
    reply = await service.handle_tap(user_id, phone, ask.buttons[1].id, "wamid.tap2", now=NOW)
    assert "won't set" in reply.text
    assert await occurrences(db, user_id) == []


@pytest.mark.parametrize("when,fragment", [
    ("whenever", "couldn't work out"),
    ("today at 2pm", "already passed"),
])
async def test_unusable_times_ask_instead_of_guessing(db, make_user, when, fragment):
    user_id, phone = await make_user()
    reply = await create(user_id, phone, when=when)
    assert reply.status == S.NEEDS_CLARIFICATION and fragment in reply.text
    assert await occurrences(db, user_id) == []


async def test_midnight_to_4am_with_no_day_offers_two_dates(db, make_user):
    user_id, phone = await make_user()
    ask = await create(user_id, phone, when="at 1am")
    assert ask.status == S.NEEDS_CLARIFICATION and len(ask.buttons) == 2
    chosen = await service.handle_tap(user_id, phone, ask.buttons[1].id, "wamid.tap3", now=NOW)
    assert chosen.status == S.COMPLETED
    occurrence, _ = await only_occurrence(db, user_id)
    assert occurrence.due_local == datetime(2026, 10, 31, 1, 0)


async def test_the_31st_asks_about_short_months_then_creates_the_series(db, make_user):
    user_id, phone = await make_user()
    ask = await create(user_id, phone, "pay the card", "every month on the 31st")
    assert ask.status == S.NEEDS_CLARIFICATION and [b.title for b in ask.buttons] == ["Last day", "Skip them"]
    done = await service.handle_tap(user_id, phone, ask.buttons[0].id, "wamid.tap4", now=NOW)
    assert done.status == S.COMPLETED and "every month on the 31st (last day in shorter months)" in done.text
    _, nudge = await only_occurrence(db, user_id)
    assert nudge.recurrence["month_end"] == "last_day"


async def test_recurring_creation_states_the_cadence_and_end(db, make_user):
    user_id, phone = await make_user()
    reply = await create(user_id, phone, "send the report", "every friday at 5pm until dec 31")
    assert "every Friday" in reply.text and "starting tomorrow at 5:00 PM PDT" in reply.text
    assert "ends Thu Dec 31" in reply.text


async def test_a_reading_the_model_was_unsure_of_is_confirmed_before_anything_is_created(db, make_user):
    user_id, phone = await make_user()
    ask = await service.handle_command(
        ctx(user_id, phone, "wamid.llm"), cmd("create", "x", title="dentist", when_text="the thursday after next"))
    assert ask.status == S.NEEDS_CONFIRMATION and "Thu Nov 5 at 9:00 AM PST" in ask.text   # wi_nudges/testing.py: not sure
    assert await occurrences(db, user_id) == []
    done = await service.handle_tap(user_id, phone, ask.buttons[0].id, "wamid.llm.tap", now=NOW)
    assert done.status == S.COMPLETED
    occurrence, _ = await only_occurrence(db, user_id)
    assert occurrence.due_local == datetime(2026, 11, 5, 9, 0)


async def test_a_missing_title_asks_what_to_remind(db, make_user):
    user_id, phone = await make_user()
    reply = await service.handle_command(ctx(user_id, phone), cmd("create", "remind me", when_text="tomorrow"))
    assert reply.status == S.NEEDS_CLARIFICATION and "What should I remind you about" in reply.text


# --- create_reminder_at: a reminder at a time Wi already knows (a booked call) -----

async def test_a_reminder_at_an_exact_time_needs_no_questions(db, make_user):
    user_id, _ = await make_user(tz="Asia/Kolkata")
    due = datetime(2026, 10, 30, 10, 15, tzinfo=UTC)
    assert await service.create_reminder_at(user_id, "Call with Priya Raman", due, "Asia/Kolkata", "expert_booking", NOW)
    occurrence, nudge = await only_occurrence(db, user_id)
    assert occurrence.due_at == due and occurrence.due_local == datetime(2026, 10, 30, 15, 45)
    assert occurrence.state == "SCHEDULED" and occurrence.next_fire_at == due
    assert nudge.title == "Call with Priya Raman" and nudge.kind == "event" and nudge.source == "expert_booking"


async def test_booking_is_the_opt_in(db, make_user):
    user_id, _ = await make_user(opted_in=False)
    assert await service.create_reminder_at(user_id, "Call", NOW.replace(hour=23), "UTC", "expert_booking", NOW)
    async with db.session() as session:
        assert (await session.get(NudgePreference, user_id)).opted_in_at == NOW


async def test_no_reminder_for_someone_who_turned_reminders_off_or_a_past_time(db, make_user):
    user_id, _ = await make_user()
    async with db.session() as session:
        (await session.get(NudgePreference, user_id)).opted_out_at = NOW
    assert not await service.create_reminder_at(user_id, "Call", NOW.replace(hour=23), "UTC", "expert_booking", NOW)
    other, _ = await make_user()
    assert not await service.create_reminder_at(other, "Call", NOW, "UTC", "expert_booking", NOW)
    assert await occurrences(db, user_id) == [] and await occurrences(db, other) == []
