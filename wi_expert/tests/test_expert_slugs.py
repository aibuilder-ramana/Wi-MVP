"""An expert's public address by name (expert_onboarding/slugs.py, owner 2026-12-18)."""
import uuid

from wi_common.db.models import Expert
from wi_expert.expert_onboarding import slugs
from wi_expert.tests.support import live_db, requires_db, run  # noqa: F401 - fixtures


def test_the_name_becomes_the_address():
    assert slugs.base_slug("Gourav", "Singal") == "gourav-singal"
    assert slugs.base_slug("José", "D'Souza") == "jose-d-souza"
    assert slugs.base_slug("  Dr. A.", None) == "dr-a"
    assert slugs.base_slug(None, None) == slugs.base_slug("अनन्या", "") == "expert"
    assert len(slugs.base_slug("a" * 70, "b")) <= slugs.MAX_LENGTH


@requires_db
def test_a_name_already_taken_gets_the_next_number_and_a_slug_never_changes(live_db):  # noqa: F811
    first, second, third = (live_db.add(Expert(user_id=live_db.user().id, market="IN", lifecycle="silver",
                                               first_name="Priya", last_name="Sharma")) for _ in range(3))

    async def assign(expert_id: uuid.UUID) -> str:
        async with live_db.factory() as session:
            expert = await session.get(Expert, expert_id)
            slug = await slugs.assign(session, expert)
            await session.commit()
            return slug

    assert run(assign(first.id)) == "priya-sharma"
    assert run(assign(second.id)) == "priya-sharma-2"
    assert run(assign(third.id)) == "priya-sharma-3"
    live_db.sql("UPDATE experts SET first_name = 'Pri' WHERE id = :id", id=first.id)
    assert run(assign(first.id)) == "priya-sharma"          # kept: links already shared still work
