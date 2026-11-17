"""Nudges follows the user's shared time zone (users.preferences): a change
on the website or WhatsApp applies to the next reminder, and Nudges' own
answers are written back there."""
import uuid
from types import SimpleNamespace

from wi_common.db.models import NudgePreference, User
from wi_consumers.wi_nudges import repository as repo


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _Session:
    def __init__(self, user, prefs=None):
        self.user, self.prefs = user, prefs

    async def execute(self, statement):
        return _Result(self.user.preferences)

    async def get(self, model, key, **kwargs):
        return self.user if model is User else self.prefs


def _setup(user_prefs, tz=None, source=None):
    user = User(id=uuid.uuid4(), preferences=user_prefs)
    prefs = NudgePreference(user_id=user.id, timezone=tz, timezone_source=source)
    return _Session(user, prefs), user, prefs


async def test_a_change_on_the_website_reaches_reminders():
    session, user, prefs = _setup({"timezone": "Europe/London", "timezone_source": "user"}, "Asia/Kolkata", "asked")
    assert await repo.get_preferences(session, user.id) is prefs
    assert (prefs.timezone, prefs.timezone_source) == ("Europe/London", "asked")


async def test_the_calendar_and_phone_values_keep_their_weaker_sources():
    session, user, prefs = _setup({"timezone": "America/Chicago", "timezone_source": "calendar"})
    await repo.get_preferences(session, user.id)
    assert (prefs.timezone, prefs.timezone_source) == ("America/Chicago", "calendar")
    session, user, prefs = _setup({"timezone": "Asia/Kolkata", "timezone_source": "phone"})
    await repo.get_preferences(session, user.id)
    assert (prefs.timezone, prefs.timezone_source) == ("Asia/Kolkata", "phone")


async def test_an_older_account_hands_its_reminder_zone_over():
    session, user, prefs = _setup({"improve_with_data": False}, "America/New_York", "asked")
    await repo.get_preferences(session, user.id)
    assert user.preferences == {"improve_with_data": False, "timezone": "America/New_York", "timezone_source": "user"}


async def test_nudges_own_answer_becomes_the_users_choice():
    session, user, _ = _setup({"timezone": "Asia/Kolkata", "timezone_source": "phone"})
    await repo.store_user_timezone(session, user.id, "Asia/Dubai", "asked")
    assert user.preferences["timezone"] == "Asia/Dubai" and user.preferences["timezone_source"] == "user"


async def test_the_calendar_never_overrides_the_users_choice():
    session, user, _ = _setup({"timezone": "Europe/London", "timezone_source": "user"})
    await repo.store_user_timezone(session, user.id, "Asia/Kolkata", "calendar")
    assert user.preferences["timezone"] == "Europe/London"


async def test_reading_emails_uses_the_shared_zone_first():
    session, user, prefs = _setup({"timezone": "Europe/Berlin", "timezone_source": "user"}, "Asia/Kolkata", "asked")
    assert await repo.effective_timezone(session, user.id, prefs, "918307952536") == "Europe/Berlin"
