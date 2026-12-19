"""An expert's immutable public handle (expert_onboarding/slugs.py)."""
import asyncio
import uuid

from wi_common.db.models import Expert
from wi_common.expert_handles import MAX_BASE_LENGTH, base_handle
from wi_expert.expert_onboarding import slugs
from wi_expert.tests.support import live_db, requires_db, run  # noqa: F401 - fixtures


def test_the_name_becomes_the_address():
    assert base_handle("Gourav", "Singal") == "gourav-singal"
    assert base_handle("José", "D'Souza") == "jose-d-souza"
    assert base_handle("  Dr. A.", None) == "dr-a"
    assert base_handle(None, None) == base_handle("अनन्या", "") == "expert"
    assert len(base_handle("a" * 70, "b")) <= MAX_BASE_LENGTH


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


@requires_db
def test_reserved_names_and_a_natural_numbered_name_share_one_allocator(live_db):  # noqa: F811
    admin = live_db.add(Expert(user_id=live_db.user().id, market="IN", lifecycle="silver",
                               first_name="Admin", last_name=None))
    sam_2 = live_db.add(Expert(user_id=live_db.user().id, market="IN", lifecycle="silver",
                              first_name="Sam", last_name="2"))
    sam = live_db.add(Expert(user_id=live_db.user().id, market="IN", lifecycle="silver",
                             first_name="Sam", last_name=None))

    async def assign_all() -> list[str]:
        values = []
        for expert_id in (admin.id, sam_2.id, sam.id):
            async with live_db.factory() as session:
                expert = await session.get(Expert, expert_id)
                values.append(await slugs.assign(session, expert))
                await session.commit()
        return values

    assert run(assign_all()) == ["admin-2", "sam-2", "sam"]


@requires_db
def test_concurrent_same_name_assignments_are_unique(live_db):  # noqa: F811
    first, second = (live_db.add(Expert(user_id=live_db.user().id, market="IN", lifecycle="silver",
                                        first_name="Concurrent", last_name="Expert")) for _ in range(2))

    async def allocate(expert_id: uuid.UUID) -> str:
        async with live_db.factory() as session:
            expert = await session.get(Expert, expert_id)
            handle = await slugs.assign(session, expert)
            await session.commit()
            return handle

    async def together() -> list[str]:
        return list(await asyncio.gather(allocate(first.id), allocate(second.id)))

    assert sorted(run(together())) == ["concurrent-expert", "concurrent-expert-2"]
