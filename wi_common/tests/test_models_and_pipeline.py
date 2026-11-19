"""Small behaviours with no other home: the shared step pipeline
(wi_common/pipeline.py), User's time-zone/LinkedIn helpers,
NudgePreference's time zone (stored on the user row), and the schema
guard's revision read."""
from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest

from wi_common.db.models import NudgePreference, User
from wi_common.pipeline import Step, run_pipeline

# ------------------------------------------------------------------ pipeline


@dataclass
class Ctx:
    trail: list = field(default_factory=list)
    answer: str | None = None


class Record(Step[Ctx]):
    def __init__(self, label, answer=None):
        self.label, self.answer = label, answer

    async def run(self, ctx: Ctx) -> None:
        ctx.trail.append(self.label)
        if self.answer is not None:
            ctx.answer = self.answer


class LookUp(Step[Ctx]):
    async def run(self, ctx: Ctx) -> None:
        ctx.trail.append(self.name)


@pytest.mark.asyncio
async def test_steps_run_in_order_until_one_finishes_the_pipeline():
    ctx = await run_pipeline(
        [Record("a"), Record("b", answer="done"), Record("c")], Ctx(), lambda c: c.answer is not None,
    )
    assert ctx.trail == ["a", "b"] and ctx.answer == "done"


@pytest.mark.asyncio
async def test_an_already_finished_context_runs_no_steps():
    ctx = await run_pipeline([Record("a")], Ctx(answer="cached"), lambda c: c.answer is not None)
    assert ctx.trail == []


@pytest.mark.asyncio
async def test_every_step_runs_when_none_finishes_and_names_default_to_the_class():
    ctx = await run_pipeline([LookUp(), Record("x")], Ctx(), lambda c: False)
    assert ctx.trail == ["LookUp", "x"]


@pytest.mark.asyncio
async def test_an_empty_pipeline_returns_the_context():
    ctx = Ctx()
    assert await run_pipeline([], ctx, lambda c: False) is ctx


def test_a_step_must_implement_run():
    class Incomplete(Step[Ctx]):
        pass

    with pytest.raises(TypeError):
        Incomplete()


# ---------------------------------------------------------------- User model

def test_a_stronger_time_zone_source_wins_and_a_weaker_one_does_not():
    user = User(phone_number="+918307952536", invite_code="abcd1234")
    assert user.set_timezone("Asia/Kolkata", "phone") is True
    assert user.set_timezone("Europe/London", "calendar") is True
    assert (user.timezone, user.timezone_source) == ("Europe/London", "calendar")
    assert user.set_timezone("Asia/Kolkata", "phone") is False      # phone guess never overrides calendar
    assert user.timezone == "Europe/London"
    assert user.set_timezone("America/New_York", "user") is True   # the user's own choice always wins


def test_linkedin_is_set_as_a_whole():
    user = User(invite_code="abcd1234")
    assert user.has_linkedin is False
    user.set_linkedin("https://linkedin.com/in/ada", "email_signature", "Ada | linkedin.com/in/ada", {"headline": "Engineer"})
    assert user.has_linkedin is True
    assert (user.linkedin_url, user.linkedin_source, user.linkedin_raw_snippet, user.linkedin_profile) == (
        "https://linkedin.com/in/ada", "email_signature", "Ada | linkedin.com/in/ada", {"headline": "Engineer"},
    )


# ------------------------------------------------------- NudgePreference zone

def test_nudge_preference_time_zone_reads_and_writes_the_user_row():
    user = User(invite_code="abcd1234", timezone="Asia/Kolkata", timezone_source="phone")
    preference = NudgePreference(user=user)
    assert (preference.timezone, preference.timezone_source) == ("Asia/Kolkata", "phone")
    preference.timezone = "Europe/Paris"
    preference.timezone_source = "user"
    assert (user.timezone, user.timezone_source) == ("Europe/Paris", "user")


def test_nudge_preference_without_a_user_has_no_zone_and_ignores_writes():
    preference = NudgePreference()
    assert preference.timezone is None and preference.timezone_source is None
    preference.timezone = "Europe/Paris"
    preference.timezone_source = "user"
    assert preference.timezone is None and preference.user is None


# ------------------------------------------------------------- schema guard

class _Session:
    def __init__(self, *results):
        self.results = list(results)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, statement):
        value = self.results.pop(0)
        return SimpleNamespace(scalar=lambda: value)


@pytest.mark.asyncio
@pytest.mark.parametrize("results,expected", [
    ((False,), ""),                         # no alembic_version table yet
    ((True, "20261101_abc"), "20261101_abc"),
    ((True, None), ""),                     # table exists but is empty
])
async def test_database_revision(monkeypatch, results, expected):
    from wi_common.db import schema_guard

    monkeypatch.setattr(schema_guard.db_manager, "session", lambda: _Session(*results))
    assert await schema_guard.database_revision() == expected
