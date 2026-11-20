"""A time phrase the grammar can't place goes to the model - for create,
snooze and move alike - instead of bouncing back to the user. A plain
duration is added to "now" by code and needs no confirmation; a date/time
the model read is still confirmed before a reminder is created."""
import uuid
from datetime import timedelta

import pytest

from wi_nudges import parser_fallback, service
from wi_nudges.schemas import NudgeStatus

from .helpers import NOW, at, cmd, ctx, get_occurrence_row, make_nudge, occurrences

TEST_USER = uuid.UUID("22222222-2222-2222-2222-222222222222")

S = NudgeStatus


def model(answer: str):
    calls = []

    async def llm(system, user, usage):
        calls.append(user)
        return answer

    llm.calls = calls
    return llm


async def command(user_id, phone, action, llm, **kw):
    return await service.handle_command(
        ctx(user_id, phone, f"wamid.{uuid.uuid4().hex[:8]}"), cmd(action, kw.pop("request", action), **kw), llm)


# ------------------------------------------------------------------ the parser

@pytest.mark.parametrize("phrase", ["another 5 mins", "today in another 5 mins", "today after 5 mins", "5 more minutes"])
async def test_a_duration_in_any_wording_is_added_to_now_by_code(phrase):
    llm = model('{"in_minutes": 5, "local": null, "recurrence": null, "ends_on": null}')
    resolved = await parser_fallback.parse(phrase, NOW, "America/Los_Angeles", llm, user_id=TEST_USER)
    assert resolved.due_utc == NOW + timedelta(minutes=5)           # code's clock, not the model's
    assert resolved.confirm is False and resolved.explicit_time is True


@pytest.mark.parametrize("minutes", [0, -5, 10_081, "soon", True])
async def test_an_implausible_duration_is_not_trusted(minutes):
    llm = model('{"in_minutes": %s, "local": null}' % (str(minutes).lower() if minutes is not True else "true"))
    assert await parser_fallback.parse("x", NOW, "America/Los_Angeles", llm, user_id=TEST_USER) is None


async def test_a_model_read_date_still_needs_confirmation():
    llm = model('{"in_minutes": null, "local": "2026-11-05T10:30", "recurrence": null, "ends_on": null}')
    resolved = await parser_fallback.parse("the thursday after next", NOW, "America/Los_Angeles", llm, user_id=TEST_USER)
    assert resolved.confirm is True


# ---------------------------------------------------------------------- snooze

async def test_snooze_another_5_mins_is_read_by_the_model_and_applied(db, make_user):
    """The production failure: three rephrasings, each answered with 'I couldn't work out when you mean'."""
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "turn TV off", due=at(hours=-1), fired=True)
    llm = model('{"in_minutes": 5, "local": null}')
    reply = await command(user_id, phone, "snooze", llm, when_text="another 5 mins")
    assert reply.status == S.COMPLETED and reply.text.startswith('Snoozed "turn TV off" until today at 3:05 PM')
    assert (await get_occurrence_row(db, occ)).next_fire_at == NOW + timedelta(minutes=5)
    assert len(llm.calls) == 1


async def test_the_grammar_still_wins_when_it_understands_so_the_model_is_not_called(db, make_user):
    user_id, phone = await make_user()
    await make_nudge(db, user_id, "turn TV off", due=at(hours=-1), fired=True)
    llm = model('{"in_minutes": 99}')
    reply = await command(user_id, phone, "snooze", llm, when_text="in 5 mins")
    assert reply.status == S.COMPLETED and llm.calls == []


async def test_a_snooze_the_model_cannot_read_gets_a_helpful_example(db, make_user):
    user_id, phone = await make_user()
    await make_nudge(db, user_id, "turn TV off", due=at(hours=-1), fired=True)
    reply = await command(user_id, phone, "snooze", model('{"local": null, "in_minutes": null}'), when_text="whenever")
    assert reply.status == S.NEEDS_CLARIFICATION and '"in 5 minutes"' in reply.text


async def test_snooze_without_a_model_behaves_as_before(db, make_user):
    user_id, phone = await make_user()
    await make_nudge(db, user_id, "turn TV off", due=at(hours=-1), fired=True)
    reply = await service.handle_command(ctx(user_id, phone, "wamid.n"), cmd("snooze", "x", when_text="another 5 mins"))
    assert reply.status == S.NEEDS_CLARIFICATION and "couldn't work out" in reply.text


# ------------------------------------------------------------------------ move

async def test_moving_a_reminder_with_a_loose_phrase_uses_the_model(db, make_user):
    user_id, phone = await make_user()
    _, occ = await make_nudge(db, user_id, "call Mom", due=at(hours=3))
    llm = model('{"in_minutes": 90, "local": null}')
    reply = await command(user_id, phone, "modify", llm, when_text="make it 90 mins from now", target_text="Mom")
    assert reply.status == S.COMPLETED
    assert (await get_occurrence_row(db, occ)).next_fire_at == NOW + timedelta(minutes=90)


# ----------------------------------------------------------------------- create

async def test_creating_with_a_duration_phrase_sets_it_at_once_without_a_question(db, make_user):
    user_id, phone = await make_user()
    llm = model('{"in_minutes": 5, "local": null}')
    reply = await command(user_id, phone, "create", llm, title="payment", when_text="another 5 mins",
                          request="remind me payment another 5 mins")
    assert reply.status == S.COMPLETED and reply.buttons == []
    assert 'about "payment" today at 3:05 PM PDT' in reply.text
    assert len(await occurrences(db, user_id)) == 1
